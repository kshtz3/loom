"""Unit tests for 5-tier compiled rules, routed skills, and subagent attenuation."""
from pathlib import Path
from types import SimpleNamespace
import uuid

import pytest
from sqlalchemy import delete, select

from config import settings
from containers import service as container_service
from containers.spec import CreateRequest
from lib.db import session_scope
from lib.exceptions import AuthorizationError
from lib.leases import default_store
from lib.timeutil import new_id
from models.agent import Agent, AgentRole
from models.comms import Event
from models.coordination import Attempt
from models.credential import CredentialPool
from models.project import Project, ProjectAgent
from models.run import Run
from models.skill import Skill, SkillActivation, SkillVersion
from models.work import Mission, Task
from orchestrator import compiler, policy, sandbox_dispatch
from orchestrator.compiler import PermissionAttenuationError, PermissionSet
from rbac import session_tokens
from skills import registry as skill_registry
from swarm import spawn_guard
from swarm.spawn_guard import spawn_sub_agent

APPROVED = frozenset({"mit"})


class _RecordingManager:
    """Minimal Docker manager double recording CreateRequest payloads."""

    def __init__(self) -> None:
        self.created: list[tuple[str, dict, CreateRequest]] = []

    def create(self, project_id: str, profile: dict, request: CreateRequest, pooled: bool = False) -> dict:
        self.created.append((project_id, profile, request))
        return {"id": uuid.uuid4().hex, "name": f"loom-sbx-{request.task_id}", "image": profile["image"]}

    def start(self, project_id: str, container_id: str) -> dict:
        return {"id": container_id, "name": f"loom-sbx-{container_id[:6]}", "image": settings.agent_image}

    def destroy(self, project_id: str, container_id: str) -> None:
        return None


def _import_enabled_skill(db, root: Path, *, name: str, description: str, roles: str, body: str) -> tuple[str, str]:
    folder = root / name
    folder.mkdir(parents=True, exist_ok=True)
    lines = [
        "---",
        f"name: {name}",
        f"description: {description}",
        "license: MIT",
        "metadata:",
        f"  roles: {roles}",
        "---",
        body,
    ]
    (folder / "SKILL.md").write_text("\n".join(lines), encoding="utf-8")
    imported = skill_registry.import_skill(db, folder, approved=APPROVED)
    skill_registry.set_enabled(db, imported.skill.id, True, approved=APPROVED)
    return imported.skill.id, imported.version.id


@pytest.fixture
def dispatch_world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    proj_id = f"p-disp-{uuid.uuid4().hex[:6]}"
    agent_id = f"ag-disp-{uuid.uuid4().hex[:6]}"
    worktree_dir = tmp_path / "workspaces" / proj_id / "worktrees"
    worktree_dir.mkdir(parents=True)
    manager = _RecordingManager()
    monkeypatch.setattr(settings, "workspaces_root", str(tmp_path / "workspaces"))
    monkeypatch.setattr(container_service, "manager_factory", lambda host=None: manager)
    monkeypatch.setattr(
        sandbox_dispatch.worktrees,
        "create_worktree",
        lambda db, tid, aid, actor: {"path": str(worktree_dir / tid)},
    )
    monkeypatch.setattr(sandbox_dispatch, "hand_over", lambda p: None)
    monkeypatch.setattr(
        sandbox_dispatch.credential_resolve,
        "ensure_agent_pool_headroom",
        lambda *a, **kw: {"pool_id": None, "credential": None},
    )
    with session_scope() as db:
        db.add(
            Project(
                id=proj_id,
                name="DispatchRulesProj",
                root_path="/projects/disp",
                status="active",
                autonomous=True,
                quality_rules=[
                    "Use parameterized SQL only.",
                    "Amethyst #24103D Golden Ratio Loom Console branding",
                ],
            )
        )
        db.add(Agent(id=agent_id, display_name="SandboxWorker", runtime="loom_agent"))
        db.flush()
        db.add(ProjectAgent(project_id=proj_id, agent_id=agent_id))
    yield {"project_id": proj_id, "agent_id": agent_id, "manager": manager, "tmp_path": tmp_path}
    with session_scope() as db:
        db.execute(delete(SkillActivation))
        db.execute(delete(SkillVersion))
        db.execute(delete(Skill))
        db.execute(delete(Event).where(Event.project_id == proj_id))
        db.execute(delete(Run).where(Run.project_id == proj_id))
        db.execute(delete(Task).where(Task.project_id == proj_id))
        db.execute(delete(Project).where(Project.id == proj_id))
        db.execute(delete(Agent).where(Agent.id == agent_id))


