"""7-step fail-closed Gatehouse proxy for outbound provider HTTP calls."""
from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlparse

import httpx
from loom_common.errors import LoomError

from gatehouse.caller import DEFAULT_ALLOWED_CIDRS, VerifiedCaller, verify_caller
from gatehouse.screening import ScreeningResult, StreamScreener, screen_response_body

logger = logging.getLogger("loom.gateway.gatehouse")

SENSITIVE_REDIRECT_HEADERS: frozenset[str] = frozenset({
    "authorization",
    "x-api-key",
    "api-key",
    "x-goog-api-key",
    "proxy-authorization",
    "cookie",
})

SENSITIVE_RESPONSE_HEADERS: frozenset[str] = SENSITIVE_REDIRECT_HEADERS | frozenset({"set-cookie"})

REDIRECT_STATUSES: frozenset[int] = frozenset({301, 302, 303, 307, 308})


class GatehouseBlocked(LoomError):
    """Outbound request violated the reviewed host, path, scheme, or method allowlist."""

    status_code = 403
    code = "outbound_blocked"

    def __init__(self, message: str) -> None:
        super().__init__(message, retryable=False)


class GatehouseAuditError(LoomError):
    """Pre-log audit hook failed or rejected the outbound call; failing closed."""

    status_code = 503
    code = "audit_hook_failed"

    def __init__(self, message: str = "pre-log audit hook failed") -> None:
        super().__init__(message, retryable=True)


@dataclass(frozen=True)
class AllowlistRule:
    """One reviewed outbound endpoint rule."""

    provider: str
    host: str
    path_prefix: str = "/"
    methods: frozenset[str] = frozenset({"POST"})
    schemes: frozenset[str] = frozenset({"https"})


DEFAULT_ALLOWLIST: tuple[AllowlistRule, ...] = (
    AllowlistRule("openai", "api.openai.com", "/v1/", frozenset({"POST", "GET"})),
    AllowlistRule("anthropic", "api.anthropic.com", "/v1/", frozenset({"POST"})),
    AllowlistRule("gemini", "generativelanguage.googleapis.com", "/v1", frozenset({"POST", "GET"})),
    AllowlistRule("nvidia", "integrate.api.nvidia.com", "/v1/", frozenset({"POST", "GET"})),
    AllowlistRule("openrouter", "openrouter.ai", "/api/v1/", frozenset({"POST", "GET"})),
)


@dataclass(frozen=True)
class AuditRecord:
    """Redacted metadata passed to the pre-log audit hook before any outbound dispatch."""

    provider: str
    method: str
    url: str
    caller_subject: str
    project_id: str | None = None
    agent_id: str | None = None
    source_ip: str | None = None


@dataclass(frozen=True)
class GatehouseRequest:
    """Inbound proxy request from an agent or internal caller."""

    provider: str
    method: str
    url: str
    headers: Mapping[str, str] = field(default_factory=dict)
    body: bytes | str | None = None
    source_ip: str | None = None
    session_token: str | None = None
    project_id: str | None = None
    auth_header_name: str = "Authorization"
    auth_scheme: str = "Bearer"


@dataclass(frozen=True)
class GatehouseResponse:
    """Screened outbound response returned by the Gatehouse proxy."""

    status_code: int
    headers: dict[str, str]
    text: str
    screening: ScreeningResult
    caller: VerifiedCaller


@dataclass
class GatehouseStreamResponse:
    """Screened streaming outbound response returned by the Gatehouse proxy."""

    status_code: int
    headers: dict[str, str]
    caller: VerifiedCaller
    chunks: Iterator[str]


def _sanitize_response_headers(headers: Mapping[str, str]) -> dict[str, str]:
    return {k: v for k, v in headers.items() if k.lower() not in SENSITIVE_RESPONSE_HEADERS}


def check_outbound_allowlist(
    provider: str,
    method: str,
    url: str,
    allowlist: Iterable[AllowlistRule] = DEFAULT_ALLOWLIST,
) -> AllowlistRule:
    """Verify `(provider, method, url)` matches a reviewed allowlist rule; raise `GatehouseBlocked` otherwise."""
    parsed = urlparse(url)
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()
    path = parsed.path or "/"
    upper_method = method.upper()
    if not scheme or not host:
        raise GatehouseBlocked("outbound URL must include scheme and host")

    for rule in allowlist:
        if rule.provider != provider:
            continue
        if scheme not in rule.schemes:
            continue
        if host != rule.host.lower():
            continue
        if upper_method not in rule.methods:
            continue
        if path.startswith(rule.path_prefix):
            return rule

    raise GatehouseBlocked(f"outbound target {upper_method} {host}{path} is not on the allowlist for {provider}")


