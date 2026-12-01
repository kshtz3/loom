"""Security tests for CaMeL QuarantinedExplorerGuard and Gatehouse response screening."""
from __future__ import annotations

import base64
from pathlib import Path

import pytest

from component_paths import use

use("loom-agent", "loom-gateway", "loom-common")

from config import Settings  # noqa: E402
from gatehouse.screening import SecretEchoDetected, screen_response_body
from loom_common.redaction import MASK
from prompting.actions import Action
from tools.permissions import PermissionDenied, Permissions
from tools.quarantine import (
    READ_ONLY_TOOLS,
    UNTRUSTED_REPO_PROVENANCE,
    QuarantinedExplorerGuard,
)
from tools.runner import ToolRunner


def _make_settings(workdir: Path) -> Settings:
    return Settings(
        session_token="fake-session-token-for-test",
        mcp_url="http://localhost:8001/mcp",
        gateway_url="http://localhost:8002",
        workdir=str(workdir),
        allowed_tools=("file_read", "file_list", "file_write", "shell", "git"),
        model_role="quarantined_explorer",
        max_steps=5,
        command_timeout=5.0,
        output_limit=4096,
        request_timeout=5.0,
        git_author_name="Test Agent",
        git_author_email="test@example.com",
        home=str(workdir),
        child_path="/usr/bin:/bin",
        quarantined_explorer=True,
    )


def test_quarantined_guard_restricts_permissions_to_read_only() -> None:
    guard = QuarantinedExplorerGuard()
    perms = Permissions(["file_read", "file_list", "file_write", "shell(pytest)", "git(status)"])
    restricted = guard.restrict_permissions(perms)
    assert set(restricted.tool_names) == set(READ_ONLY_TOOLS)
    restricted.check("file_read")
    restricted.check("file_list")
    for blocked in ("file_write", "shell", "git"):
        with pytest.raises(PermissionDenied):
            restricted.check(blocked)


@pytest.mark.parametrize(
    "action",
    [
        Action("file_write", {"path": "x.txt", "content": "nope"}),
        Action("shell", {"command": "echo hi"}),
        Action("git", {"args": ["status"]}),
    ],
)
def test_quarantined_guard_blocks_write_exec_git_actions(action: Action) -> None:
    guard = QuarantinedExplorerGuard()
    with pytest.raises(PermissionDenied):
        guard.check_action(action)


def test_quarantined_guard_allows_read_actions_and_runner_enforces(tmp_path: Path) -> None:
    sample = tmp_path / "readme.txt"
    sample.write_text("hello repo", encoding="utf-8")
    guard = QuarantinedExplorerGuard()
    perms = guard.restrict_permissions(
        Permissions(["file_read", "file_list", "file_write", "shell", "git"])
    )
    runner = ToolRunner(_make_settings(tmp_path), perms, lambda: False, guard=guard)

    read_obs = runner.execute(Action("file_read", {"path": "readme.txt"}))
    assert read_obs.ok is True
    assert "hello repo" in read_obs.text

    list_obs = runner.execute(Action("file_list", {"path": "."}))
    assert list_obs.ok is True
    assert "readme.txt" in list_obs.text

    for blocked in (
        Action("file_write", {"path": "out.txt", "content": "bad"}),
        Action("shell", {"command": "ls"}),
        Action("git", {"args": ["diff"]}),
    ):
        obs = runner.execute(blocked)
        assert obs.ok is False
        assert obs.text.startswith("denied:")


def test_quarantined_guard_tags_observations_with_untrusted_provenance() -> None:
    guard = QuarantinedExplorerGuard()
    msg = guard.wrap_output("file_read:readme.txt", "untrusted repository content")
    assert msg["role"] == "user"
    assert f'provenance="{UNTRUSTED_REPO_PROVENANCE}"' in msg["content"]
    assert 'source="file_read:readme.txt"' in msg["content"]
    assert "untrusted repository content" in msg["content"]


@pytest.mark.parametrize(
    "fake_key",
    [
        "sk-fake00000000000000000000",
        "sk-ant-fake00000000000000000",
        "sk-or-fake000000000000000000",
        "nvapi-fake000000000000000000",
        "AIzaFake000000000000000000000",
    ],
)
def test_gatehouse_screens_plaintext_and_base64_provider_keys(fake_key: str) -> None:
    b64_key = base64.b64encode(fake_key.encode("utf-8")).decode("ascii")
    b64_unpadded = b64_key.rstrip("=")

    plain_res = screen_response_body(f"leaked: {fake_key}", secrets=(fake_key,), mode="mask")
    assert plain_res.detected is True
    assert fake_key not in plain_res.text
    assert MASK in plain_res.text

    b64_res = screen_response_body(f"encoded: {b64_key}", mode="mask")
    assert b64_res.detected is True
    assert b64_key not in b64_res.text
    assert MASK in b64_res.text

    unpadded_res = screen_response_body(f"unpadded: {b64_unpadded}", secrets=(fake_key,), mode="mask")
    assert unpadded_res.detected is True
    assert b64_unpadded not in unpadded_res.text
    assert MASK in unpadded_res.text

    with pytest.raises(SecretEchoDetected):
        screen_response_body(f"leaked: {fake_key}", secrets=(fake_key,), mode="block")

    with pytest.raises(SecretEchoDetected):
        screen_response_body(f"encoded: {b64_key}", mode="block")


def test_gatehouse_allows_clean_response_body() -> None:
    clean = "All unit tests passed with zero warnings."
    masked = screen_response_body(clean, secrets=("fake-secret-value-1234",), mode="mask")
    assert masked.detected is False
    assert masked.text == clean
    blocked = screen_response_body(clean, secrets=("fake-secret-value-1234",), mode="block")
    assert blocked.detected is False
    assert blocked.text == clean
