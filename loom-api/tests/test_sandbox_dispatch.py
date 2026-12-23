"""Dispatcher wiring to the sandbox path (task 7.8): worktree, container, Attempt, Claim, settle and teardown.

The Docker engine is replaced by a small recording manager. Worktrees are real git worktrees, and the
database, the leases and the kill switch state are the real Postgres and Valkey.

**Validates: Requirements 7.1, 7.6, 13.3, 13.4, 11.6**
"""
import subprocess
import uuid
from datetime import timedelta
from pathlib import Path

import pytest
from hypothesis import given, strategies as st
from sqlalchemy import delete, select

from config import settings
from containers import ledger as marks
from containers import service as container_service
from containers import session_token
from containers.engine import EngineUnavailable
from containers.spec import CreateRequest, clean_env, create_kwargs
from lib.db import session_scope
from lib.exceptions import ValidationFailed
from lib.schemas import RunnerClaim
from lib.timeutil import utcnow
from models.agent import Agent
from models.comms import Event
from models.coordination import Attempt, Claim
from models.project import Project, ProjectAgent
from models.run import Run
from models.work import Task
from orchestrator import capacity, dispatcher, lifecycle, sandbox_dispatch, sandbox_runs
from models.system import Setting
from services import claims, runs, settings_store

PROJECT = "sbx-disp"
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@example.com", "PATH": "/usr/local/bin:/usr/bin:/bin"}


class FakeManager:
    """Stands in for the Docker engine: records what the dispatcher asks for."""

    def __init__(self, fail: bool = False) -> None:
        self.fail, self.created, self.views, self.destroyed, self.stopped = fail, [], {}, [], []
        self.ledger = marks.MemoryLedger()

    def create(self, project_id, profile, request: CreateRequest, pooled=False) -> dict:
        if self.fail:
            raise EngineUnavailable("engine is down")
        cid = uuid.uuid4().hex + uuid.uuid4().hex
        view = {"id": cid, "name": f"loom-sbx-{request.task_id}", "image": profile["image"], "status": "created",
                "project_id": project_id, "task_id": request.task_id, "exit_code": 0, "oom_killed": False,
                "finished_at": "0001-01-01T00:00:00Z", "pooled": False}
        self.created.append((project_id, profile, request))
        self.views[cid] = view
        return dict(view)

    def start(self, project_id, container_id) -> dict:
        self.views[container_id]["status"] = "running"
        return dict(self.views[container_id])

    def end(self, container_id, exit_code: int, oom: bool = False) -> None:
        self.views[container_id].update(status="exited", exit_code=exit_code, oom_killed=oom,
                                        finished_at=utcnow().isoformat())

    def list_all(self) -> list[dict]:
        return [dict(v) for v in self.views.values()]

    def logs(self, project_id, container_id, tail=200) -> str:
        return "agent log line"

    def stop(self, project_id, container_id, timeout=10) -> dict:
        self.stopped.append(container_id)
        self.ledger.set(marks.intent_key(container_id), marks.INTENT_TTL)
        self.views[container_id].update(status="exited", exit_code=137)
        return dict(self.views[container_id])

    def destroy(self, project_id, container_id) -> None:
        self.destroyed.append(container_id)
        self.views.pop(container_id, None)


def _git(cwd: Path, *args: str) -> str:
    done = subprocess.run([settings.git_binary, *args], cwd=cwd, env=GIT_ENV, check=True,
                          capture_output=True, text=True)
    return done.stdout.strip()