def test_sandbox_dispatch_compiles_5_tiers_filters_branding_and_handles_empty_skills(dispatch_world) -> None:
    proj_id, agent_id = dispatch_world["project_id"], dispatch_world["agent_id"]
    task_id = f"t-{uuid.uuid4().hex[:8]}"
    with session_scope() as db:
        db.execute(delete(SkillActivation))
        db.execute(delete(SkillVersion))
        db.execute(delete(Skill))
        db.add(
            Task(
                id=task_id,
                project_id=proj_id,
                title="Implement FastAPI endpoint",
                component="loom-api",
                touches=["loom-api/src/routers"],
                description="Build endpoint with validation.",
                acceptance=["Unit tests pass"],
                status="ready",
            )
        )
        db.commit()
        project = db.get(Project, proj_id)
        task = db.get(Task, task_id)
        agent = db.get(Agent, agent_id)
        assert sandbox_dispatch.start(db, project, task, agent) is True
        run = db.scalar(select(Run).where(Run.task_id == task_id))
        assert run is not None
        assert policy.POLICY in run.prompt
        assert "[TIER 2: PERMISSIONS]" in run.prompt
        assert "[TIER 3: TASK SPECIFICATION]" in run.prompt
        assert "[TIER 4: VERIFIED SKILLS]" in run.prompt
        assert "[TIER 5: UNTRUSTED CONTEXT]" in run.prompt
        assert "backend_python_fastapi_standards" in run.prompt
        assert "Use parameterized SQL only." in run.prompt
        assert "#24103D" not in run.prompt and "Amethyst" not in run.prompt and "Golden Ratio" not in run.prompt
        assert "- (none activated)" in run.prompt

    (_, _, req), = dispatch_world["manager"].created
    assert len(req.env["LOOM_POLICY_HASH"]) == 64
    assert req.env["LOOM_AGENT_ROLE"] == "backend_engineer"
    assert "tier_1_policy" in req.env["LOOM_COMPILED_TIERS"]
    assert "LOOM_ACTIVATED_SKILLS" not in req.env


def test_sandbox_dispatch_routes_and_records_skills_for_task_role(dispatch_world) -> None:
    proj_id, agent_id = dispatch_world["project_id"], dispatch_world["agent_id"]
    task_id = f"t-{uuid.uuid4().hex[:8]}"
    with session_scope() as db:
        _, ver_id = _import_enabled_skill(
            db,
            dispatch_world["tmp_path"] / "skills",
            name="qa-property-testing",
            description="Write adversarial property tests for QA verification",
            roles="qa_engineer",
            body="Always assert invariants with Hypothesis.",
        )
        db.add(
            Task(
                id=task_id,
                project_id=proj_id,
                title="Write adversarial property tests",
                component="loom-api/tests",
                touches=["loom-api/tests/test_prop.py"],
                description="Cover edge cases.",
                status="ready",
            )
        )
        db.commit()
        project = db.get(Project, proj_id)
        task = db.get(Task, task_id)
        task.role = "qa_engineer"
        agent = db.get(Agent, agent_id)
        assert sandbox_dispatch.start(db, project, task, agent) is True
        run = db.scalar(select(Run).where(Run.task_id == task_id))
        attempt = db.scalar(select(Attempt).where(Attempt.task_id == task_id))
        activation = db.scalar(select(SkillActivation).where(SkillActivation.attempt_id == attempt.id))
        assert run is not None and activation is not None
        assert activation.skill_version_id == ver_id
        assert "qa-property-testing" in run.prompt
        assert "Always assert invariants with Hypothesis." in run.prompt
        assert "anti_mocking_integrity_standards" in run.prompt

    (_, _, req), = dispatch_world["manager"].created
    assert req.env["LOOM_AGENT_ROLE"] == "qa_engineer"
    assert "qa-property-testing" in req.env["LOOM_ACTIVATED_SKILLS"]


