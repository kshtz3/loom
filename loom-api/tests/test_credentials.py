"""Credentials module: encryption, masking, key rotation, pools, usage and selection."""
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from config import settings
from credentials import crypto, service
from credentials.selection import Candidate, Requirements, select_credential
from lib.db import SessionLocal
from lib.exceptions import ConflictError
from lib.timeutil import utcnow
from models.audit_log import AuditLog
from models.credential import Credential
from models.project import Project

KEY_A = "test-key-A-0123456789abcdef"
KEY_B = "test-key-B-0123456789abcdef"
SECRET = "sk-test-0123456789ABCDWXYZ"
PROJECT = "cred-proj"
CREDENTIAL_TABLES = "credential_usage, credential_pool_members, credential_pools, credentials"


@pytest.fixture(autouse=True)
def encryption_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "encryption_key", KEY_A)


@pytest.fixture
def db():
    session = SessionLocal()
    session.execute(text(f"TRUNCATE {CREDENTIAL_TABLES} CASCADE"))
    if session.get(Project, PROJECT) is None:
        session.add(Project(id=PROJECT, name="Cred", root_path="/projects/cred"))
    session.commit()
    yield session
    session.execute(text(f"TRUNCATE {CREDENTIAL_TABLES} CASCADE"))
    session.commit()
    session.close()


def _audit_targets(prefix: str) -> list[str]:
    with SessionLocal() as s:
        rows = s.scalars(select(AuditLog.target).where(AuditLog.action.like(prefix + "%")))
        return list(rows)


def test_encrypt_round_trip_and_ciphertext_hides_secret() -> None:
    token = crypto.encrypt(SECRET)
    assert SECRET not in token and crypto.decrypt(token) == SECRET


def test_missing_key_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "encryption_key", "")
    with pytest.raises(crypto.EncryptionKeyMissing):
        crypto.encrypt(SECRET)


def test_wrong_key_fails_without_leaking() -> None:
    token = crypto.encrypt(SECRET, KEY_B)
    with pytest.raises(crypto.DecryptionFailed) as caught:
        crypto.decrypt(token)
    assert token not in str(caught.value)


def test_mask_shows_only_last_four() -> None:
    assert crypto.mask(SECRET) == "****WXYZ"


def test_create_masks_everywhere_and_stores_ciphertext(db) -> None:
    view = service.create_credential(db, "openai", SECRET, {"request_limit": 10})
    assert view["masked"] == "****WXYZ" and SECRET not in str(view)
    row = db.get(Credential, view["id"])
    assert row.encrypted_secret != SECRET and crypto.decrypt(row.encrypted_secret) == SECRET
    targets = _audit_targets("credential.create")
    assert any(view["id"] in t and "****WXYZ" in t for t in targets)
    assert not any(SECRET in t for t in targets)


def test_key_rotation_keeps_every_secret(db) -> None:
    secrets = [f"secret-value-number-{i:04d}" for i in range(5)]
    ids = [service.create_credential(db, "p", s, {})["id"] for s in secrets]
    assert service.rotate_encryption_key(db, KEY_A, KEY_B) == 5
    for cred_id, secret in zip(ids, secrets):
        stored = db.get(Credential, cred_id).encrypted_secret
        assert crypto.decrypt(stored, KEY_B) == secret
        with pytest.raises(crypto.DecryptionFailed):
            crypto.decrypt(stored, KEY_A)


def test_rotation_with_wrong_old_key_changes_nothing(db) -> None:
    cred_id = service.create_credential(db, "p", SECRET, {})["id"]
    before = db.get(Credential, cred_id).encrypted_secret
    with pytest.raises(crypto.DecryptionFailed):
        service.rotate_encryption_key(db, KEY_B, "another-key-0123456789")
    db.expire_all()
    assert db.get(Credential, cred_id).encrypted_secret == before


def test_pool_binding_and_duplicate_name(db) -> None:
    cred_id = service.create_credential(db, "p", SECRET, {})["id"]
    pool = service.create_pool(db, PROJECT, "main")
    with pytest.raises(ConflictError):
        service.create_pool(db, PROJECT, "main")
    bound = service.bind(db, pool["id"], cred_id)
    assert bound["credential_ids"] == [cred_id]
    assert service.unbind(db, pool["id"], cred_id)["credential_ids"] == []
    for action in ("credential_pool.create", "credential_pool.bind", "credential_pool.unbind"):
        assert _audit_targets(action)


def test_usage_headroom_and_pool_only_selection(db) -> None:
    inside = service.create_credential(db, "p", SECRET, {"request_limit": 2})["id"]
    outside = service.create_credential(db, "p", "outside-secret-0001", {})["id"]
    pool = service.create_pool(db, PROJECT, "main")["id"]
    service.bind(db, pool, inside)
    assert service.select_for_pool(db, pool)["id"] == inside
    service.record_usage(db, inside, requests=2, tokens=50)
    usage = service.usage_view(db, inside)
    assert usage["requests"] == 2 and usage["headroom"]["requests"] == 0
    assert service.select_for_pool(db, pool) is None
    assert outside not in str(service.list_pools(db, PROJECT))


def test_replace_secret_and_delete_are_audited(db) -> None:
    cred_id = service.create_credential(db, "p", SECRET, {})["id"]
    view = service.replace_secret(db, cred_id, "brand-new-secret-9999")
    assert view["masked"] == "****9999"
    service.delete_credential(db, cred_id)
    assert _audit_targets("credential.rotate_secret") and _audit_targets("credential.delete")


def _cand(cid: str, **kw) -> Candidate:
    return Candidate(cid, kw.pop("provider", "p"), **kw)


def test_select_skips_exhausted_excluded_and_wrong_provider() -> None:
    pool = [_cand("a", request_limit=1, used_requests=1), _cand("b"), _cand("c", provider="other")]
    assert select_credential(pool).id == "b"
    assert select_credential(pool, Requirements(provider="other")).id == "c"
    assert select_credential(pool, exclude={"b", "c"}) is None
    assert select_credential([]) is None


def test_select_prefers_most_headroom_then_least_recently_used() -> None:
    now = utcnow()
    pool = [
        _cand("low", request_limit=10, used_requests=9),
        _cand("recent", request_limit=10, used_requests=0, last_used_at=now),
        _cand("old", request_limit=10, used_requests=0, last_used_at=now - timedelta(hours=1)),
    ]
    assert select_credential(pool).id == "old"


def test_credential_routes_never_return_the_secret(db) -> None:
    from main import app
    client = TestClient(app, headers={"x-loom-token": settings.api_token})
    created = client.post("/api/credentials", json={"provider": "p", "secret": SECRET})
    assert created.status_code == 201 and SECRET not in created.text
    listing = client.get("/api/credentials")
    assert SECRET not in listing.text and "encrypted" not in listing.text
    short = client.post("/api/credentials", json={"provider": "p", "secret": "short"})
    assert short.status_code == 422