def swap_placeholder_headers(
    headers: Mapping[str, str],
    real_secret: str,
    *,
    auth_header_name: str = "Authorization",
    auth_scheme: str = "Bearer",
) -> dict[str, str]:
    """Strip any caller-supplied auth headers/placeholders and inject the real provider credential."""
    cleaned = {
        k: v for k, v in headers.items()
        if k.lower() not in SENSITIVE_REDIRECT_HEADERS
    }
    if auth_header_name.lower() == "authorization" and auth_scheme:
        cleaned[auth_header_name] = f"{auth_scheme} {real_secret}"
    else:
        cleaned[auth_header_name] = real_secret
    return cleaned


def strip_redirect_credentials(headers: Mapping[str, str]) -> dict[str, str]:
    """Remove sensitive credential headers before following any HTTP redirect."""
    return {k: v for k, v in headers.items() if k.lower() not in SENSITIVE_REDIRECT_HEADERS}


def run_audit_hook(
    hook: Callable[[AuditRecord], bool | None] | None,
    record: AuditRecord,
) -> None:
    """Invoke the fail-closed pre-log audit hook; any failure or False return blocks dispatch."""
    if hook is None:
        return
    try:
        outcome = hook(record)
    except Exception as exc:
        logger.warning("gatehouse pre-log audit hook raised %s", type(exc).__name__)
        raise GatehouseAuditError() from None
    if outcome is False:
        raise GatehouseAuditError("pre-log audit hook rejected the request")


