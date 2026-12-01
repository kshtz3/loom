"""Unit tests for signed plugin manifest validation and deterministic audit bundle export."""
from __future__ import annotations

import base64
import hashlib
from datetime import datetime, timezone
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from audit.exporter import AuditExportBundle, export_audit_bundle
from skills.plugins import (
    PluginManifest,
    PluginValidationError,
    canonical_manifest_payload,
    validate_plugin_manifest,
    verify_plugin_signature,
)

VALID_CHECKSUM = "a" * 64


@pytest.fixture()
def approved_licenses_file(tmp_path: Path) -> Path:
    """Create a temporary approved_licenses.txt for isolated plugin tests."""
    target = tmp_path / "approved_licenses.txt"
    target.write_text("# Approved\nMIT\nApache-2.0\nBSD-3-Clause\n", encoding="utf-8")
    return target


def _base_manifest_dict(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "name": "loom-security-scanner",
        "version": "1.2.0",
        "license": "MIT",
        "skills": ["sast-scan", "secret-check"],
        "roles": ["security-reviewer"],
        "checksum_sha256": VALID_CHECKSUM,
        "signature": "sig-placeholder-valid",
    }
    data.update(overrides)
    return data


def test_validate_plugin_manifest_accepts_valid_manifest(approved_licenses_file: Path) -> None:
    manifest = validate_plugin_manifest(_base_manifest_dict(), approved_licenses_file)
    assert isinstance(manifest, PluginManifest)
    assert manifest.name == "loom-security-scanner"
    assert manifest.license == "MIT"
    assert manifest.skills == ["sast-scan", "secret-check"]


def test_validate_plugin_manifest_ed25519_verification(approved_licenses_file: Path) -> None:
    private_key = Ed25519PrivateKey.generate()
    public_key = private_key.public_key()
    unsigned = PluginManifest.model_validate(_base_manifest_dict())
    sig_bytes = private_key.sign(canonical_manifest_payload(unsigned))
    sig_b64 = base64.b64encode(sig_bytes).decode("ascii")

    signed_dict = _base_manifest_dict(signature=sig_b64)
    verified = validate_plugin_manifest(signed_dict, approved_licenses_file, public_key=public_key)
    assert verify_plugin_signature(verified, public_key=public_key) is True

    tampered_dict = _base_manifest_dict(version="9.9.9", signature=sig_b64)
    with pytest.raises(PluginValidationError, match="signature"):
        validate_plugin_manifest(tampered_dict, approved_licenses_file, public_key=public_key)


@pytest.mark.parametrize("bad_sig", ["", "   ", "unsigned", "NONE", "null"])
def test_validate_plugin_manifest_rejects_unsigned(approved_licenses_file: Path, bad_sig: str) -> None:
    with pytest.raises(PluginValidationError, match="signature"):
        validate_plugin_manifest(_base_manifest_dict(signature=bad_sig), approved_licenses_file)


@pytest.mark.parametrize("bad_license", ["GPL-3.0-only", "Proprietary", "AGPL-3.0"])
def test_validate_plugin_manifest_rejects_unapproved_license(
    approved_licenses_file: Path,
    bad_license: str,
) -> None:
    with pytest.raises(PluginValidationError, match="license"):
        validate_plugin_manifest(_base_manifest_dict(license=bad_license), approved_licenses_file)


def test_validate_plugin_manifest_rejects_bad_checksum(approved_licenses_file: Path) -> None:
    with pytest.raises(PluginValidationError, match="checksum_sha256"):
        validate_plugin_manifest(_base_manifest_dict(checksum_sha256="not-a-sha256"), approved_licenses_file)


def test_export_audit_bundle_jsonl_is_deterministic_and_matches_sha256() -> None:
    ts = datetime(2026, 12, 1, 10, 30, 0, tzinfo=timezone.utc)
    records_a = [
        {"id": 1, "action": "plugin.install", "outcome": "success", "created_at": ts},
        {"id": 2, "action": "secret.rotate", "outcome": "success", "created_at": ts},
    ]
    records_b = [
        {"created_at": ts, "outcome": "success", "action": "plugin.install", "id": 1},
        {"outcome": "success", "created_at": ts, "id": 2, "action": "secret.rotate"},
    ]

    bundle_a = export_audit_bundle(records_a, fmt="jsonl")
    bundle_b = export_audit_bundle(records_b, fmt="jsonl")

    assert isinstance(bundle_a, AuditExportBundle)
    assert bundle_a.data == bundle_b.data
    assert bundle_a.sha256 == bundle_b.sha256
    assert bundle_a.sha256 == hashlib.sha256(bundle_a.data).hexdigest()
    assert bundle_a.record_count == 2
    assert bundle_a.format == "jsonl"
    manifest = bundle_a.manifest()
    assert manifest.sha256 == bundle_a.sha256
    assert manifest.record_count == 2
    assert manifest.format == "jsonl"


def test_export_audit_bundle_csv_is_deterministic_and_matches_sha256() -> None:
    ts = datetime(2026, 12, 1, 10, 30, 0, tzinfo=timezone.utc)
    records = [
        {"id": 10, "action": "audit.export", "project_id": "proj-1", "created_at": ts},
        {"id": 11, "action": "auth.login", "project_id": None, "created_at": ts},
    ]

    bundle = export_audit_bundle(records, fmt="csv")
    text = bundle.data.decode("utf-8")

    assert bundle.format == "csv"
    assert bundle.record_count == 2
    assert bundle.sha256 == hashlib.sha256(bundle.data).hexdigest()
    assert text.startswith("action,created_at,id,project_id\n")
    assert "\r\n" not in text


def test_export_audit_bundle_empty_and_invalid_format() -> None:
    empty_bundle = export_audit_bundle([], fmt="jsonl")
    assert empty_bundle.data == b""
    assert empty_bundle.record_count == 0
    assert empty_bundle.sha256 == hashlib.sha256(b"").hexdigest()

    with pytest.raises(ValueError, match="Unsupported export format"):
        export_audit_bundle([], fmt="xml")