def _seed_spawn_world(ids: dict[str, str]) -> None:
    with session_scope() as db:
        db.add(
            Project(
                id=ids["project_id"],
                name="SubagentRulesProj",
                root_path="/tmp/subagent-rules",
                quality_rules=[
                    "Keep functions under 80 lines.",
                    "Loom Console branding #24103D Amethyst",
                ],
            )
        )
        db.flush()
        db.add(CredentialPool(id=ids["pool_id"], project_id=ids["project_id"], name="primary"))
        db.add(Mission(id=ids["mission_id"], project_id=ids["project_id"], goal="Enforce attenuation", budget_limit_usd=4.0))
        db.add_all([
            AgentRole(
                id=ids["be_role_id"], project_id=ids["project_id"], scope_key=ids["project_id"], name="backend_engineer",
                allowed_tool_groups=["files", "editor", "terminal", "tests", "quality", "git", "tasks", "messages", "skills"],
                risk_ceiling="medium",
            ),
            AgentRole(
                id=ids["qa_role_id"], project_id=ids["project_id"], scope_key=ids["project_id"], name="qa_engineer",
                allowed_tool_groups=["files", "tests", "quality", "tasks", "messages", "skills"],
                risk_ceiling="medium",
            ),
            AgentRole(
                id=ids["ro_role_id"], project_id=ids["project_id"], scope_key=ids["project_id"], name="explorer_researcher",
                allowed_tool_groups=["knowledge", "files", "tasks", "messages", "skills"],
                risk_ceiling="low",
            ),
        ])
        db.flush()
        db.add(
            Agent(
                id=ids["parent_id"], display_name="parent-be", runtime="loom_agent", model="gpt-4o",
                project_id=ids["project_id"], home_project_id=ids["project_id"], role_id=ids["be_role_id"],
                credential_pool_id=ids["pool_id"], status="running", state="connected",
            )
        )
        db.flush()
        db.add(Task(id=ids["task_id"], project_id=ids["project_id"], mission_id=ids["mission_id"], title="Verify API and tests"))
        db.flush()
        db.add(Attempt(id=ids["attempt_id"], task_id=ids["task_id"], agent_id=ids["parent_id"]))


def _cleanup_spawn_world(ids: dict[str, str], valkey) -> None:
    with session_scope() as db:
        db.execute(delete(SkillActivation))
        db.execute(delete(SkillVersion))
        db.execute(delete(Skill))
        db.execute(delete(Attempt).where(Attempt.id == ids["attempt_id"]))
        db.execute(delete(Event).where(Event.project_id == ids["project_id"]))
        db.execute(delete(Task).where(Task.project_id == ids["project_id"]))
        db.execute(delete(Agent).where(Agent.project_id == ids["project_id"]))
        db.execute(delete(AgentRole).where(AgentRole.project_id == ids["project_id"]))
        db.execute(delete(Mission).where(Mission.id == ids["mission_id"]))
        db.execute(delete(CredentialPool).where(CredentialPool.id == ids["pool_id"]))
        db.execute(delete(Project).where(Project.id == ids["project_id"]))
    valkey.delete(session_tokens.attempt_jtis_key(ids["attempt_id"]))


@pytest.fixture
def spawn_world(tmp_path: Path):
    valkey = default_store().client
    ids = {
        "project_id": new_id("proj"),
        "pool_id": new_id("pool"),
        "mission_id": new_id("mis"),
        "task_id": new_id("tsk"),
        "parent_id": new_id("ag"),
        "attempt_id": new_id("att"),
        "qa_role_id": new_id("role"),
        "be_role_id": new_id("role"),
        "ro_role_id": new_id("role"),
    }
    _seed_spawn_world(ids)
    parent_token = session_tokens.issue_session_token(
        agent_id=ids["parent_id"],
        project_id=ids["project_id"],
        attempt_id=ids["attempt_id"],
        tool_groups=["files", "tests", "quality", "git", "tasks", "skills"],
        attempt_timeout_seconds=600,
        client=valkey,
    )
    yield {**ids, "parent_token": parent_token, "valkey": valkey, "tmp_path": tmp_path}
    _cleanup_spawn_world(ids, valkey)


