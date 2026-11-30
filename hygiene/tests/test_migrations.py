"""Tests for the model/migration diff check and the create_all ban."""
from __future__ import annotations

from pathlib import Path

import pytest

from hygiene import check_migrations
from hygiene.common import load_limits

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def loom_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOOM_DATABASE_URL", "sqlite+pysqlite:///./hygiene-check.db")
    monkeypatch.setenv("LOOM_API_TOKEN", "hygiene-operator-token-0001")
    monkeypatch.setenv("LOOM_RUNNER_TOKEN", "hygiene-runner-token-0001")


def test_create_all_is_reported(tmp_path: Path) -> None:
    limits = load_limits()
    service = tmp_path / "loom-api" / "src"
    service.mkdir(parents=True)
    (service / "boot.py").write_text("Base.metadata.create_all(engine)\n", encoding="utf-8")
    (service / "ok.py").write_text("# create_all( is banned\n", encoding="utf-8")
    findings = check_migrations._create_all_findings(tmp_path, limits, limits["migrations"])
    assert [(f.path, f.line) for f in findings] == [("loom-api/src/boot.py", 1)]


def test_repository_models_match_migration_head(loom_env: None) -> None:
    assert check_migrations.check(REPO_ROOT, load_limits()) == []


def test_unmigrated_model_is_reported(loom_env: None) -> None:
    import sqlalchemy as sa
    from hygiene.target_loader import load_target

    limits = load_limits()
    cfg = limits["migrations"]
    base = load_target(REPO_ROOT, cfg["base_target"], cfg["source_dirs"])
    drift = sa.Table("zz_drift", base.metadata, sa.Column("id", sa.Integer, primary_key=True))
    try:
        findings = check_migrations.check(REPO_ROOT, limits)
    finally:
        base.metadata.remove(drift)
    assert any("zz_drift" in f.message for f in findings)