class GatehouseProxy:
    """7-step fail-closed outbound proxy: verify, allowlist, swap, audit, dispatch, strip redirects, screen."""

    def __init__(
        self,
        *,
        signing_key: str,
        secret_resolver: Callable[[str, str | None], str],
        http_client: httpx.Client | None = None,
        allowlist: tuple[AllowlistRule, ...] = DEFAULT_ALLOWLIST,
        allowed_cidrs: tuple[str, ...] = DEFAULT_ALLOWED_CIDRS,
        audit_hook: Callable[[AuditRecord], bool | None] | None = None,
        accounting_hook: Callable[[AuditRecord, int], None] | None = None,
        follow_redirects: bool = False,
        max_redirects: int = 3,
        screening_mode: str = "mask",
    ) -> None:
        self._signing_key = signing_key
        self._secret_resolver = secret_resolver
        self._http = http_client or httpx.Client(follow_redirects=False, timeout=30.0)
        self._allowlist = allowlist
        self._allowed_cidrs = allowed_cidrs
        self._audit_hook = audit_hook
        self._accounting_hook = accounting_hook
        self._follow_redirects = follow_redirects
        self._max_redirects = max_redirects
        self._screening_mode = screening_mode

    def forward(self, req: GatehouseRequest) -> GatehouseResponse:
        """Execute all 7 fail-closed Gatehouse steps for an outbound provider request."""
        # Step 1: Out-of-band caller verification (network origin + signed session token).
        caller = verify_caller(
            source_ip=req.source_ip,
            session_token=req.session_token,
            signing_key=self._signing_key,
            allowed_cidrs=self._allowed_cidrs,
            expected_project_id=req.project_id,
        )
        # Step 2: Reviewed outbound host/path/method allowlist check.
        check_outbound_allowlist(req.provider, req.method, req.url, self._allowlist)

        # Step 3: Resolve credential and perform placeholder token swap.
        real_secret = self._secret_resolver(req.provider, req.project_id or caller.project_id)
        outbound_headers = swap_placeholder_headers(
            req.headers,
            real_secret,
            auth_header_name=req.auth_header_name,
            auth_scheme=req.auth_scheme,
        )

        # Step 4: Fail-closed pre-log audit hook (no secrets in AuditRecord).
        record = AuditRecord(
            provider=req.provider,
            method=req.method.upper(),
            url=req.url,
            caller_subject=caller.subject,
            project_id=req.project_id or caller.project_id,
            agent_id=caller.agent_id,
            source_ip=caller.source_ip,
        )
        if self._audit_hook is None:
            # No audit sink configured: the call is refused rather than sent unlogged.
            raise GatehouseAuditError("no pre-log audit hook configured")
        run_audit_hook(self._audit_hook, record)

        # Step 5 & 6: Dispatch with follow_redirects=False or credential-stripped redirect handling.
        response = self._dispatch(req.provider, req.method.upper(), req.url, outbound_headers, req.body)

        # Step 7: Response body secret-echo screening.
        screening = screen_response_body(
            response.text,
            secrets=(real_secret,),
            mode=self._screening_mode,
        )
        # Post-call accounting. A failure here is logged; the call already happened and cannot be undone.
        if self._accounting_hook is not None:
            try:
                self._accounting_hook(record, response.status_code)
            except Exception as exc:
                logger.warning("gatehouse accounting hook raised %s", type(exc).__name__)
        return GatehouseResponse(
            status_code=response.status_code,
            headers=_sanitize_response_headers(response.headers),
            text=screening.text,
            screening=screening,
            caller=caller,
        )

    def forward_stream(self, req: GatehouseRequest) -> GatehouseStreamResponse:
        """Execute all 7 fail-closed Gatehouse steps for a streaming outbound provider request."""
        caller, outbound_headers, real_secret, record = self._prepare_outbound(req)
        req_out = self._http.build_request(
            req.method.upper(),
            req.url,
            headers=outbound_headers,
            content=req.body,
        )
        response = self._http.send(req_out, stream=True, follow_redirects=False)
        if response.status_code in REDIRECT_STATUSES:
            response.close()
            raise GatehouseBlocked("streaming redirects are blocked by Gatehouse")
        screener = StreamScreener(secrets=(real_secret,), mode=self._screening_mode)

        def _iter_screened() -> Iterator[str]:
            try:
                for piece in response.iter_text():
                    emitted = screener.push(piece)
                    if emitted:
                        yield emitted
                tail = screener.flush()
                if tail:
                    yield tail
            finally:
                response.close()
                if self._accounting_hook is not None:
                    try:
                        self._accounting_hook(record, response.status_code)
                    except Exception as exc:
                        logger.warning("gatehouse accounting hook raised %s", type(exc).__name__)

        return GatehouseStreamResponse(
            status_code=response.status_code,
            headers=_sanitize_response_headers(response.headers),
            caller=caller,
            chunks=_iter_screened(),
        )

    def _prepare_outbound(
        self,
        req: GatehouseRequest,
    ) -> tuple[VerifiedCaller, dict[str, str], str, AuditRecord]:
        caller = verify_caller(
            source_ip=req.source_ip,
            session_token=req.session_token,
            signing_key=self._signing_key,
            allowed_cidrs=self._allowed_cidrs,
            expected_project_id=req.project_id,
        )
        check_outbound_allowlist(req.provider, req.method, req.url, self._allowlist)
        real_secret = self._secret_resolver(req.provider, req.project_id or caller.project_id)
        outbound_headers = swap_placeholder_headers(
            req.headers,
            real_secret,
            auth_header_name=req.auth_header_name,
            auth_scheme=req.auth_scheme,
        )
        record = AuditRecord(
            provider=req.provider,
            method=req.method.upper(),
            url=req.url,
            caller_subject=caller.subject,
            project_id=req.project_id or caller.project_id,
            agent_id=caller.agent_id,
            source_ip=caller.source_ip,
        )
        if self._audit_hook is None:
            raise GatehouseAuditError("no pre-log audit hook configured")
        run_audit_hook(self._audit_hook, record)
        return caller, outbound_headers, real_secret, record

    def _dispatch(
        self,
        provider: str,
        method: str,
        url: str,
        headers: dict[str, str],
        body: bytes | str | None,
    ) -> httpx.Response:
        current_url = url
        current_method = method
        current_headers = headers
        current_body = body

        for _ in range(self._max_redirects + 1):
            response = self._http.request(
                current_method,
                current_url,
                headers=current_headers,
                content=current_body,
                follow_redirects=False,
            )
            if response.status_code not in REDIRECT_STATUSES or not self._follow_redirects:
                return response
            location = response.headers.get("location")
            if not location:
                return response
            next_url = urljoin(current_url, location)
            next_method = "GET" if response.status_code == 303 else current_method
            check_outbound_allowlist(provider, next_method, next_url, self._allowlist)
            current_headers = strip_redirect_credentials(current_headers)
            current_url = next_url
            current_method = next_method
            if response.status_code == 303:
                current_body = None
        raise GatehouseBlocked("too many redirects")
