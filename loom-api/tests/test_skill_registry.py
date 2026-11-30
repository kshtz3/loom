"""Skill_Registry import, versioning, license gate, and the Model_Preset store.

**Validates: Requirements 44.1, 44.2, 44.3, 44.4, 44.6, 45.1, 45.2, 45.3, 45.5**
"""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, text, update
from sqlalchemy.exc import DBAPIError

from config import settings
from lib.db import SessionLocal
from lib.exceptions import ConflictError, NotFoundError
from main import app
from models.identity import User
from models.preset import Preset
from models.project import Project
from models.skill import Skill, SkillResource, SkillVersion
from rbac import accounts
from skills import licenses, presets, registry
from skills.embedding import EMBEDDING_DIMENSIONS
from skills.validator import SkillValidationError

PROJECT = "skills-proj"
APPROVED = frozenset({"mit"})
TABLES = "preset_skills, presets, skill_outcomes, skill_activations, skill_resources, skill_versions, skills"


def _write(root: Path, name: str, body: str = "Steps.", license_id: str | None = "MIT",
           resources: dict[str, str] | None = None) -> Path:
    folder = root / name
    folder.mkdir(parents=True, exist_ok=True)
    lines = ["---", f"name: {name}", "description: Does a thing. Use when asked.", *(
        [f"license: {license_id}"] if license_id else []), "---", body]
    (folder / "SKILL.md").write_text("\n".join(lines), encoding="utf-8")
    for relative, content in (resources or {}).items():
        target = folder / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    return folder


@pytest.fixture
def db():
    session = SessionLocal()
    session.execute(text(f"TRUNCATE {TABLES} CASCADE"))
    if session.get(Project, PROJECT) is None:
        session.add(Project(id=PROJECT, name="Skills", root_path="/projects/skills"))
    session.commit()
    yield session
    session.rollback()
    session.execute(text(f"TRUNCATE {TABLES} CASCADE"))
    session.commit()
    session.close()


def _import(db, folder: Path, **kwargs):
    return registry.import_skill(db, folder, approved=APPROVED, **kwargs)


def test_import_records_version_checksum_license_source_and_embedding(db, tmp_path: Path) -> None:
    folder = _write(tmp_path, "code-review", resources={"scripts/run.sh": "echo hi", "references/a.md": "A"})
    result = _import(db, folder, source_url="https://example.com/skills")
    assert result.created and result.version.version == 1 and len(result.version.checksum) == 64
    assert result.skill.license == "MIT" and result.skill.source_url == "https://example.com/skills"
    assert len(result.version.embedding) == EMBEDDING_DIMENSIONS
    kinds = {r.relative_path: r.kind for r in db.scalars(select(SkillResource))}
    assert kinds == {"scripts/run.sh": "script", "references/a.md": "reference"}
    assert result.skill.enabled is False


def test_reimport_same_content_adds_no_version_and_changed_content_appends(db, tmp_path: Path) -> None:
    folder = _write(tmp_path, "tdd-loop")
    first = _import(db, folder)
    again = _import(db, folder)
    assert not again.created and again.version.id == first.version.id
    _write(tmp_path, "tdd-loop", body="Changed steps.")
    changed = _import(db, folder)
    assert changed.created and changed.version.version == 2
    versions = registry.version_history(db, first.skill.id)
    assert [v["version"] for v in versions] == [2, 1]
    assert db.get(SkillVersion, first.version.id).body_text.strip() == "Steps."


def test_resource_change_alone_creates_a_new_version(db, tmp_path: Path) -> None:
    folder = _write(tmp_path, "git-safety", resources={"scripts/a.sh": "one"})
    _import(db, folder)
    (folder / "scripts" / "a.sh").write_text("two", encoding="utf-8")
    assert _import(db, folder).version.version == 2


def test_invalid_frontmatter_is_rejected_with_field_and_stores_nothing(db, tmp_path: Path) -> None:
    folder = tmp_path / "wrong-dir"
    _write(tmp_path, "other-name")
    folder.mkdir()
    (folder / "SKILL.md").write_text((tmp_path / "other-name" / "SKILL.md").read_text(encoding="utf-8"))
    with pytest.raises(SkillValidationError) as caught:
        _import(db, folder)
    assert caught.value.field == "name"
    assert db.scalar(select(Skill)) is None


