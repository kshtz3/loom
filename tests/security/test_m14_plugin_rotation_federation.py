"""M14 security and failover verification suite (Task 15.4).

Covers signed plugin bundle rejection, zero-downtime credential secret rotation,
and capability-aware runner node drain task migration.
"""
from __future__ import annotations

import base64
import hashlib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from sqlalchemy import create_engine, delete, func, select
from sqlalchemy.orm import Session, sessionmaker

try:
    import plugins.registry as _probe_registry  # noqa: F401
except ModuleNotFoundError:
    from component_paths import use

    use("loom-api", "loom-common")

import models  # noqa: E402
from config import settings  # noqa: E402
from credentials import crypto, resolve, rotator, service  # noqa: E402
from lib import db as lib_db  # noqa: E402
from lib.exceptions import ConflictError, ValidationFailed  # noqa: E402
from models.audit_log import AuditLog  # noqa: E402
from models.comms import Event  # noqa: E402
from models.credential import (  # noqa: E402
    Credential,
    CredentialPool,
    CredentialPoolMember,
    CredentialUsage,
)
from models.plugin import Plugin  # noqa: E402
from models.project import Project  # noqa: E402
from plugins import registry  # noqa: E402
from scheduler.drain import QueuedTask, drain_and_migrate  # noqa: E402
from scheduler.federation import FederationRegistry, RunnerNode  # noqa: E402
from skills.plugins import (  # noqa: E402
    PluginManifest,
    canonical_manifest_payload,
    verify_plugin_signature,
)

PROJECT = "m14-sec-proj"
ACTOR = "m14-sec-operator"
TEST_ENC_KEY = "m14-test-encryption-key-0123456789abcdef"
SECRET_V1 = "sk-test-rotate-initial-0001"
SECRET_V2 = "sk-test-rotate-second-0002"
SECRET_V3 = "sk-test-rotate-third-0003"
CHECKSUM = "c" * 64
TRUSTED_KEY = Ed25519PrivateKey.generate()
UNTRUSTED_KEY = Ed25519PrivateKey.generate()


def _cleanup_m14_rows(session: Session) -> None:
    cred_ids = list(
        session.scalars(
            select(CredentialPoolMember.credential_id)
            .join(CredentialPool, CredentialPool.id == CredentialPoolMember.pool_id)
            .where(CredentialPool.project_id == PROJECT)
        )
    )
    session.execute(delete(CredentialPool).where(CredentialPool.project_id == PROJECT))
    if cred_ids:
        session.execute(delete(Credential).where(Credential.id.in_(cred_ids)))
    session.execute(delete(Plugin).where(Plugin.name.like("m14-%")))
    session.commit()


def _m14_plugins(db: Session) -> list[dict]:
    return [p for p in registry.list_plugins(db) if p["name"].startswith("m14-")]


def _pub_b64(key: Ed25519PrivateKey) -> str:
    raw = key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return base64.b64encode(raw).decode("ascii")


def _signed_bundle(
    *,
    name: str = "m14-sec-bundle",
    version: str = "1.0.0",
    license_id: str = "MIT",
    skills: list[str] | None = None,
    roles: list[str] | None = None,
    checksum: str = CHECKSUM,
    signer: Ed25519PrivateKey = TRUSTED_KEY,
) -> dict[str, Any]:
    bundle: dict[str, Any] = {
        "name": name,
        "version": version,
        "license": license_id,
        "skills": ["sec-check"] if skills is None else list(skills),
        "roles": ["reviewer"] if roles is None else list(roles),
        "checksum_sha256": checksum,
        "signature": "placeholder",
    }
    manifest = PluginManifest.model_validate(bundle)
    sig = signer.sign(canonical_manifest_payload(manifest))
    bundle["signature"] = "ed25519:" + base64.b64encode(sig).decode("ascii")
    return bundle


def _max_audit_id(db: Session) -> int:
    val = db.scalar(select(func.max(AuditLog.id)))
    return int(val) if val is not None else 0