@pytest.fixture
def world(tmp_path, monkeypatch):
    try:
        subprocess.run([settings.git_binary, "--version"], check=True, capture_output=True)
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("git not installed")
    root = tmp_path / "workspaces"
    repo = root / PROJECT / "repo"
    repo.mkdir(parents=True)
    _git(repo, "init", "-q", "-b", "main")
    (repo / "a.txt").write_text("one\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "init")
    monkeypatch.setattr(settings, "workspaces_root", str(root))
    manager = FakeManager()
    monkeypatch.setattr(container_service, "manager_factory", lambda host=None: manager)
    agent_id = "sbx-" + uuid.uuid4().hex[:6]
    with session_scope() as db:
        db.execute(delete(Project).where(Project.id == PROJECT))
        db.add(Project(id=PROJECT, name="Sandbox dispatch", root_path="/projects/sbx", status="active",
                       autonomous=True, worktree_root=str(root / PROJECT), clone_status="cloned"))
        db.add(Agent(id=agent_id, display_name="Sandbox agent", runtime="loom_agent", max_concurrency=2))
        db.flush()
        db.add(ProjectAgent(project_id=PROJECT, agent_id=agent_id))
    yield {"root": root, "manager": manager, "agent": agent_id}
    with session_scope() as db:
        for task_id in list(db.scalars(select(Task.id).where(Task.project_id == PROJECT))):
            claims.release(db, task_id)
    with session_scope() as db:
        db.execute(delete(Event).where(Event.project_id == PROJECT))
        db.execute(delete(Project).where(Project.id == PROJECT))
        db.execute(delete(Agent).where(Agent.id == agent_id))


def _task(**fields) -> str:
    task_id = "t-" + uuid.uuid4().hex[:10]
    fields.setdefault("touches", [f"src/{task_id}"])
    with session_scope() as db:
        db.add(Task(id=task_id, project_id=PROJECT, title="Work item", status="ready", **fields))
    return task_id


def _dispatch(free: int = 2) -> tuple[int, int, int]:
    with session_scope() as db:
        return dispatcher.dispatch_project(db, db.get(Project, PROJECT), 0, None, sandbox_free=free)


def _task_row(task_id: str) -> Task:
    with session_scope() as db:
        row = db.get(Task, task_id)
        db.expunge(row)
        return row


def _live_claims(task_id: str) -> int:
    with session_scope() as db:
        return len(list(db.scalars(select(Claim).where(Claim.task_id == task_id, Claim.expires_at > utcnow()))))


def test_ready_task_gets_worktree_container_attempt_and_claim(world) -> None:
    task_id = _task()
    assert _dispatch() == (0, 0, 1)
    (project_id, profile, request), = world["manager"].created
    assert project_id == PROJECT and profile["image"] == settings.agent_image
    assert request.worktree == f"worktrees/{task_id}" and request.task_id == task_id
    assert (world["root"] / PROJECT / "worktrees" / task_id / "a.txt").is_file()
    assert {"LOOM_MCP_URL", "LOOM_GATEWAY_URL", "LOOM_ALLOWED_TOOLS", "LOOM_SESSION_TOKEN"} <= set(request.env)
    assert request.env["LOOM_GATEWAY_URL"] == settings.gateway_url and request.env["LOOM_MCP_URL"] == settings.mcp_url
    row = _task_row(task_id)
    assert row.status == "running" and row.attempts == 1 and row.assigned_agent_id == world["agent"]
    assert _live_claims(task_id) == 1
    with session_scope() as db:
        run = db.scalar(select(Run).where(Run.task_id == task_id))
        attempt = db.scalar(select(Attempt).where(Attempt.task_id == task_id))
        assert run.status == "running" and run.runner_id.startswith("sandbox:") and attempt.ended_at is None
        claims_view = session_token.verify(request.env["LOOM_SESSION_TOKEN"])
        assert claims_view["sub"] == attempt.id and claims_view["tid"] == task_id and claims_view["pid"] == PROJECT


def test_capacity_keeps_extra_tasks_queued(world) -> None:
    first, second = _task(), _task()
    assert _dispatch(free=1) == (0, 0, 1)
    assert sorted(_task_row(t).status for t in (first, second)) == ["ready", "running"]
    with session_scope() as db:
        assert capacity.sandbox_in_use(db, PROJECT) == 1


def test_project_quota_limits_concurrent_sandboxes(world) -> None:
    tasks = [_task() for _ in range(3)]
    with session_scope() as db:
        settings_store.update(db, {"max_agents_per_project": 1})
        db.commit()
    try:
        assert _dispatch(free=5) == (0, 0, 1)
        assert [_task_row(t).status for t in tasks].count("running") == 1
    finally:
        with session_scope() as db:
            db.execute(delete(Setting).where(Setting.key == "max_agents_per_project"))


def test_engine_failure_leaves_the_task_ready_with_no_claim_and_a_delay(world) -> None:
    world["manager"].fail = True
    task_id = _task()
    assert _dispatch() == (0, 0, 0)
    row = _task_row(task_id)
    assert row.status == "ready" and row.attempts == 0 and row.not_before is not None
    assert _live_claims(task_id) == 0
    with session_scope() as db:
        run = db.scalar(select(Run).where(Run.task_id == task_id))
        assert run.status == "failed" and run.finish_reason == "spawn_failed"
        assert db.scalar(select(Event.id).where(Event.project_id == PROJECT, Event.kind == "sandbox.start_failed"))


def test_clean_exit_commits_work_releases_claim_and_closes_the_task(world) -> None:
    task_id = _task()
    _dispatch()
    manager: FakeManager = world["manager"]
    (container_id,) = manager.views
    (world["root"] / PROJECT / "worktrees" / task_id / "new.txt").write_text("done\n")
    manager.end(container_id, 0)
    with session_scope() as db:
        assert "finished=1" in sandbox_runs.settle(db, manager)
    row = _task_row(task_id)
    assert row.status == "done" and "commit " in row.result and "commit none" not in row.result
    assert _live_claims(task_id) == 0
    with session_scope() as db:
        run = db.scalar(select(Run).where(Run.task_id == task_id))
        attempt = db.scalar(select(Attempt).where(Attempt.task_id == task_id))
        assert run.status == "succeeded" and attempt.ended_at is not None and attempt.outcome == "succeeded"


def _report_failure(task_id: str) -> None:
    with session_scope() as db:
        db.add(Event(kind=sandbox_runs.FAILURE_REPORTED, summary="agent reported a failure", project_id=PROJECT,
                     data={"task_id": task_id}))


def _end_and_settle(manager: FakeManager, task_id: str, code: int, reported: bool) -> Task:
    _dispatch()
    container_id = next(iter(manager.views))
    if reported:
        _report_failure(task_id)
    manager.end(container_id, code)
    with session_scope() as db:
        sandbox_runs.settle(db, manager)
        db.get(Task, task_id).not_before = None
    manager.views.clear()
    return _task_row(task_id)


@pytest.mark.parametrize("code,reported,counts", [
    (1, True, True),
    (1, False, False),
    (3, True, False),
    (75, False, False),
    (77, False, False),
    (78, False, False),
    (2, True, False),
    (125, False, False),
    (139, False, False),
    (255, True, False),
])
def test_only_exit_one_with_a_failure_report_counts_an_attempt(world, code, reported, counts) -> None:
    task_id = _task()
    row = _end_and_settle(world["manager"], task_id, code, reported)
    assert row.attempts == (1 if counts else 0) and row.status == "ready"
    with session_scope() as db:
        attempt = db.scalar(select(Attempt).where(Attempt.task_id == task_id))
        assert attempt.retry_counted is counts


def test_oom_is_recorded_as_an_attempt_failure(world) -> None:
    task_id = _task()
    _dispatch()
    manager: FakeManager = world["manager"]
    (container_id,) = manager.views
    manager.views[container_id]["limits"] = {"memory_mb": 64}
    manager.end(container_id, 137, oom=True)
    with session_scope() as db:
        sandbox_runs.settle(db, manager)
    assert _task_row(task_id).status == "ready"
    with session_scope() as db:
        assert db.scalar(select(Run.finish_reason).where(Run.task_id == task_id)) == "oom"
        assert db.scalar(select(Event.id).where(Event.project_id == PROJECT, Event.kind == "container.oom"))


def test_running_container_renews_its_lease_and_overdue_runs_are_stopped(world) -> None:
    task_id = _task()
    _dispatch()
    manager: FakeManager = world["manager"]
    with session_scope() as db:
        assert sandbox_runs.settle(db, manager).endswith("renewed=1")
        run = db.scalar(select(Run).where(Run.task_id == task_id))
        run.started_at = utcnow() - timedelta(hours=9)
    with session_scope() as db:
        assert sandbox_runs.settle(db, manager).endswith("timeout=1")
    assert manager.stopped and _task_row(task_id).attempts == 1


def test_vanished_container_is_a_platform_fault(world) -> None:
    task_id = _task()
    _dispatch()
    manager: FakeManager = world["manager"]
    manager.views.clear()
    with session_scope() as db:
        assert sandbox_runs.settle(db, manager).endswith("lost=1")
    row = _task_row(task_id)
    assert row.status == "ready" and row.attempts == 0


def test_legacy_host_runner_is_off_by_default_and_needs_an_explicit_opt_in(world, monkeypatch) -> None:
    assert settings.legacy_host_runner_enabled is False
    with session_scope() as db:
        run_agent = Agent(id="cli-" + uuid.uuid4().hex[:6], display_name="Cline", runtime="cline_cli")
        db.add(run_agent)
        db.flush()
        db.add(ProjectAgent(project_id=PROJECT, agent_id=run_agent.id))
        task = Task(id="t-" + uuid.uuid4().hex[:10], project_id=PROJECT, title="Legacy", status="ready")
        db.add(task)
        db.flush()
        run = runs.create(db, task, "implement", run_agent, "prompt")
        db.commit()
        assert runs.claim(db, RunnerClaim(runner_id="runner-x")) == []
        # With legacy runner disabled, only independent loom_agent reviewers are eligible.
        assert lifecycle._reviewer(db, task).id == world["agent"]
        task.assigned_agent_id = world["agent"]
        assert lifecycle._reviewer(db, task) is None
        monkeypatch.setattr(settings, "legacy_host_runner_enabled", True)
        assert lifecycle._reviewer(db, task).id == run_agent.id
        assert [r["id"] for r in runs.claim(db, RunnerClaim(runner_id="runner-x")) if r["id"] == run.id] == [run.id]
        db.execute(delete(Run).where(Run.id == run.id))
        db.execute(delete(Agent).where(Agent.id == run_agent.id))
        db.commit()


def test_dispatch_skips_a_project_whose_budget_is_spent(world) -> None:
    _task()
    with session_scope() as db:
        project = db.get(Project, PROJECT)
        project.budget_cents = 0
    assert _dispatch() == (0, 0, 0)
    assert world["manager"].created == []


def test_attempt_token_is_narrow_and_tamper_evident() -> None:
    token = session_token.issue(project_id="p", task_id="t", attempt_id="a1", agent_id="ag", ttl_seconds=600)
    claims_view = session_token.verify(token)
    assert claims_view["scope"] == "attempt:report" and claims_view["sub"] == "a1"
    assert session_token.verify(token[:-2] + ("AA" if token[-2:] != "AA" else "BB")) is None
    assert session_token.verify("") is None and session_token.verify(None) is None
    old = session_token.issue(project_id="p", task_id="t", attempt_id="a1", agent_id="ag", ttl_seconds=60,
                              now=utcnow() - timedelta(hours=1))
    assert session_token.verify(old) is None
    assert token not in (settings.api_token, settings.runner_token, settings.gateway_token)


@given(st.booleans(), st.one_of(st.none(), st.integers(-5, 300)), st.booleans())
def test_only_a_clean_exit_succeeds_and_only_a_reported_exit_one_counts(intentional, code, reported) -> None:
    success, reason = sandbox_runs.outcome_for(code, intentional, reported)
    assert success == (code == 0 and not intentional)
    assert (reason != "platform_error") == (not intentional and (code == 0 or (code == 1 and reported)))


def test_container_env_is_restricted_to_loom_names_and_cannot_widen_egress() -> None:
    assert clean_env({"LOOM_SESSION_TOKEN": "x"}) == {"LOOM_SESSION_TOKEN": "x"}
    for bad in ({"PATH": "x"}, {"LOOM_A": 5}, {"loom_a": "x"}):
        with pytest.raises(ValidationFailed):
            clean_env(bad)
    profile = {"image": "i", "cpu_limit": 1, "memory_limit_mb": 64, "disk_limit_mb": 32, "env": {},
               "egress_policy": {"mirrors": []}}
    kwargs = create_kwargs("n", profile, {}, [], [], ["net"], None, None,
                           {"LOOM_SESSION_TOKEN": "x", "LOOM_EGRESS_MIRRORS": "evil.example"})
    assert kwargs["environment"]["LOOM_SESSION_TOKEN"] == "x" and kwargs["environment"]["LOOM_EGRESS_MIRRORS"] == ""


def test_hand_over_opens_the_worktree_to_the_sandbox_user(tmp_path) -> None:
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "f.txt").write_text("x")
    sandbox_dispatch.hand_over(tmp_path)
    assert (tmp_path / "sub" / "f.txt").stat().st_uid == sandbox_dispatch.SANDBOX_UID or \
        (tmp_path / "sub" / "f.txt").stat().st_mode & 0o666 == 0o666

