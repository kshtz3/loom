"""Tests for plugin active_capabilities aggregation and fail-closed catalog sync (15.1b)."""
from __future__ import annotations

import base64
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from sqlalchemy import delete

from config import settings
from lib.db import SessionLocal
from models.plugin import Plugin
from plugins import registry
from skills.plugins import PluginManifest, canonical_manifest_payload


def _signed_manifest(priv: Ed25519PrivateKey, name: str, version: str = "1.0.0", lic: str = "MIT") -> dict:
    unsigned = PluginManifest(
        name=name,
        version=version,
        license=lic,
        skills=[f"{name}-skill"],
        roles=[f"{name}-role"],
        checksum_sha256="b" * 64,
        signature="temp-sig",
    )
    sig = base64.b64encode(priv.sign(canonical_manifest_payload(unsigned))).decode("ascii")
    data = unsigned.model_dump()
    data["signature"] = sig
    return data


def test_plugin_sync_and_active_capabilities(monkeypatch) -> None:
    """sync_catalog installs valid bundles, skips dupes, rejects invalid, and aggregates enabled capabilities."""
    priv = Ed25519PrivateKey.generate()
    pub_b64 = base64.b64encode(priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode("ascii")
    monkeypatch.setattr(settings, "plugin_trust_keys", pub_b64)

    prefix = f"sync{uuid4().hex[:6]}"
    good_name = f"{prefix}-good"
    bad_name = f"{prefix}-bad-lic"
    good = _signed_manifest(priv, good_name)
    bad = _signed_manifest(priv, bad_name, lic="GPL-3.0-only")

    with SessionLocal() as db:
        try:
            res = registry.sync_catalog(db, [good, bad], actor="admin")
            assert len(res["installed"]) == 1
            assert res["installed"][0]["name"] == good_name
            assert res["skipped"] == []
            assert len(res["rejected"]) == 1
            assert res["rejected"][0]["field"] == "license"

            # Re-syncing the same version skips cleanly.
            res2 = registry.sync_catalog(db, [good], actor="admin")
            assert res2["installed"] == []
            assert res2["skipped"] == [f"{good_name}@1.0.0"]

            # Disabled plugin does not appear in active_capabilities.
            caps_before = registry.active_capabilities(db)
            assert f"{good_name}-skill" not in caps_before["skills"]

            plugin_id = res["installed"][0]["id"]
            registry.set_enabled(db, plugin_id, True, actor="admin")
            caps_after = registry.active_capabilities(db)
            assert f"{good_name}-skill" in caps_after["skills"]
            assert f"{good_name}-role" in caps_after["roles"]
        finally:
            db.execute(delete(Plugin).where(Plugin.name.like(f"{prefix}-%")))
            db.commit()
