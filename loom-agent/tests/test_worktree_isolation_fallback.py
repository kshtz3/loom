"""Worktree isolation fallback when .git points to an unmounted external gitdir."""
from pathlib import Path

from prompting.actions import Action
from prompting.system import build_system_prompt
from tools.gitops import has_local_git_repo, run_git_action
from tools.permissions import Permissions
from tools.runner import ToolRunner
from tools.workspace import Workspace


def _isolated_worktree(tmp_path: Path, gitdir_target: str = "/workspaces/demo/repo/.git/worktrees/t1") -> Path:
    root = tmp_path / "isolated_work"
    root.mkdir()
    (root / ".git").write_text(f"gitdir: {gitdir_target}\n", encoding="utf-8")
    (root / "README.md").write_text("hello\n", encoding="utf-8")
    (root / "src").mkdir()
    (root / "src" / "app.py").write_text("print('ok')\n", encoding="utf-8")
    return root


def test_has_local_git_repo_directory_and_missing(tmp_path):
    with_dir = tmp_path / "with_dir"
    (with_dir / ".git").mkdir(parents=True)
    assert has_local_git_repo(Workspace(with_dir)) is True

    missing = tmp_path / "missing"
    missing.mkdir()
    assert has_local_git_repo(Workspace(missing)) is False


def test_has_local_git_repo_gitdir_file_targets(tmp_path):
    real_gitdir = tmp_path / "real_gitdir"
    real_gitdir.mkdir()

    rel_work = tmp_path / "rel_work"
    rel_work.mkdir()
    (rel_work / ".git").write_text("gitdir: ../real_gitdir\n", encoding="utf-8")
    assert has_local_git_repo(Workspace(rel_work)) is True

    isolated = _isolated_worktree(tmp_path, str(tmp_path / "does_not_exist" / "worktrees" / "t1"))
    assert has_local_git_repo(Workspace(isolated)) is False

    empty_gitdir = tmp_path / "empty_gitdir"
    empty_gitdir.mkdir()
    (empty_gitdir / ".git").write_text("gitdir:   \n", encoding="utf-8")
    assert has_local_git_repo(Workspace(empty_gitdir)) is False


def test_run_git_action_external_store_message(tmp_path, make_settings, monkeypatch):
    isolated = _isolated_worktree(tmp_path)
    settings = make_settings(LOOM_WORKDIR=str(isolated))
    workspace = Workspace(isolated)
    permissions = Permissions(["git", "file_read", "file_list", "file_write", "shell"])

    def fail_if_called(*_args, **_kwargs):
        raise AssertionError("run_git should not be invoked for external gitdir")

    monkeypatch.setattr("tools.gitops.run_git", fail_if_called)
    ok, msg = run_git_action(["status", "--short"], settings, workspace, permissions, lambda: False)
    assert ok is False
    assert "managed externally by loom-api" in msg
    assert "file_list, file_read, file_write, and shell" in msg
    assert str(workspace.root) in msg


def test_snapshot_falls_back_to_file_listing_and_caps_at_50(tmp_path, make_settings):
    isolated = _isolated_worktree(tmp_path)
    for index in range(60):
        (isolated / f"item_{index:02d}.txt").write_text("x", encoding="utf-8")

    runner = ToolRunner(make_settings(LOOM_WORKDIR=str(isolated)), Permissions(["file_read", "git"]), lambda: False)
    snap = runner.snapshot()
    assert snap["git_available"] == "false"
    listed = snap["files"].splitlines()
    assert len(listed) == 50
    assert ".git" not in listed
    assert all(not entry.startswith(".git/") for entry in listed)
    assert "README.md" in listed

    obs = runner.execute(Action("git", {"args": ["status"]}))
    assert obs.ok is False
    assert "managed externally by loom-api" in obs.text


def test_snapshot_preserves_git_output_when_repo_is_local(make_settings, workdir):
    (workdir / "extra.txt").write_text("extra", encoding="utf-8")
    runner = ToolRunner(make_settings(), Permissions(["git"]), lambda: False)
    snap = runner.snapshot()
    assert "status" in snap and "diff_stat" in snap
    assert "extra.txt" in snap["status"]


def test_system_prompt_mentions_external_git_guidance():
    prompt = build_system_prompt("/work", ["git", "file_list", "file_read", "file_write", "shell"])
    assert "externally managed" in prompt
    assert "file_list, file_read, file_write, and shell" in prompt
    assert "no working tools" in build_system_prompt("/work", [])
