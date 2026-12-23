"""Response body secret-echo screening for plaintext and base64-encoded provider keys."""
from __future__ import annotations

import base64
import binascii
import re
from collections.abc import Iterable
from dataclasses import dataclass

from loom_common.errors import LoomError
from loom_common.redaction import MASK, redact_text

PROVIDER_KEY_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bnvapi-[A-Za-z0-9_-]{16,}"),
    re.compile(r"\bsk-ant-[A-Za-z0-9_-]{16,}"),
    re.compile(r"\bsk-or-[A-Za-z0-9_-]{16,}"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{20,}"),
)

_BASE64_CANDIDATE = re.compile(r"(?<![A-Za-z0-9+/=_-])[A-Za-z0-9+/_-]{16,}={0,2}(?![A-Za-z0-9+/=_-])")


class SecretEchoDetected(LoomError):
    """Outbound provider response echoed a plaintext or encoded credential."""

    status_code = 502
    code = "secret_echo_detected"

    def __init__(self, message: str = "provider response echoed a credential") -> None:
        super().__init__(message, retryable=False)


@dataclass(frozen=True)
class ScreeningResult:
    """Result of screening a response body for leaked secrets."""

    text: str
    detected: bool
    reasons: tuple[str, ...] = ()


def _secret_variants(secret: str) -> list[tuple[str, str]]:
    """Return plaintext and base64-encoded variants of a known secret."""
    if not secret or len(secret) < 8:
        return []
    raw = secret.encode("utf-8")
    b64_std = base64.b64encode(raw).decode("ascii")
    b64_url = base64.urlsafe_b64encode(raw).decode("ascii")
    variants = [(secret, "plaintext_secret"), (b64_std, "base64_secret"), (b64_url, "base64url_secret")]
    stripped_std = b64_std.rstrip("=")
    stripped_url = b64_url.rstrip("=")
    if stripped_std != b64_std:
        variants.append((stripped_std, "base64_secret"))
    if stripped_url != b64_url:
        variants.append((stripped_url, "base64url_secret"))
    return variants


def _looks_like_provider_key(text: str) -> bool:
    for pattern in PROVIDER_KEY_PATTERNS:
        if pattern.search(text) is not None:
            return True
    return False


def _decode_base64_candidate(token: str) -> str | None:
    padded = token + ("=" * (-len(token) % 4))
    for decoder in (base64.b64decode, base64.urlsafe_b64decode):
        try:
            raw = decoder(padded, validate=True) if decoder is base64.b64decode else decoder(padded)
            decoded = raw.decode("utf-8")
        except (binascii.Error, ValueError, UnicodeDecodeError):
            continue
        if _looks_like_provider_key(decoded):
            return decoded
    return None


def _mask_base64_keys(text: str, reasons: list[str]) -> str:
    def replace_match(match: re.Match[str]) -> str:
        token = match.group(0)
        if _decode_base64_candidate(token) is not None:
            reasons.append("base64_provider_key")
            return MASK
        return token

    return _BASE64_CANDIDATE.sub(replace_match, text)


_TOKEN_CHAR = re.compile(r"[A-Za-z0-9+/=_-]$")
_DEFAULT_TAIL_CHARS = 128


def _trailing_token_len(text: str, limit: int) -> int:
    """Count trailing token characters that could be the prefix of a split secret or base64 key."""
    count = 0
    for ch in reversed(text):
        if count >= limit or not _TOKEN_CHAR.match(ch):
            break
        count += 1
    return count


class StreamScreener:
    """Incremental secret-echo screener for SSE/text streams across chunk boundaries."""

    def __init__(
        self,
        *,
        secrets: Iterable[str] = (),
        mode: str = "mask",
        tail_chars: int = _DEFAULT_TAIL_CHARS,
    ) -> None:
        if mode not in ("mask", "block"):
            raise ValueError("mode must be 'mask' or 'block'")
        self._secrets = tuple(s for s in secrets if s)
        self._mode = mode
        self._tail_chars = max(32, tail_chars)
        self._buffer = ""

    def push(self, chunk: str) -> str:
        """Append a stream delta and return the safely screenable prefix."""
        if not chunk:
            return ""
        self._buffer += chunk
        # Check the whole buffer first in block mode or when a full secret is already present.
        checked = screen_response_body(self._buffer, secrets=self._secrets, mode=self._mode)
        if checked.detected:
            self._buffer = checked.text
        hold = _trailing_token_len(self._buffer, self._tail_chars)
        if hold == 0:
            out = self._buffer
            self._buffer = ""
            return out
        split_at = len(self._buffer) - hold
        if split_at <= 0:
            return ""
        head, self._buffer = self._buffer[:split_at], self._buffer[split_at:]
        return screen_response_body(head, secrets=self._secrets, mode=self._mode).text

    def flush(self) -> str:
        """Screen and emit any remaining buffered tail at stream completion."""
        if not self._buffer:
            return ""
        tail = self._buffer
        self._buffer = ""
        return screen_response_body(tail, secrets=self._secrets, mode=self._mode).text


def screen_response_body(
    text: str,
    *,
    secrets: Iterable[str] = (),
    mode: str = "mask",
) -> ScreeningResult:
    """Screen a response body for plaintext or base64-encoded provider keys.

    `mode` must be `"mask"` (default, replaces leaked tokens with `[REDACTED]`) or `"block"` (raises
    `SecretEchoDetected`).
    """
    if mode not in ("mask", "block"):
        raise ValueError("mode must be 'mask' or 'block'")
    if not text:
        return ScreeningResult(text=text, detected=False)

    reasons: list[str] = []
    cleaned = text

    for secret in secrets:
        for variant, label in _secret_variants(secret):
            if variant in cleaned:
                reasons.append(label)
                cleaned = cleaned.replace(variant, MASK)

    for pattern in PROVIDER_KEY_PATTERNS:
        if pattern.search(cleaned) is not None:
            reasons.append("provider_key_pattern")
            cleaned = pattern.sub(MASK, cleaned)

    after_common = redact_text(cleaned)
    if after_common != cleaned:
        reasons.append("credential_pattern")
        cleaned = after_common

    cleaned = _mask_base64_keys(cleaned, reasons)

    detected = bool(reasons)
    if detected and mode == "block":
        raise SecretEchoDetected()
    return ScreeningResult(text=cleaned, detected=detected, reasons=tuple(dict.fromkeys(reasons)))
