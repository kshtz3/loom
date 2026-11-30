"""Wrap repository, web and tool output as untrusted data before it reaches model context (BR-INJ-001).

Providers accept only system, user and assistant roles, so the wrapper is a delimited block with a
per-block random nonce. Content cannot forge the closing delimiter because it cannot know the nonce,
and any literal delimiter text inside it is neutralised. Secret shapes are masked first.
"""
from __future__ import annotations

import secrets

from loom_common.redaction import redact_text

TAG = "untrusted_data"


def clip(text: str, limit: int) -> str:
    """Keep the head and the tail of long text, since both usually carry the useful lines."""
    if len(text) <= limit:
        return text
    head = limit * 2 // 3
    tail = limit - head
    return f"{text[:head]}\n[... {len(text) - limit} characters omitted ...]\n{text[-tail:]}"


def wrap_untrusted(source: str, text: str, limit: int = 20000) -> str:
    """Return `text` as a data block labelled with its source."""
    safe_source = "".join(ch for ch in source if ch.isalnum() or ch in "_.:-")[:64] or "unknown"
    body = redact_text(clip(text, limit))
    body = body.replace(f"<{TAG}", f"&lt;{TAG}").replace(f"</{TAG}", f"&lt;/{TAG}")
    nonce = secrets.token_hex(8)
    return f'<{TAG} source="{safe_source}" nonce="{nonce}">\n{body}\n</{TAG} nonce="{nonce}">'


def untrusted_message(source: str, text: str, limit: int = 20000) -> dict[str, str]:
    return {"role": "user", "content": wrap_untrusted(source, text, limit)}
