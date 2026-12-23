"""Postgres integration tests for M21 wiring: independent loom_agent review, MergeQueue closure, and attempt DB."""
from __future__ import annotations

import subprocess
import tempfile
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, select

from config import settings
from lib.db import session_scope
from models.agent import Agent, AgentRole
from models.comms import Event
from models.coordination import Attempt
from models.project import Project, ProjectAgent
from models.run import Run
from models.work import Task
from models.worktree import Worktree
from orchestrator import dispatcher, lifecycle, sandbox_dispatch, sandbox_runs
from services import claims, settings_store
from workspace import attempt_db, worktrees


def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-c", "user.name=Loom", "-c", "user.email=loom@localhost", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


def _cleanup(db, project_id: str) -> None:
    for model, col in (
        (Worktree, Worktree.project_id),
        (Run, Run.project_id),
        (Event, Event.project_id),
    ):
        db.execute(delete(model).where(col == project_id))
    task_ids = list(db.scalars(select(Task.id).where(Task.project_id == project_id)))
    if task_ids:
        db.execute(delete(Attempt).where(Attempt.task_id.in_(task_ids)))
    db.execute(delete(Task).where(Task.project_id == project_id))
    agent_ids = list(db.scalars(select(ProjectAgent.agent_id).where(ProjectAgent.project_id == project_id)))
    db.execute(delete(ProjectAgent).where(ProjectAgent.project_id == project_id))
    for aid in agent_ids:
        db.execute(delete(Agent).where(Agent.id == aid))
    db.execute(delete(AgentRole).where(AgentRole.project_id == project_id))
    db.execute(delete(Project).where(Project.id == project_id))
    db.commit()


def test_independent_loom_agent_reviewer_and_settlement(monkeypatch: pytest.MonkeyPatch) -> None:
    with session_scope() as db:
        pid = f"p-m21-{uuid.uuid4().hex[:8]}"
        role_rev_id = f"role-rev-{uuid.uuid4().hex[:6]}"
        impl_id = f"ag-impl-{uuid.uuid4().hex[:8]}"
        rev_id = f"ag-rev-{uuid.uuid4().hex[:8]}"
        tid = f"t-m21-{uuid.uuid4().hex[:8]}"
        db.add(Project(id=pid, name=pid, root_path="/tmp/none"))
        db.flush()
        db.add(AgentRole(id=role_rev_id, project_id=pid, scope_key=pid, name="code_reviewer"))
        db.flush()
        db.add(Agent(id=impl_id, display_name="Implementer", runtime="loom_agent", accepting_work=True))
        db.add(Agent(id=rev_id, display_name="Challenger", runtime="loom_agent", role_id=role_rev_id,
                     accepting_work=True))
        db.flush()
        db.add_all([ProjectAgent(project_id=pid, agent_id=impl_id), ProjectAgent(project_id=pid, agent_id=rev_id)])
        task = Task(id=tid, project_id=pid, title="Verify reviewer", status="running", assigned_agent_id=impl_id,
                    attempts=1, max_attempts=3)
        db.add(task)
        db.commit()
        try:
            picked = lifecycle._reviewer(db, task)
            assert picked is not None and picked.id == rev_id

            prev_review = settings_store.get(db, "review_enabled")
            settings_store.update(db, {"review_enabled": True}, actor="test")
            lifecycle.after_implementation(db, task, "Implemented feature", True, actor=impl_id)
            assert task.status == "in_review"
            review_run = db.scalar(select(Run).where(Run.task_id == tid, Run.kind == "review"))
            assert review_run is not None and review_run.agent_id == rev_id

            dispatched: list[str] = []
            monkeypatch.setattr(
                sandbox_dispatch,
                "start_review",
                lambda _db, _p, _t, run_arg, ag_arg: dispatched.append(f"{run_arg.id}:{ag_arg.id}") or True,
            )
            team = dispatcher._team(db, db.get(Project, pid))
            assert dispatcher._dispatch_queued_reviews(db, db.get(Project, pid), team, 1) == 1
            assert dispatched == [f"{review_run.id}:{rev_id}"]

            review_run.status = "running"
            review_run.result_text = "VERDICT: APPROVE"
            fake_mgr = SimpleNamespace(logs=lambda *a, **kw: "reviewer logs\nVERDICT: APPROVE")
            sandbox_runs.finish(db, fake_mgr, review_run,
                                {"id": "cid-rev", "name": "rev-1", "project_id": pid, "exit_code": 0},
                                success=True, reason="completed")
            db.refresh(task)
            assert task.status == "done" and task.review_verdict == "approved"
            settings_store.update(db, {"review_enabled": prev_review}, actor="test")
        finally:
            _cleanup(db, pid)


