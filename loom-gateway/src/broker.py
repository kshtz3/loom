"""Server-side credential resolution and failover for remote providers (Requirements 16.5 to 16.8, 28.6).

For every remote model call the broker asks loom-api for one credential of the call's project pool, checks the
budgets, builds a provider instance for that single call, and records usage afterwards. On 429 or 5xx it asks
for another credential with the failed one excluded and retries once. The plaintext secret lives only in the
provider instance of one call: nothing is cached, so a revoke or rotate applies to the next call, and nothing
here logs a secret or puts one in a response.
"""
from __future__ import annotations

import logging
import time
import uuid
from collections import deque
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from typing import TypeVar

import httpx
from loom_common.errors import LoomError
from gatehouse.proxy import AuditRecord, GatehouseAuditError, run_audit_hook
from gatehouse.screening import StreamScreener, screen_response_body
from providers.base import Provider
from providers.contracts import CompletionChunk, CompletionResult, Usage
from providers.factory import REMOTE_PROVIDERS, ProviderCredential, build_remote
from providers.wire_errors import ProviderError
from routing.telemetry import build_genai_attributes

logger = logging.getLogger("loom.gateway.broker")
T = TypeVar("T")

GATEWAY_HEADER = "x-loom-gateway-token"
API_TIMEOUT_SECONDS = 3.0
MAX_ATTEMPTS = 2
FAILOVER_STATUSES = frozenset({"rate_limited", "server_error"})
MAX_FAILOVER_EVENTS = 200


class CredentialUnavailable(LoomError):
    """No credential could be used for this call. `kind` tells the router why, so it falls back."""

    status_code = 503
    code = "credential_unavailable"

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message, retryable=True)
        self.kind = kind


@dataclass(frozen=True)
class CallContext:
    """Who a model call is for. Without a project there is no pool, so no remote credential is ever used."""

    project_id: str | None = None
    mission_id: str | None = None
    task_id: str | None = None
    attempt_id: str | None = None
    agent_id: str | None = None
    parent_agent_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class Resolved:
    credential_id: str
    credential: ProviderCredential


class ApiClient:
    """loom-api calls the gateway may make, authenticated with the narrow gateway service token."""

    def __init__(self, base_url: str, token: str, client: httpx.Client | None = None) -> None:
        self._http = client or httpx.Client(base_url=base_url.rstrip("/"), timeout=API_TIMEOUT_SECONDS)
        self._headers = {GATEWAY_HEADER: token}

    def _post(self, path: str, body: dict) -> dict:
        try:
            reply = self._http.post(path, json=body, headers=self._headers)
            reply.raise_for_status()
            return reply.json()
        except (httpx.HTTPError, ValueError) as exc:
            # Only the exception type is kept: the message could carry request details.
            raise CredentialUnavailable("credential_service", f"loom-api call failed ({type(exc).__name__})") from None

    def resolve(self, project_id: str, provider: str, exclude: list[str]) -> Resolved | None:
        found = self._post("/api/internal/gateway/credential",
                           {"project_id": project_id, "provider": provider, "exclude": exclude})["credential"]
        if found is None:
            return None
        return Resolved(found["credential_id"], ProviderCredential(api_key=found["secret"]))

    def allowed(self, ctx: CallContext, credential_id: str) -> bool:
        body = {"project_id": ctx.project_id, "mission_id": ctx.mission_id, "credential_id": credential_id,
                "attempt_id": ctx.attempt_id}
        return bool(self._post("/api/usage/check", body)["allowed"])

    def record(self, body: dict) -> None:
        self._post("/api/usage", body)


@dataclass
class Lease:
    """One credential held for one call. `record` writes the usage once; a no-op for credential-free routes."""

    credential_id: str | None = None
    provider: str = ""
    model: str = ""
    _record: Callable[[Usage | None, str], None] | None = field(default=None, repr=False)
    _done: bool = False

    def record(self, usage: Usage | None, model: str = "") -> None:
        if self._record is None or self._done:
            return
        self._done = True
        self._record(usage, model or self.model)


NO_LEASE = Lease()


