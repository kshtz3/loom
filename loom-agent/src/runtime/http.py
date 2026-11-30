"""One JSON POST over urllib. Non-2xx replies are returned, not raised, so callers map them.

urllib redirect handling is turned off, because it would resend the bearer token to another host. Servers such
as loom-mcp answer `/mcp` with a 307 to `/mcp/`, so `post_json` follows up to MAX_REDIRECTS same-origin 307/308
redirects itself. Any other redirect is returned as is and callers treat it as a configuration error.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any


MAX_REDIRECTS = 3
REDIRECT_STATUSES = frozenset({307, 308})


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args, **_kwargs):  # noqa: D401 - urllib hook
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


class Unreachable(Exception):
    """The peer could not be reached or answered with something unreadable."""


@dataclass(frozen=True)
class Reply:
    status: int
    headers: dict[str, str] = field(default_factory=dict)
    body: str = ""

    def json(self) -> Any:
        try:
            return json.loads(self.body)
        except ValueError:
            return None


def check_url(url: str) -> str:
    """Only http and https peers are allowed. file: and other schemes never reach urllib."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError("peer URL must be http or https")
    return url


def post_json(url: str, payload: dict[str, Any], token: str, timeout: float,
              extra_headers: dict[str, str] | None = None) -> Reply:
    target = check_url(url)
    reply = _post_once(target, payload, token, timeout, extra_headers)
    for _ in range(MAX_REDIRECTS):
        location = reply.headers.get("location", "")
        if reply.status not in REDIRECT_STATUSES or not location:
            return reply
        following = urllib.parse.urljoin(target, location)
        if not _same_origin(target, following):
            return reply
        target = check_url(following)
        reply = _post_once(target, payload, token, timeout, extra_headers)
    return reply


def _same_origin(first: str, second: str) -> bool:
    a, b = urllib.parse.urlsplit(first), urllib.parse.urlsplit(second)
    return (a.scheme, a.netloc) == (b.scheme, b.netloc)


def _post_once(url: str, payload: dict[str, Any], token: str, timeout: float,
               extra_headers: dict[str, str] | None) -> Reply:
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
               "Authorization": f"Bearer {token}", **(extra_headers or {})}
    request = urllib.request.Request(check_url(url), data=json.dumps(payload).encode("utf-8"),
                                     headers=headers, method="POST")
    try:
        with _OPENER.open(request, timeout=timeout) as response:  # NOSONAR S5144: check_url above only admits http and https peers, and the peer URLs come from operator settings
            return Reply(response.status, _lower(response.headers), response.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as err:
        return Reply(err.code, _lower(err.headers), err.read().decode("utf-8", "replace"))
    except (urllib.error.URLError, OSError) as err:
        raise Unreachable(str(getattr(err, "reason", err))) from None


def _lower(headers: Any) -> dict[str, str]:
    return {key.lower(): value for key, value in headers.items()}