def test_lifecycle_close_merges_worktree_via_merge_queue(monkeypatch: pytest.MonkeyPatch) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        ws_root = Path(tmp)
        pid = f"pmg-{uuid.uuid4().hex[:6]}"
        tid = f"tmg-{uuid.uuid4().hex[:8]}"
        repo_dir = ws_root / pid / "repo"
        repo_dir.mkdir(parents=True, exist_ok=True)
        _git(repo_dir, "init", "-b", "main")
        (repo_dir / "README.md").write_text("base\n", encoding="utf-8")
        _git(repo_dir, "add", "README.md")
        _git(repo_dir, "commit", "-m", "initial")

        monkeypatch.setattr(settings, "workspaces_root", str(ws_root))
        with session_scope() as db:
            db.add(Project(id=pid, name=pid, root_path=str(repo_dir), worktree_root=str(repo_dir.parent),
                           clone_status="cloned"))
            task = Task(id=tid, project_id=pid, title="Mergeable change", status="running", attempts=1, max_attempts=3)
            db.add(task)
            db.commit()
            try:
                tree = worktrees.create_worktree(db, tid, root=ws_root)
                (Path(tree["path"]) / "feature.txt").write_text("shipped\n", encoding="utf-8")
                committed = worktrees.commit_changes(db, tid, "Add feature", actor="test", root=ws_root)
                assert committed["commit"]

                prev_review = settings_store.get(db, "review_enabled")
                settings_store.update(db, {"review_enabled": False}, actor="test")
                lifecycle.after_implementation(db, task, "Added feature.txt", True, actor="worker")
                db.refresh(task)
                assert task.status == "done"
                assert (repo_dir / "feature.txt").read_text(encoding="utf-8") == "shipped\n"
                wt_row = db.scalar(select(Worktree).where(Worktree.task_id == tid))
                assert wt_row is not None and wt_row.status == "removed"
                settings_store.update(db, {"review_enabled": prev_review}, actor="test")
            finally:
                _cleanup(db, pid)


def test_attempt_db_provision_and_drop_on_end_attempt() -> None:
    if not settings.database_url.startswith("postgresql"):
        pytest.skip("requires PostgreSQL")
    with session_scope() as db:
        pid = f"padb-{uuid.uuid4().hex[:6]}"
        tid = f"tadb-{uuid.uuid4().hex[:6]}"
        db.add(Project(id=pid, name=pid, root_path="/tmp/none"))
        task = Task(id=tid, project_id=pid, title="Ephemeral DB", status="claimed")
        db.add(task)
        db.commit()
        attempt_id = ""
        try:
            att = claims.begin_attempt(db, task, None)
            attempt_id = att.id
            created = attempt_db.provision_for_session(db, attempt_id)
            if not created:
                pytest.skip("PostgreSQL user lacks CREATEDB")
            assert attempt_db.database_name(attempt_id) in attempt_db.list_attempt_databases()
            claims.end_attempt(db, task, "succeeded")
            db.commit()
            assert attempt_db.database_name(attempt_id) not in attempt_db.list_attempt_databases()
        finally:
            if attempt_id:
                attempt_db.drop_attempt_database(attempt_id)
            _cleanup(db, pid)
