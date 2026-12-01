"""Signed plugin manifest schema and validation for Loom skills and roles."""
from __future__ import annotations

import base64
import binascii
import json
import re
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import load_pem_public_key
from pydantic import BaseModel, Field, ValidationError, field_validator

from skills.licenses import load_approved

SHA256_HEX_RE = re.compile(r"^[0-9a-fA-F]{64}$")
PLUGIN_NAME_RE = re.compile(r"^[a-z0-9]+(?:[-_.][a-z0-9]+)*$")
REJECTED_SIGNATURE_PLACEHOLDERS = frozenset({"", "none", "null", "unsigned"})


class PluginValidationError(ValueError):
    """Raised when a plugin manifest fails schema, license, or signature checks."""

    def __init__(self, field: str, message: str) -> None:
        super().__init__(f"{field}: {message}")
        self.field = field
        self.message = message


class PluginManifest(BaseModel):
    """Validated metadata and integrity fields for a Loom plugin bundle."""

    name: str = Field(min_length=1, max_length=128)
    version: str = Field(min_length=1, max_length=64)
    license: str = Field(min_length=1, max_length=128)
    skills: list[str] = Field(default_factory=list)
    roles: list[str] = Field(default_factory=list)
    checksum_sha256: str
    signature: str

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not PLUGIN_NAME_RE.fullmatch(cleaned):
            raise ValueError("must be lowercase alphanumeric with '-', '_' or '.' separators")
        return cleaned

    @field_validator("version", "license")
    @classmethod
    def _validate_non_empty(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("must not be empty")
        return cleaned

    @field_validator("checksum_sha256")
    @classmethod
    def _validate_checksum(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if not SHA256_HEX_RE.fullmatch(cleaned):
            raise ValueError("must be a 64-character hexadecimal SHA-256 digest")
        return cleaned

    @field_validator("signature")
    @classmethod
    def _validate_signature(cls, value: str) -> str:
        cleaned = value.strip()
        if cleaned.lower() in REJECTED_SIGNATURE_PLACEHOLDERS:
            raise ValueError("must be a non-empty signature")
        return cleaned


def canonical_manifest_payload(manifest: PluginManifest) -> bytes:
    """Return deterministic canonical JSON bytes covered by a plugin signature."""
    payload = {
        "name": manifest.name,
        "version": manifest.version,
        "license": manifest.license,
        "skills": list(manifest.skills),
        "roles": list(manifest.roles),
        "checksum_sha256": manifest.checksum_sha256,
    }
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _decode_signature(signature: str) -> bytes | None:
    """Decode a hex or base64 signature string into raw bytes, or None if invalid."""
    raw = signature.removeprefix("ed25519:").strip()
    if not raw:
        return None
    if re.fullmatch(r"[0-9a-fA-F]+", raw) and len(raw) % 2 == 0:
        return bytes.fromhex(raw)
    try:
        return base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError):
        return None


def _load_ed25519_key(public_key: Ed25519PublicKey | bytes | str) -> Ed25519PublicKey | None:
    """Load an Ed25519 public key from a key object, PEM bytes, raw bytes, or hex/base64."""
    if isinstance(public_key, Ed25519PublicKey):
        return public_key
    key_bytes = public_key.encode("utf-8") if isinstance(public_key, str) else public_key
    if key_bytes.startswith(b"-----BEGIN"):
        loaded = load_pem_public_key(key_bytes)
        return loaded if isinstance(loaded, Ed25519PublicKey) else None
    if len(key_bytes) == 32:
        return Ed25519PublicKey.from_public_bytes(key_bytes)
    if isinstance(public_key, str):
        decoded = _decode_signature(public_key)
        if decoded is not None and len(decoded) == 32:
            return Ed25519PublicKey.from_public_bytes(decoded)
    return None


def load_public_key(public_key: Ed25519PublicKey | bytes | str) -> Ed25519PublicKey | None:
    """Return an Ed25519 public key from a key object, PEM, raw bytes or hex/base64 text, or None."""
    try:
        return _load_ed25519_key(public_key)
    except ValueError:
        return None
def verify_plugin_signature(
    manifest: PluginManifest,
    public_key: Ed25519PublicKey | bytes | str | None = None,
) -> bool:
    """Verify plugin checksum format and signature.

    When `public_key` is provided, performs Ed25519 verification against the
    canonical manifest payload. Without a key, validates structural integrity
    of the checksum and non-empty signature.
    """
    if not SHA256_HEX_RE.fullmatch(manifest.checksum_sha256):
        return False
    if manifest.signature.strip().lower() in REJECTED_SIGNATURE_PLACEHOLDERS:
        return False
    if public_key is None:
        return True
    key_obj = _load_ed25519_key(public_key)
    sig_bytes = _decode_signature(manifest.signature)
    if key_obj is None or sig_bytes is None:
        return False
    try:
        key_obj.verify(sig_bytes, canonical_manifest_payload(manifest))
        return True
    except InvalidSignature:
        return False


def validate_plugin_manifest(
    manifest_dict: dict[str, Any],
    approved_licenses_path: str | Path | None = None,
    public_key: Ed25519PublicKey | bytes | str | None = None,
) -> PluginManifest:
    """Validate a plugin manifest dict against schema, approved licenses, and signature."""
    if not isinstance(manifest_dict, dict):
        raise PluginValidationError("manifest", "must be a mapping")
    try:
        manifest = PluginManifest.model_validate(manifest_dict)
    except ValidationError as exc:
        first = exc.errors()[0]
        loc = ".".join(str(part) for part in first.get("loc", ("manifest",)))
        raise PluginValidationError(loc, str(first.get("msg", "invalid value"))) from exc

    approved = load_approved(str(approved_licenses_path) if approved_licenses_path is not None else None)
    if manifest.license.strip().lower() not in approved:
        raise PluginValidationError("license", f"license '{manifest.license}' is not in approved_licenses.txt")

    if not verify_plugin_signature(manifest, public_key=public_key):
        raise PluginValidationError("signature", "plugin signature or checksum verification failed")

    return manifest