class Broker:
    """Resolves a credential per call and fails over across the pool."""

    def __init__(
        self,
        api: ApiClient,
        *,
        audit_hook: Callable[[AuditRecord], bool | None] | None = None,
        screening_mode: str = "mask",
        require_audit_hook: bool = False,
        base_urls: Mapping[str, str] | None = None,
    ) -> None:
        self.api = api
        self.failovers: deque[dict] = deque(maxlen=MAX_FAILOVER_EVENTS)
        self._audit_hook = audit_hook
        self._screening_mode = screening_mode
        self._require_audit_hook = require_audit_hook
        self._base_urls = {k: v for k, v in (base_urls or {}).items() if v}

    @staticmethod
    def supports(provider: str) -> bool:
        return provider in REMOTE_PROVIDERS

    def run(self, provider_name: str, model: str, ctx: CallContext,
            op: Callable[[Provider, Lease], T]) -> T:
        """Run `op` with a provider built from a pool credential, failing over once on 429 or 5xx."""
        if not ctx.project_id:
            raise CredentialUnavailable("no_credential", "no project, so no credential pool")
        if self._require_audit_hook and self._audit_hook is None:
            raise GatehouseAuditError("no pre-log audit hook configured")
        excluded: list[str] = []
        for attempt in range(MAX_ATTEMPTS):
            resolved = self.api.resolve(ctx.project_id, provider_name, excluded)
            if resolved is None:
                raise CredentialUnavailable("no_headroom", f"no {provider_name} credential has headroom")
            if not self.api.allowed(ctx, resolved.credential_id):
                raise CredentialUnavailable("over_budget", "a budget blocks new model calls")
            cred = resolved.credential
            if not cred.base_url and provider_name in self._base_urls:
                cred = replace(cred, base_url=self._base_urls[provider_name])
            provider = build_remote(provider_name, cred)
            if provider is None:
                raise CredentialUnavailable("no_credential", f"{provider_name} is not a supported provider")
            run_audit_hook(
                self._audit_hook,
                AuditRecord(
                    provider=provider_name,
                    method="POST",
                    url=f"provider://{provider_name}/{model}",
                    caller_subject=ctx.agent_id or "gateway",
                    project_id=ctx.project_id,
                    agent_id=ctx.agent_id,
                ),
            )
            lease = self._lease(ctx, provider_name, model, resolved.credential_id)
            try:
                result = op(provider, lease)
                return self._screen_result(result, cred.api_key)
            except ProviderError as exc:
                safe_exc = self._screen_provider_error(exc, cred.api_key)
                if safe_exc.kind not in FAILOVER_STATUSES or attempt + 1 >= MAX_ATTEMPTS:
                    raise safe_exc from None
                excluded.append(resolved.credential_id)
                self._note_failover(provider_name, resolved.credential_id, safe_exc.kind)
        raise CredentialUnavailable("no_headroom", f"no {provider_name} credential has headroom")

    def _screen_provider_error(self, exc: ProviderError, secret: str) -> ProviderError:
        screened = screen_response_body(exc.detail, secrets=(secret,), mode="mask")
        if not screened.detected:
            return exc
        return ProviderError(exc.provider, exc.kind, screened.text, exc.status, exc.retryable)

    def _screen_result(self, result: T, secret: str) -> T:
        if isinstance(result, CompletionResult):
            screened_content = screen_response_body(result.content, secrets=(secret,), mode=self._screening_mode)
            screened_reasoning = screen_response_body(result.reasoning, secrets=(secret,), mode=self._screening_mode)
            if screened_content.text != result.content or screened_reasoning.text != result.reasoning:
                return replace(
                    result,
                    content=screened_content.text,
                    reasoning=screened_reasoning.text,
                )  # type: ignore[return-value]
            return result
        if isinstance(result, tuple) and len(result) == 2:
            first, rest = result
            if (first is None or isinstance(first, CompletionChunk)) and hasattr(rest, "__iter__"):
                return self._screen_stream(first, rest, secret)  # type: ignore[return-value]
        return result

    def _screen_stream(
        self,
        first: CompletionChunk | None,
        rest: Iterator[CompletionChunk],
        secret: str,
    ) -> tuple[CompletionChunk | None, Iterator[CompletionChunk]]:
        delta_screener = StreamScreener(secrets=(secret,), mode=self._screening_mode)
        reasoning_screener = StreamScreener(secrets=(secret,), mode=self._screening_mode)
        screened_first = None if first is None else replace(
            first,
            delta=delta_screener.push(first.delta),
            reasoning_delta=reasoning_screener.push(first.reasoning_delta),
        )

        def _iter_screened() -> Iterator[CompletionChunk]:
            for chunk in rest:
                yield replace(
                    chunk,
                    delta=delta_screener.push(chunk.delta),
                    reasoning_delta=reasoning_screener.push(chunk.reasoning_delta),
                )
            tail_delta = delta_screener.flush()
            tail_reasoning = reasoning_screener.flush()
            if tail_delta or tail_reasoning:
                yield CompletionChunk(delta=tail_delta, reasoning_delta=tail_reasoning)

        return screened_first, _iter_screened()

    def _note_failover(self, provider: str, credential_id: str, kind: str) -> None:
        self.failovers.append({"provider": provider, "failed_credential_id": credential_id, "reason": kind,
                               "at": time.time()})

    def _lease(self, ctx: CallContext, provider: str, model: str, credential_id: str) -> Lease:
        started = time.monotonic()
        call_id = uuid.uuid4().hex

        def record(usage: Usage | None, served_model: str) -> None:
            latency_ms = int((time.monotonic() - started) * 1000)
            genai = build_genai_attributes(
                provider,
                model,
                "chat",
                usage=usage,
                response_model=served_model,
                latency_ms=float(latency_ms),
            )
            body = {"project_id": ctx.project_id, "provider": provider, "model": served_model,
                    "input_tokens": usage.prompt_tokens if usage else 0,
                    "output_tokens": usage.completion_tokens if usage else 0,
                    "latency_ms": latency_ms, "credential_id": credential_id,
                    "task_id": ctx.task_id, "mission_id": ctx.mission_id, "attempt_id": ctx.attempt_id,
                    "agent_id": ctx.agent_id, "parent_agent_ids": list(ctx.parent_agent_ids), "call_id": call_id,
                    "otel_attributes": genai}
            try:
                self.api.record(body)
            except LoomError:
                logger.warning("usage for credential %s was not recorded", credential_id)

        return Lease(credential_id, provider, model, record)
