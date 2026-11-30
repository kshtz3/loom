"""Deterministic metadata embedding used for first-pass Skill routing (BR-ROUTE-001.1).

The vector is a hashed bag of words over the Skill name and description only. It needs no model
call, so import works offline and routing candidates are reproducible. Skill_Router may replace
it with a model embedding later; `EMBEDDING_MODEL` is stored beside every vector for that reason.
"""
import hashlib
import math
import re

EMBEDDING_DIMENSIONS = 256
EMBEDDING_MODEL = "hash-bow-256"
_WORD = re.compile(r"[a-z0-9]+")


def embed_text(text: str) -> list[float]:
    """Unit-length vector for `text`. Empty text gives the zero vector."""
    vector = [0.0] * EMBEDDING_DIMENSIONS
    for word in _WORD.findall(text.lower()):
        digest = hashlib.sha256(word.encode("utf-8")).digest()
        slot = int.from_bytes(digest[:4], "big") % EMBEDDING_DIMENSIONS
        vector[slot] += 1.0 if digest[4] & 1 else -1.0
    norm = math.sqrt(sum(value * value for value in vector))
    if norm == 0:
        return vector
    return [round(value / norm, 6) for value in vector]


def embed_metadata(name: str, description: str) -> list[float]:
    """Embedding of the metadata level only: the Skill name and description."""
    return embed_text(f"{name.replace('-', ' ')} {description}")
