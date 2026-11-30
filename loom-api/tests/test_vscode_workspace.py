"""Tests for VS Code / Antigravity .code-workspace parsing and Docker mount generation."""
from pathlib import Path

import pytest
from sqlalchemy import text

from lib.db import SessionLocal
from models.project import Project
from workspace.vscode_workspace import (
    import_workspace_folders,
    render_compose_override,
    resolve_workspace_folders,
)

TABLES = "projects"


@pytest.fixture
def db():
    s = SessionLocal()
    s.execute(text(f"TRUNCATE {TABLES} CASCADE"))
    s.commit()
    yield s
    s.execute(text(f"TRUNCATE {TABLES} CASCADE"))
    s.commit()
    s.close()


def test_resolve_and_import_workspace_file_and_docker_mounts(db, tmp_path: Path) -> None:
    repo_a = tmp_path / "AlphaApp"
    repo_b = tmp_path / "BetaSvc"
    repo_a.mkdir()
    repo_b.mkdir()
    ws_file = tmp_path / "dev.code-workspace"
    ws_file.write_text(
        """{
            // Solo-dev multi-repo workspace
            "folders": [
                {"path": "./AlphaApp", "name": "Alpha App"},
                {"path": "./BetaSvc"},
            ]
        }""",
        encoding="utf-8",
    )

    folders = resolve_workspace_folders(ws_file)
    assert len(folders) == 2
    assert folders[0]["id"] == "alpha-app"
    assert folders[0]["container_path"] == "/projects/alpha-app"
    assert folders[1]["id"] == "betasvc"

    override = render_compose_override(folders)
    assert ":/projects/alpha-app:ro" in override
    assert ":/projects/betasvc:ro" in override

    res = import_workspace_folders(db, folders)
    assert res["total"] == 2
    assert len(res["created"]) == 2
    assert db.get(Project, "alpha-app") is not None
    assert db.get(Project, "betasvc") is not None