def _denied_plugin_audits(db: Session, after_id: int) -> list[AuditLog]:
    stmt = (
        select(AuditLog)
        .where(
            AuditLog.id > after_id,
            AuditLog.action == "plugin.install",
            AuditLog.outcome == "denied",
        )
        .order_by(AuditLog.id)
    )
    return list(db.scalars(stmt))


@pytest.fixture
def plugin_policy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Configure an isolated approved-licenses file, plugin trust key, and encryption key."""
    licenses = tmp_path / "approved_licenses.txt"
    licenses.write_text("# Approved for M14 tests\nMIT\nApache-2.0\n", encoding="utf-8")
    monkeypatch.setattr(settings, "approved_licenses_file", str(licenses))
    monkeypatch.setattr(settings, "plugin_trust_keys", _pub_b64(TRUSTED_KEY))
    monkeypatch.setattr(settings, "encryption_key", TEST_ENC_KEY)
    return licenses


@pytest.fixture
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Session]:
    """Provide an isolated database session on loom_test (or throwaway sqlite on host)."""
    if lib_db.engine.dialect.name == "sqlite":
        sqlite_engine = create_engine(
            f"sqlite+pysqlite:///{tmp_path / 'm14_security.db'}",
            connect_args={"check_same_thread": False},
        )
        models.register_all_tables()
        sqlite_tables = [
            Project.__table__,
            Plugin.__table__,
            AuditLog.__table__,
            Event.__table__,
            Credential.__table__,
            CredentialPool.__table__,
            CredentialPoolMember.__table__,
            CredentialUsage.__table__,
        ]
        lib_db.Base.metadata.create_all(bind=sqlite_engine, tables=sqlite_tables)
        local_session = sessionmaker(bind=sqlite_engine, autoflush=False, expire_on_commit=False)
        monkeypatch.setattr(lib_db, "engine", sqlite_engine)
        monkeypatch.setattr(lib_db, "SessionLocal", local_session)
        session = local_session()
        session.add(Project(id=PROJECT, name="M14 Security", root_path="/projects/m14-sec"))
        session.commit()
        try:
            yield session
        finally:
            session.close()
            sqlite_engine.dispose()
        return

    assert lib_db.engine.url.database == "loom_test", (
        f"refusing to run against non-test database {lib_db.engine.url.database}"
    )
    session = lib_db.SessionLocal()
    _cleanup_m14_rows(session)
    if session.get(Project, PROJECT) is None:
        session.add(Project(id=PROJECT, name="M14 Security", root_path="/projects/m14-sec"))
    session.commit()
    try:
        yield session
    finally:
        session.rollback()
        _cleanup_m14_rows(session)
        session.close()


def test_signed_trusted_approved_plugin_installs_baseline(db: Session, plugin_policy: Path) -> None:
    """Positive control: a trusted Ed25519 signature and approved license install cleanly."""
    installed = registry.install(db, _signed_bundle(), actor=ACTOR)
    expected_fp = hashlib.sha256(
        TRUSTED_KEY.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    ).hexdigest()
    assert installed["name"] == "m14-sec-bundle"
    assert installed["signature_verified"] is True
    assert installed["signer_fingerprint"] == expected_fp
    assert installed["enabled"] is False
    assert len(_m14_plugins(db)) == 1


@pytest.mark.parametrize("bad_signature", [None, "", "   ", "unsigned", "NONE", "null"])
def test_unsigned_plugin_bundle_rejected_fail_closed(
    db: Session,
    plugin_policy: Path,
    bad_signature: object,
) -> None:
    """Requirement 1: unsigned or missing-signature plugin bundles are rejected fail-closed."""
    before_id = _max_audit_id(db)
    bundle = _signed_bundle()
    if bad_signature is None:
        bundle.pop("signature")
    else:
        bundle["signature"] = bad_signature

    with pytest.raises(ValidationFailed) as exc:
        registry.install(db, bundle, actor=ACTOR)

    assert exc.value.field == "signature"
    assert _m14_plugins(db) == []
    assert _denied_plugin_audits(db, before_id)


@pytest.mark.parametrize("trust_config", ["", "   ", "not-a-valid-key,invalid-hex"])
def test_empty_or_unparseable_trust_keys_fail_closed(
    db: Session,
    plugin_policy: Path,
    monkeypatch: pytest.MonkeyPatch,
    trust_config: str,
) -> None:
    """Fail-closed: no valid trust key configured means no plugin can be installed."""
    monkeypatch.setattr(settings, "plugin_trust_keys", trust_config)
    before_id = _max_audit_id(db)

    with pytest.raises(ValidationFailed) as exc:
        registry.install(db, _signed_bundle(), actor=ACTOR)

    assert exc.value.field == "signature"
    assert _m14_plugins(db) == []
    assert _denied_plugin_audits(db, before_id)


@pytest.mark.parametrize(
    ("field", "mutated_value"),
    [
        ("version", "9.9.9"),
        ("name", "m14-tampered-bundle"),
        ("license", "Apache-2.0"),
        ("checksum_sha256", "d" * 64),
        ("skills", ["sec-check", "injected-skill"]),
        ("roles", ["admin-override"]),
    ],
)
def test_tampered_plugin_manifest_fails_signature_verification(
    db: Session,
    plugin_policy: Path,
    field: str,
    mutated_value: Any,
) -> None:
    """Requirement 2: any post-signing modification to manifest or payload fails verification."""
    before_id = _max_audit_id(db)
    bundle = _signed_bundle()
    bundle[field] = mutated_value

    with pytest.raises(ValidationFailed) as exc:
        registry.install(db, bundle, actor=ACTOR)

    assert exc.value.field == "signature"
    assert _m14_plugins(db) == []
    assert _denied_plugin_audits(db, before_id)


def test_corrupted_signature_bytes_rejected(db: Session, plugin_policy: Path) -> None:
    """Requirement 2b: flipping bits in an Ed25519 signature fails verification."""
    before_id = _max_audit_id(db)
    bundle = _signed_bundle()
    raw_b64 = bundle["signature"].removeprefix("ed25519:")
    sig_bytes = bytearray(base64.b64decode(raw_b64))
    sig_bytes[0] ^= 0xFF
    bundle["signature"] = "ed25519:" + base64.b64encode(bytes(sig_bytes)).decode("ascii")

    with pytest.raises(ValidationFailed) as exc:
        registry.install(db, bundle, actor=ACTOR)

    assert exc.value.field == "signature"
    assert _m14_plugins(db) == []
    assert _denied_plugin_audits(db, before_id)


def test_untrusted_signer_key_rejected(
    db: Session,
    plugin_policy: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Requirement 3: a valid Ed25519 signature from an untrusted key is rejected."""
    bundle = _signed_bundle(signer=UNTRUSTED_KEY)
    manifest = PluginManifest.model_validate(bundle)
    assert verify_plugin_signature(manifest, public_key=UNTRUSTED_KEY.public_key()) is True

    monkeypatch.setattr(settings, "plugin_trust_keys", f"malformed-entry, {_pub_b64(TRUSTED_KEY)}")
    before_id = _max_audit_id(db)

    with pytest.raises(ValidationFailed) as exc:
        registry.install(db, bundle, actor=ACTOR)

    assert exc.value.field == "signature"
    assert _m14_plugins(db) == []
    assert _denied_plugin_audits(db, before_id)