def test_nested_resource_folder_is_rejected(db, tmp_path: Path) -> None:
    folder = _write(tmp_path, "nest-skill", resources={"references/deep/x.md": "x"})
    with pytest.raises(SkillValidationError):
        _import(db, folder)


def test_source_or_trust_change_for_existing_skill_conflicts(db, tmp_path: Path) -> None:
    folder = _write(tmp_path, "migration-safety")
    _import(db, folder, source_url="https://a.example/x")
    with pytest.raises(ConflictError):
        _import(db, folder, source_url="https://b.example/x")
    with pytest.raises(ConflictError):
        _import(db, folder, source_url="https://a.example/x", in_house=True)


@pytest.mark.parametrize("license_id,in_house,expect", [("MIT", False, True), ("mit", False, True),
                                                         ("GPL-3.0-only", False, False), (None, False, False),
                                                         ("GPL-3.0-only", True, True), (None, True, True)])
def test_enable_follows_the_license_gate(db, tmp_path: Path, license_id, in_house, expect) -> None:
    result = _import(db, _write(tmp_path, "gate-skill", license_id=license_id), in_house=in_house)
    if expect:
        assert registry.set_enabled(db, result.skill.id, True, approved=APPROVED)["enabled"] is True
    else:
        with pytest.raises(ConflictError):
            registry.set_enabled(db, result.skill.id, True, approved=APPROVED)
        assert db.get(Skill, result.skill.id).enabled is False


def test_disable_always_works_and_license_change_on_reimport_disables(db, tmp_path: Path) -> None:
    folder = _write(tmp_path, "lic-skill")
    skill = _import(db, folder).skill
    registry.set_enabled(db, skill.id, True, approved=APPROVED)
    _write(tmp_path, "lic-skill", license_id="GPL-3.0-only")
    _import(db, folder)
    assert db.get(Skill, skill.id).enabled is False
    assert registry.set_enabled(db, skill.id, False)["enabled"] is False


def test_approved_license_file_parsing_and_missing_file(tmp_path: Path) -> None:
    listing = tmp_path / "approved.txt"
    listing.write_text("# comment\n\nMIT\n Apache-2.0 \n", encoding="utf-8")
    assert licenses.load_approved(str(listing)) == {"mit", "apache-2.0"}
    assert licenses.load_approved(str(tmp_path / "none.txt")) == frozenset()


def test_shipped_license_list_is_readable_by_the_service() -> None:
    assert "mit" in licenses.load_approved(settings.approved_licenses_file)


def test_skill_version_rows_cannot_be_updated(db, tmp_path: Path) -> None:
    version = _import(db, _write(tmp_path, "frozen-skill")).version
    with pytest.raises(DBAPIError):
        db.execute(update(SkillVersion).where(SkillVersion.id == version.id).values(body_text="tampered"))
        db.commit()
    db.rollback()


def _enabled_skill(db, tmp_path: Path, name: str) -> Skill:
    skill = _import(db, _write(tmp_path, name)).skill
    registry.set_enabled(db, skill.id, True, approved=APPROVED)
    return skill


def _preset(db, skill_ids: list[str], **kwargs) -> dict:
    values = {"name": "dev", "role_id": "developer", "model_route": {"provider": "ollama", "model": "qwen"},
              "token_budget": 8000, "skill_ids": skill_ids}
    return presets.create_preset(db, **{**values, **kwargs})


def test_preset_versions_append_and_keep_history(db, tmp_path: Path) -> None:
    skill = _enabled_skill(db, tmp_path, "preset-skill")
    first = _preset(db, [skill.id])
    second = presets.update_preset(db, first["id"], {"token_budget": 9000})
    third = presets.update_preset(db, first["id"], {"skill_ids": []})
    assert (first["version"], second["version"], third["version"]) == (1, 2, 3)
    assert second["skill_ids"] == [skill.id] and third["skill_ids"] == []
    history = presets.version_history(db, first["id"])
    assert [h["token_budget"] for h in history] == [9000, 9000, 8000]
    assert [p["version"] for p in presets.list_presets(db)] == [3]