def test_spawn_sub_agent_inherits_rules_routes_skills_and_records_activation(spawn_world) -> None:
    with session_scope() as db:
        _, skill_ver_id = _import_enabled_skill(
            db,
            spawn_world["tmp_path"] / "sub-skills",
            name="sub-qa-checklist",
            description="Verify API and tests with deterministic checks",
            roles="qa_engineer",
            body="Run pytest and check real stdout.",
        )
        parent = db.get(Agent, spawn_world["parent_id"])
        parent_perms = PermissionSet(
            tools=frozenset({"files", "tests", "quality", "git", "tasks", "skills"}),
            paths=frozenset({"loom-api/**"}),
            can_write=True,
            max_depth=3,
            max_turns=15,
            max_usd=3.0,
        )
        result = spawn_sub_agent(
            db,
            parent_agent=parent,
            parent_token=spawn_world["parent_token"],
            role_id=spawn_world["qa_role_id"],
            task_id=spawn_world["task_id"],
            requested_tool_groups=["files", "tests", "skills"],
            credential_pool_id=spawn_world["pool_id"],
            valkey_client=spawn_world["valkey"],
            parent_permissions=parent_perms,
            writable_globs=["loom-api/tests/**"],
            max_turns=10,
            max_usd=1.5,
        )
        assert result.compiled is not None
        assert policy.POLICY in result.compiled.system_prompt
        assert "Keep functions under 80 lines." in result.compiled.tiers["tier_3_task"]
        assert "#24103D" not in result.compiled.tiers["tier_3_task"]
        assert "testing_tdd_standards" in result.compiled.tiers["tier_3_task"]
        assert "sub-qa-checklist" in result.compiled.tiers["tier_4_skills"]
        assert "Run pytest and check real stdout." in result.compiled.tiers["tier_4_skills"]
        assert result.compiled.permissions.tools == frozenset({"files", "tests", "skills"})
        assert result.compiled.permissions.paths == frozenset({"loom-api/tests/**"})
        assert result.compiled.permissions.max_turns == 10
        assert result.compiled.permissions.max_usd == 1.5
        act = db.scalar(select(SkillActivation).where(SkillActivation.agent_id == result.agent.id))
        assert act is not None and act.skill_version_id == skill_ver_id
        spawn_world["valkey"].delete(spawn_guard.agent_jtis_key(result.agent.id))


def test_spawn_sub_agent_rejects_escalation_on_tools_globs_turns_and_usd(spawn_world) -> None:
    parent_perms = PermissionSet(
        tools=frozenset({"files", "tests", "skills"}),
        paths=frozenset({"loom-api/src/**"}),
        can_write=True,
        max_depth=3,
        max_turns=12,
        max_usd=2.5,
    )
    with session_scope() as db:
        parent = db.get(Agent, spawn_world["parent_id"])
        common = dict(
            parent_agent=parent,
            parent_token=spawn_world["parent_token"],
            role_id=spawn_world["be_role_id"],
            task_id=spawn_world["task_id"],
            credential_pool_id=spawn_world["pool_id"],
            valkey_client=spawn_world["valkey"],
            parent_permissions=parent_perms,
        )
        # 1. Tool escalation beyond parent_permissions
        with pytest.raises(PermissionAttenuationError):
            spawn_sub_agent(db, requested_tool_groups=["files", "git"], **common)
        # 2. Writable glob escalation outside loom-api/src/**
        with pytest.raises(PermissionAttenuationError):
            spawn_sub_agent(db, requested_tool_groups=["files"], writable_globs=["loom-console/**"], **common)
        # 3. max_turns escalation (> 12)
        with pytest.raises(PermissionAttenuationError):
            spawn_sub_agent(db, requested_tool_groups=["files"], max_turns=13, **common)
        # 4. max_usd escalation (> 2.5)
        with pytest.raises(PermissionAttenuationError):
            spawn_sub_agent(db, requested_tool_groups=["files"], max_usd=2.6, **common)
        # 5. Also verifies AuthorizationError base class compatibility
        with pytest.raises(AuthorizationError):
            spawn_sub_agent(db, requested_tool_groups=["files"], max_turns=99, **common)

        # 6. Read-only parent cannot spawn writable child
        parent.role_id = spawn_world["ro_role_id"]
        db.commit()
        ro_token = session_tokens.issue_session_token(
            agent_id=parent.id, project_id=spawn_world["project_id"],
            attempt_id=spawn_world["attempt_id"], tool_groups=["files", "knowledge", "skills"],
            attempt_timeout_seconds=600, client=spawn_world["valkey"],
        )
        with pytest.raises(PermissionAttenuationError):
            spawn_sub_agent(
                db,
                parent_agent=parent,
                parent_token=ro_token,
                role_id=spawn_world["be_role_id"],
                task_id=spawn_world["task_id"],
                requested_tool_groups=["files"],
                credential_pool_id=spawn_world["pool_id"],
                valkey_client=spawn_world["valkey"],
            )
