"""Signed plugin registry, evidence export and zero-downtime credential rotation (tasks 15.1, 15.2)."""
import base64
import hashlib
import hmac
from pathlib import Path
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient
from sqlalchemy import text
from config import settings
from credentials import crypto, resolve, service
from lib.db import SessionLocal
from models.project import Project
from skills.plugins import PluginManifest, canonical_manifest_payload
CHECKSUM = "b" * 64
SIGNER = Ed25519PrivateKey.generate()
OTHER = Ed25519PrivateKey.generate()
KEY = "plugin-test-key-0123456789abcdef"
SECRET_A = "sk-test-0123456789ABCDWXYZ"
SECRET_B = "sk-test-9876543210ZYXWDCBA"
PROJECT = "plugin-proj"
def public_text(key: Ed25519PrivateKey) -> str:
    raw = key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return base64.b64encode(raw).decode("ascii")
def signed(name: str = "demo-pack", version: str = "1.0.0", license_id: str = "MIT",
           key: Ed25519PrivateKey = SIGNER) -> dict:
    body = {"name": name, "version": version, "license": license_id, "skills": ["a-skill"], "roles": [],
            "checksum_sha256": CHECKSUM, "signature": "placeholder"}
    manifest = PluginManifest.model_validate(body)
    body["signature"] = "ed25519:" + base64.b64encode(key.sign(canonical_manifest_payload(manifest))).decode()
    return body
@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    licenses = tmp_path / "approved.txt"
    licenses.write_text("MIT\nApache-2.0\n", encoding="utf-8")
    monkeypatch.setattr(settings, "approved_licenses_file", str(licenses))
    monkeypatch.setattr(settings, "plugin_trust_keys", public_text(SIGNER))
    monkeypatch.setattr(settings, "encryption_key", KEY)
    monkeypatch.setattr(settings, "signing_key", "signing-key-0123456789abcdef")
    session = SessionLocal()
    session.execute(text("TRUNCATE plugins"))
    session.execute(text("TRUNCATE credential_usage, credential_pool_members, credential_pools, credentials CASCADE"))
    if session.get(Project, PROJECT) is None:
        session.add(Project(id=PROJECT, name="Plugin", root_path="/projects/plugin"))
    session.commit()
    session.close()
    from main import app
    return TestClient(app, headers={"x-loom-token": settings.api_token})
def test_signed_licensed_plugin_installs(client: TestClient) -> None:
    response = client.post("/api/plugins", json=signed())
    assert response.status_code == 201
    data = response.json()
    assert data["signature_verified"] is True and data["enabled"] is False
    assert data["signer_fingerprint"] == hashlib.sha256(
        SIGNER.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).hexdigest()
def test_unsigned_plugin_is_rejected(client: TestClient) -> None:
    body = signed()
    body["signature"] = "unsigned"
    assert client.post("/api/plugins", json=body).status_code == 422
    assert client.get("/api/plugins").json() == []
def test_plugin_signed_by_untrusted_key_is_rejected(client: TestClient) -> None:
    response = client.post("/api/plugins", json=signed(key=OTHER))
    assert response.status_code == 422 and response.json()["error"]["field"] == "signature"
def test_unlicensed_plugin_is_rejected(client: TestClient) -> None:
    response = client.post("/api/plugins", json=signed(license_id="Proprietary"))
    assert response.status_code == 422 and response.json()["error"]["field"] == "license"
def test_no_trust_key_means_nothing_installs(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "plugin_trust_keys", "")
    assert client.post("/api/plugins", json=signed()).status_code == 422
def test_tampered_manifest_is_rejected(client: TestClient) -> None:
    body = signed()
    body["version"] = "9.9.9"
    assert client.post("/api/plugins", json=body).status_code == 422
def test_enable_is_exclusive_per_name_and_pin_moves(client: TestClient) -> None:
    first = client.post("/api/plugins", json=signed(version="1.0.0")).json()["id"]
    second = client.post("/api/plugins", json=signed(version="1.1.0")).json()["id"]
    assert client.post("/api/plugins", json=signed(version="1.0.0")).status_code == 409
    client.put(f"/api/plugins/{first}/enabled", json={"value": True})
    client.put(f"/api/plugins/{second}/enabled", json={"value": True})
    client.put(f"/api/plugins/{first}/pinned", json={"value": True})
    client.put(f"/api/plugins/{second}/pinned", json={"value": True})
    rows = {row["id"]: row for row in client.get("/api/plugins").json()}
    assert (rows[first]["enabled"], rows[second]["enabled"]) == (False, True)
    assert (rows[first]["pinned"], rows[second]["pinned"]) == (False, True)
    assert client.delete(f"/api/plugins/{second}").status_code == 409
    assert client.delete(f"/api/plugins/{first}").status_code == 204
def test_audit_export_has_manifest_and_signature(client: TestClient) -> None:
    client.post("/api/plugins", json=signed())
    data = client.get("/api/audit/export", params={"format": "jsonl"}).json()
    assert hashlib.sha256(data["content"].encode()).hexdigest() == data["sha256"]
    assert data["record_count"] == len(data["content"].splitlines()) >= 1
    expected = hmac.new(settings.signing_key.encode(), data["sha256"].encode(), hashlib.sha256).hexdigest()
    assert data["hmac_sha256"] == expected
    csv = client.get("/api/audit/export", params={"format": "csv"}).json()
    assert csv["format"] == "csv" and csv["content"].startswith("action,")
    assert client.get("/api/audit/export", params={"format": "xml"}).status_code == 422
def test_rotation_keeps_id_and_new_secret_resolves(client: TestClient) -> None:
    db = SessionLocal()
    created = service.create_credential(db, "prov", SECRET_A, {}, None)
    pool = service.create_pool(db, PROJECT, "pool", None)
    service.bind(db, pool["id"], created["id"], None)
    same = client.post(f"/api/credentials/{created['id']}/rotate", json={"secret": SECRET_A})
    assert same.status_code == 409
    rotated = client.post(f"/api/credentials/{created['id']}/rotate", json={"secret": SECRET_B})
    assert rotated.status_code == 200 and SECRET_B not in rotated.text
    assert rotated.json()["credential"]["id"] == created["id"]
    resolved = resolve.resolve(db, PROJECT, "prov")
    assert resolved is not None and resolved["id"] == created["id"] and resolved["secret"] == SECRET_B
    assert crypto.decrypt(service.get_credential(db, created["id"]).encrypted_secret) == SECRET_B
    db.close()