def test_preset_naming_a_disabled_or_unknown_skill_is_rejected(db, tmp_path: Path) -> None:
    disabled = _import(db, _write(tmp_path, "off-skill")).skill
    with pytest.raises(ConflictError) as caught:
        _preset(db, [disabled.id])
    assert "off-skill" in caught.value.message and caught.value.field == "skill_ids"
    with pytest.raises(NotFoundError):
        _preset(db, ["skl_missing"])
    assert db.scalar(select(Preset)) is None


def test_update_is_rejected_after_a_kept_skill_is_disabled(db, tmp_path: Path) -> None:
    skill = _enabled_skill(db, tmp_path, "later-off")
    saved = _preset(db, [skill.id])
    registry.set_enabled(db, skill.id, False)
    with pytest.raises(ConflictError):
        presets.update_preset(db, saved["id"], {"token_budget": 5})


def test_global_and_project_scopes_are_separate(db) -> None:
    _preset(db, [], name="shared")
    _preset(db, [], name="local", project_id=PROJECT)
    _preset(db, [], name="shared", project_id=PROJECT)
    assert sorted(p["name"] for p in presets.list_presets(db)) == ["shared"]
    visible = presets.list_presets(db, PROJECT)
    assert sorted((p["name"], p["project_id"] or "") for p in visible) == [
        ("local", PROJECT), ("shared", ""), ("shared", PROJECT)]
    with pytest.raises(ConflictError):
        _preset(db, [], name="shared")
    with pytest.raises(NotFoundError):
        _preset(db, [], project_id="no-such-project")


def test_only_the_latest_ten_preset_versions_are_retained(db) -> None:
    saved = _preset(db, [])
    for budget in range(2, 14):
        saved = presets.update_preset(db, saved["id"], {"token_budget": budget})
    versions = [p["version"] for p in presets.version_history(db, saved["id"])]
    assert versions == list(range(13, 3, -1))


@pytest.fixture
def api(db, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "skills_dir", str(tmp_path))
    db.execute(delete(User))
    db.commit()
    accounts.create_user(db, email="skills-admin@example.com", password="correct-horse-battery", role="admin")
    client = TestClient(app)
    reply = client.post("/api/auth/login", json={"email": "skills-admin@example.com",
                                                 "password": "correct-horse-battery"})
    return client, {"Authorization": "Bearer " + reply.json()["access_token"]}, tmp_path


def test_skill_and_preset_routes_end_to_end(api) -> None:
    client, headers, root = api
    _write(root, "route-skill")
    reply = client.post("/api/skills/import", json={"directory": "route-skill", "in_house": True}, headers=headers)
    assert reply.status_code == 201 and reply.json()["created"] is True
    skill_id = reply.json()["skill"]["id"]
    assert client.put(f"/api/skills/{skill_id}/enabled", json={"enabled": True}, headers=headers).json()["enabled"]
    assert client.get("/api/skills", headers=headers).json()[0]["description"].startswith("Does a thing")
    assert len(client.get(f"/api/skills/{skill_id}/versions", headers=headers).json()) == 1
    body = {"name": "dev", "role_id": "developer", "model_route": {"model": "m"}, "token_budget": 100,
            "skill_ids": [skill_id], "project_id": PROJECT}
    created = client.post("/api/presets", json=body, headers=headers)
    assert created.status_code == 201
    updated = client.put(f"/api/presets/{created.json()['id']}", json={"token_budget": 200}, headers=headers)
    assert updated.json()["version"] == 2
    listed = client.get(f"/api/presets?project_id={PROJECT}", headers=headers).json()
    assert [p["version"] for p in listed] == [2]


def test_import_route_reports_failing_field_and_blocks_path_escape(api) -> None:
    client, headers, root = api
    bad = root / "Bad-Name"
    bad.mkdir()
    (bad / "SKILL.md").write_text("---\nname: Bad-Name\ndescription: d\n---\n", encoding="utf-8")
    reply = client.post("/api/skills/import", json={"directory": "Bad-Name"}, headers=headers)
    assert reply.status_code == 422 and reply.json()["error"]["field"] == "name"
    escape = client.post("/api/skills/import", json={"directory": ".."}, headers=headers)
    assert escape.status_code == 422
    disabled = client.post("/api/presets", json={
        "name": "p", "role_id": "r", "model_route": {"m": "x"}, "token_budget": 5, "skill_ids": ["skl_none"]},
        headers=headers)
    assert disabled.status_code == 404
