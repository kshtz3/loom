"""Unit tests for the loom-ci bootstrap helpers with a fake Sonar API (Requirement 52.6)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "verification"))
from sonar_bootstrap import CI_LOGIN, bootstrap_ci_user, upsert_env_value  # noqa: E402
from sonar_scan import ensure_project  # noqa: E402


class FakeApi:
    """Records calls and answers the few reads the bootstrap makes."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    def call(self, path: str, params: dict | None = None, post: bool = False) -> dict:
        self.calls.append((path, params or {}))
        if path == "api/user_tokens/generate":
            return {"token": "squ_fake_token_value"}
        return {}


def test_upsert_replaces_only_the_named_key(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("A=1\nLOOM_SONAR_TOKEN=old\nB=2\n", encoding="utf-8")
    upsert_env_value(env, "LOOM_SONAR_TOKEN", "new")
    assert env.read_text(encoding="utf-8") == "A=1\nLOOM_SONAR_TOKEN=new\nB=2\n"


def test_upsert_appends_when_missing(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("A=1", encoding="utf-8")
    upsert_env_value(env, "LOOM_SONAR_TOKEN", "new")
    assert env.read_text(encoding="utf-8") == "A=1\nLOOM_SONAR_TOKEN=new\n"


def test_bootstrap_grants_only_minimal_permissions(tmp_path: Path) -> None:
    api = FakeApi()
    env = tmp_path / ".env"
    bootstrap_ci_user(api, ["loom-api"], env)
    granted = {(p["permission"], p.get("projectKey")) for path, p in api.calls if path == "api/permissions/add_user"}
    assert granted == {("gateadmin", None), ("scan", None), ("provisioning", None), ("user", "loom-api"),
                       ("codeviewer", "loom-api"), ("scan", "loom-api")}
    assert [p["permission"] for path, p in api.calls if path == "api/permissions/remove_user"] == ["admin"]
    assert all(p["login"] == CI_LOGIN for path, p in api.calls if path == "api/permissions/add_user")
    assert "LOOM_SONAR_TOKEN=squ_fake_token_value" in env.read_text(encoding="utf-8")

class RaisingApi:
    def __init__(self, message: str) -> None:
        self.message = message

    def call(self, path: str, params: dict | None = None, post: bool = False) -> dict:
        raise RuntimeError(self.message)


def test_ensure_project_treats_already_exists_as_success() -> None:
    ensure_project(RaisingApi('Sonar API api/projects/create returned 400: similar key already exists'), "loom-api")


def test_ensure_project_propagates_other_errors() -> None:
    import pytest
    with pytest.raises(RuntimeError):
        ensure_project(RaisingApi("Sonar API api/projects/create returned 403: Insufficient privileges"), "loom-api")