@pytest.mark.parametrize("bad_license", ["GPL-3.0-only", "AGPL-3.0", "Proprietary"])
def test_unapproved_license_rejected_even_when_signed_by_trusted_key(
    db: Session,
    plugin_policy: Path,
    bad_license: str,
) -> None:
    """Requirement 4: trusted signature does not bypass the approved license gate."""
    before_id = _max_audit_id(db)
    bundle = _signed_bundle(license_id=bad_license, signer=TRUSTED_KEY)

    with pytest.raises(ValidationFailed) as exc:
        registry.install(db, bundle, actor=ACTOR)

    assert exc.value.field == "license"
    assert _m14_plugins(db) == []
    assert _denied_plugin_audits(db, before_id)


def test_missing_approved_licenses_file_fails_closed(
    db: Session,
    plugin_policy: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Requirement 4b: missing approved_licenses.txt approves zero licenses."""
    monkeypatch.setattr(settings, "approved_licenses_file", str(plugin_policy.parent / "missing.txt"))
    before_id = _max_audit_id(db)

    with pytest.raises(ValidationFailed) as exc:
        registry.install(db, _signed_bundle(license_id="MIT", signer=TRUSTED_KEY), actor=ACTOR)

    assert exc.value.field == "license"
    assert _m14_plugins(db) == []
    assert _denied_plugin_audits(db, before_id)


def test_zero_downtime_rotation_preserves_id_pool_bindings_and_usage(
    db: Session,
    plugin_policy: Path,
) -> None:
    """Requirement 5: rotator.rotate keeps ID, pool bindings, and usage so resolve sees new secret."""
    created = service.create_credential(db, "openai", SECRET_V1, {}, actor=ACTOR)
    cred_id = created["id"]
    pool = service.create_pool(db, PROJECT, "rotation-pool", actor=ACTOR)
    service.bind(db, pool["id"], cred_id, actor=ACTOR)
    service.record_usage(db, cred_id, requests=2, tokens=150, cost_cents=7)

    initial_resolved = resolve.resolve(db, PROJECT, "openai")
    assert initial_resolved == {"id": cred_id, "provider": "openai", "secret": SECRET_V1}

    before_id = _max_audit_id(db)
    rotated = rotator.rotate(db, cred_id, SECRET_V2, actor=ACTOR)

    assert rotated["credential"]["id"] == cred_id
    assert rotated["credential"]["masked"] == crypto.mask(SECRET_V2)
    assert rotated["rotated_at"]
    assert SECRET_V2 not in str(rotated)
    assert SECRET_V1 not in str(rotated)

    pools = service.list_pools(db, PROJECT)
    assert len(pools) == 1
    assert pools[0]["id"] == pool["id"]
    assert pools[0]["credential_ids"] == [cred_id]

    usage = service.usage_view(db, cred_id)
    assert usage["requests"] == 2
    assert usage["tokens"] == 150
    assert usage["cost_cents"] == 7

    next_resolved = resolve.resolve(db, PROJECT, "openai")
    assert next_resolved == {"id": cred_id, "provider": "openai", "secret": SECRET_V2}

    rotator.rotate(db, cred_id, SECRET_V3, actor=ACTOR)
    third_resolved = resolve.resolve(db, PROJECT, "openai")
    assert third_resolved == {"id": cred_id, "provider": "openai", "secret": SECRET_V3}

    rotate_audits = list(
        db.scalars(
            select(AuditLog)
            .where(AuditLog.id > before_id, AuditLog.action == "credential.rotate_secret")
            .order_by(AuditLog.id)
        )
    )
    assert len(rotate_audits) == 2
    for entry in rotate_audits:
        assert cred_id in entry.target
        assert SECRET_V2 not in entry.target
        assert SECRET_V3 not in entry.target


def test_rotation_guardrails_reject_short_or_unchanged_secret(
    db: Session,
    plugin_policy: Path,
) -> None:
    """Rotation refuses short secrets or no-op rotations without altering the active secret."""
    cred_id = service.create_credential(db, "openai", SECRET_V1, {}, actor=ACTOR)["id"]
    pool = service.create_pool(db, PROJECT, "guard-pool", actor=ACTOR)
    service.bind(db, pool["id"], cred_id, actor=ACTOR)

    with pytest.raises(ValidationFailed) as short_exc:
        rotator.rotate(db, cred_id, "short", actor=ACTOR)
    assert short_exc.value.field == "secret"

    with pytest.raises(ConflictError) as same_exc:
        rotator.rotate(db, cred_id, SECRET_V1, actor=ACTOR)
    assert same_exc.value.field == "secret"

    resolved = resolve.resolve(db, PROJECT, "openai")
    assert resolved == {"id": cred_id, "provider": "openai", "secret": SECRET_V1}


def test_drain_and_migrate_cordons_node_respects_capabilities_and_load() -> None:
    """Requirement 6a: drain_and_migrate cordons node and schedules onto best eligible ready node."""
    reg = FederationRegistry()
    reg.register_node(RunnerNode("src-node", arch="x86_64", gpu=True, tags={"cuda", "ssd"}, max_sandboxes=10, active_sandboxes=1))
    reg.register_node(RunnerNode("offline-gpu", arch="x86_64", gpu=True, tags={"cuda", "ssd"}, max_sandboxes=10, active_sandboxes=0, status="offline"))
    reg.register_node(RunnerNode("draining-gpu", arch="x86_64", gpu=True, tags={"cuda", "ssd"}, max_sandboxes=10, active_sandboxes=0, status="draining"))
    reg.register_node(RunnerNode("full-gpu", arch="x86_64", gpu=True, tags={"cuda", "ssd"}, max_sandboxes=2, active_sandboxes=2))
    reg.register_node(RunnerNode("gpu-busy", arch="x86_64", gpu=True, tags={"cuda", "ssd"}, max_sandboxes=4, active_sandboxes=2))
    reg.register_node(RunnerNode("gpu-light", arch="x86_64", gpu=True, tags={"cuda", "ssd"}, max_sandboxes=4, active_sandboxes=0))
    reg.register_node(RunnerNode("arm-worker", arch="arm64", gpu=False, tags={"ssd"}, max_sandboxes=2, active_sandboxes=0))

    queued = [
        QueuedTask("t-gpu-1", required_arch="x86_64", requires_gpu=True, required_tags=frozenset({"cuda", "ssd"})),
        QueuedTask("t-arm-1", required_arch="arm64", required_tags=frozenset({"ssd"})),
        QueuedTask("t-gpu-2", required_arch="x86_64", requires_gpu=True, required_tags=frozenset({"cuda"})),
    ]
    result = drain_and_migrate(reg, "src-node", queued)

    assert reg.get_node("src-node").status == "draining"
    assert result.stranded == []
    assert result.moved["t-gpu-1"] == "gpu-light"
    assert result.moved["t-arm-1"] == "arm-worker"
    assert result.moved["t-gpu-2"] == "gpu-light"
    assert reg.get_node("gpu-light").active_sandboxes == 2
    assert reg.get_node("arm-worker").active_sandboxes == 1
    assert "src-node" not in result.moved.values()
    assert "offline-gpu" not in result.moved.values()
    assert "draining-gpu" not in result.moved.values()
    assert "full-gpu" not in result.moved.values()


def test_drain_and_migrate_reports_stranded_tasks_with_zero_silent_drops() -> None:
    """Requirement 6b: unschedulable tasks are reported in stranded with zero silent drops."""
    reg = FederationRegistry()
    reg.register_node(RunnerNode("src-node", arch="x86_64", gpu=True, tags={"cuda", "nvme"}, max_sandboxes=4))
    reg.register_node(RunnerNode("cpu-small", arch="x86_64", gpu=False, tags={"ssd"}, max_sandboxes=1, active_sandboxes=0))

    queued = [
        QueuedTask("t-cpu-fit", required_arch="x86_64", required_tags=frozenset({"ssd"})),
        QueuedTask("t-cpu-overflow", required_arch="x86_64", required_tags=frozenset({"ssd"})),
        QueuedTask("t-gpu-missing", requires_gpu=True),
        QueuedTask("t-arch-missing", required_arch="riscv64"),
        QueuedTask("t-tag-missing", required_tags=frozenset({"nvme"})),
    ]
    result = drain_and_migrate(reg, "src-node", queued)

    assert reg.get_node("src-node").status == "draining"
    assert result.moved == {"t-cpu-fit": "cpu-small"}
    assert result.stranded == ["t-cpu-overflow", "t-gpu-missing", "t-arch-missing", "t-tag-missing"]
    all_input_ids = {t.task_id for t in queued}
    moved_ids = set(result.moved)
    stranded_ids = set(result.stranded)
    assert moved_ids | stranded_ids == all_input_ids
    assert moved_ids.isdisjoint(stranded_ids)

    empty_res = drain_and_migrate(reg, "cpu-small", [])
    assert reg.get_node("cpu-small").status == "draining"
    assert empty_res.moved == {} and empty_res.stranded == []

    with pytest.raises(KeyError):
        drain_and_migrate(reg, "nonexistent-node", [])
