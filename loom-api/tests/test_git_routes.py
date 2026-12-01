"""Git workbench routes added for the console: unstage and the worktree switcher."""
import subprocess
from pathlib import Path

from lib.db import SessionLocal
from models.work import Task
from models.worktree import Worktree
from tests.m8_support import PROJECT_A, PROJECT_B, make_bed

IDENTITY = ["-c", "user.name=Test", "-c", "user.email=test@example.com"]


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", *IDENTITY, *args], cwd=root, check=True, capture_output=True)


def _url(project_id: str, suffix: str) -> str:
    return f"/api/projects/{project_id}/git/{suffix}"


def test_unstage_keeps_the_working_tree_change(tmp_path) -> None:
    with make_bed(tmp_path) as bed:
        root = bed.roots[PROJECT_A]
        _git(root, "init", "-q")
        (root / "a.txt").write_text("one\n")
        _git(root, "add", "a.txt")
        _git(root, "commit", "-q", "-m", "first")
        (root / "a.txt").write_text("two\n")
        staged = bed.client.post(_url(PROJECT_A, "stage"), headers=bed.member, json={"paths": ["a.txt"]})
        assert staged.status_code == 200
        assert bed.client.get(_url(PROJECT_A, "status"), headers=bed.member).json()["staged"] == ["a.txt"]
        reply = bed.client.post(_url(PROJECT_A, "unstage"), headers=bed.member, json={"paths": ["a.txt"]})
        assert reply.status_code == 200 and reply.json()["unstaged"] == ["a.txt"]
        status = bed.client.get(_url(PROJECT_A, "status"), headers=bed.member).json()
        assert status["staged"] == [] and status["unstaged"] == ["a.txt"]
        assert (root / "a.txt").read_text() == "two\n"


def test_unstage_rejects_empty_paths_traversal_and_other_projects(tmp_path) -> None:
    with make_bed(tmp_path) as bed:
        _git(bed.roots[PROJECT_A], "init", "-q")
        url = _url(PROJECT_A, "unstage")
        assert bed.client.post(url, headers=bed.member, json={"paths": []}).status_code == 422
        assert bed.client.post(url, headers=bed.member, json={"paths": ["../x"]}).status_code in (400, 422)
        assert bed.client.post(url, json={"paths": ["a"]}).status_code == 401
        assert bed.client.post(_url(PROJECT_B, "unstage"), headers=bed.member, json={"paths": ["a"]}).status_code == 403


def test_worktree_switcher_lists_live_worktrees_of_the_project_only(tmp_path) -> None:
    with make_bed(tmp_path) as bed:
        with SessionLocal() as db:
            for project_id, status in ((PROJECT_A, "active"), (PROJECT_A, "removed"), (PROJECT_B, "active")):
                task_id = f"m8t-{project_id}-{status}"
                db.add(Task(id=task_id, project_id=project_id, title=f"T {status}", status="running"))
                db.flush()
                db.add(Worktree(id=f"m8w-{task_id}"[:32], project_id=project_id, task_id=task_id,
                                branch=f"task/{task_id}", path="/w", base_commit="abc", status=status))
            db.commit()
        rows = bed.client.get(_url(PROJECT_A, "worktrees"), headers=bed.member).json()
        assert [r["task_id"] for r in rows] == [f"m8t-{PROJECT_A}-active"]
        assert rows[0]["task_title"] == "T active" and rows[0]["task_status"] == "running"
        assert bed.client.get(_url(PROJECT_A, "worktrees")).status_code == 401
        assert bed.client.get(_url(PROJECT_B, "worktrees"), headers=bed.member).status_code == 403
