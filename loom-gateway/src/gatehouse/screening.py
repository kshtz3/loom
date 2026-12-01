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
