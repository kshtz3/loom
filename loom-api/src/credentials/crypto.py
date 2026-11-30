"""Encryption at rest and masking for provider credentials and Git tokens.

The key comes from `config.settings.encryption_key` (environment, outside the database). A key of
any length is stretched to a 32 byte Fernet key with SHA-256, so operators can supply a normal
random string. Ciphertext carries no key identifier: rotation re-encrypts every row in one
transaction (see `credentials.service.rotate_encryption_key`).
"""
import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from config import settings
from loom_common.errors import LoomError

MASK_PREFIX = "****"
MASK_VISIBLE = 4
MIN_SECRET_LENGTH = 8


class EncryptionKeyMissing(LoomError):
    """LOOM_ENCRYPTION_KEY is not configured, so secrets cannot be stored or read."""

    status_code = 503
    code = "encryption_key_missing"


class DecryptionFailed(LoomError):
    """The stored ciphertext does not match the configured key."""

    status_code = 500
    code = "decryption_failed"


def _fernet(key: str | None) -> Fernet:
    material = settings.encryption_key if key is None else key
    if not material:
        raise EncryptionKeyMissing("LOOM_ENCRYPTION_KEY is not configured")
    digest = hashlib.sha256(material.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt(plaintext: str, key: str | None = None) -> str:
    """Encrypt a secret with the given key, or the configured key when none is passed."""
    return _fernet(key).encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt(ciphertext: str, key: str | None = None) -> str:
    """Decrypt a value produced by `encrypt`. The error never includes the ciphertext."""
    try:
        return _fernet(key).decrypt(ciphertext.encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise DecryptionFailed("stored secret cannot be decrypted with the supplied key") from exc


def mask(secret: str) -> str:
    """Return a display form that exposes only the last 4 characters."""
    return MASK_PREFIX + secret[-MASK_VISIBLE:]
