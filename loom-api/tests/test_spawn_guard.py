"""Unit tests for the shared spawn guard, sub-agent spawning, cascade stop, and cost roll-up."""
import time

import pytest
from sqlalchemy import delete, func, select

from lib.db import session_scope
from lib.exceptions import AuthenticationError, AuthorizationError, ScopeViolation, ValidationFailed
from lib.leases import default_store
from lib.timeutil import new_id, utcnow
from models.agent import Agent, AgentRole
from models.credential import CredentialPool
from models.project import Project
from models.usage import UsageLedger
from models.work import Mission, Task
from rbac import session_tokens
from swarm import spawn_guard
from swarm.spawn_guard import (
    SpawnLimitExceeded,
    check_spawn_allowed,
    roll_up_sub_agent_cost,
    spawn_sub_agent,
    stop_sub_agents,
)


@pytest.fixture
def db_env():
    """Create isolated project, pool, mission, task, role, and parent agent rows."""
    valkey = default_store().client
    proj_id, other_proj_id = new_id("proj"), new_id("proj")
    pool_id, other_pool_id = new_id("pool"), new_id("pool")
    mission_id, task_id, role_id = new_id("mis"), new_id("tsk"), new_id("role")
    parent_id, attempt_id = new_id("ag"), new_id("att")

    with session_scope() as db:
        db.add(Project(id=proj_id, name="Spawn Test", root_path="/tmp/spawn-test"))
        db.add(Project(id=other_proj_id, name="Other Project", root_path="/tmp/other-test"))
        db.flush()
        db.add(CredentialPool(id=pool_id, project_id=proj_id, name="primary"))
        db.add(CredentialPool(id=other_pool_id, project_id=other_proj_id, name="foreign"))
        db.flush()
        db.add(Mission(id=mission_id, project_id=proj_id, goal="Test swarm", budget_limit_usd=5.0))
        db.add(
            AgentRole(
                id=role_id,
                project_id=proj_id,
                scope_key=proj_id,
                name="worker",
                allowed_tool_groups=["files", "git"],
                risk_ceiling="medium",
            )
        )
        db.add(
            Agent(
                id=parent_id,
                display_name="parent-agent",
                runtime="loom_agent",
                model="gpt-4o",
                project_id=proj_id,
                home_project_id=proj_id,
                credential_pool_id=pool_id,
                status="running",
                state="connected",
            )
        )
        db.flush()
        db.add(Task(id=task_id, project_id=proj_id, mission_id=mission_id, title="Parent task"))

    parent_token = session_tokens.issue_session_token(
        agent_id=parent_id,
        project_id=proj_id,
        attempt_id=attempt_id,
        tool_groups=["files", "git", "tasks"],
        attempt_timeout_seconds=600,
        client=valkey,
    )

    yield {
        "project_id": proj_id,
        "other_project_id": other_proj_id,
        "pool_id": pool_id,
        "other_pool_id": other_pool_id,
        "mission_id": mission_id,
        "task_id": task_id,
        "role_id": role_id,
        "parent_id": parent_id,
        "attempt_id": attempt_id,
        "parent_token": parent_token,
        "valkey": valkey,
    }

    with session_scope() as db:
        db.execute(delete(UsageLedger).where(UsageLedger.project_id.in_([proj_id, other_proj_id])))
        db.execute(delete(Task).where(Task.project_id.in_([proj_id, other_proj_id])))
        db.execute(delete(Agent).where(Agent.project_id.in_([proj_id, other_proj_id])))
        db.execute(delete(AgentRole).where(AgentRole.id == role_id))
        db.execute(delete(Mission).where(Mission.id == mission_id))
        db.execute(delete(CredentialPool).where(CredentialPool.id.in_([pool_id, other_pool_id])))
        db.execute(delete(Project).where(Project.id.in_([proj_id, other_proj_id])))
    valkey.delete(session_tokens.attempt_jtis_key(attempt_id))


def test_check_spawn_allowed_concurrency_and_depth() -> None:
    """Concurrency and depth limits enforce bounds and name the first exceeded limit."""
    ok = check_spawn_allowed(
        concurrent_agents=2,
        max_concurrent_agents=4,
        depth=2,
        max_depth=2,
        recent_spawns=1,
        max_spawn_rate=5,
        mission_spent_usd=1.0,
        estimated_cost_usd=0.5,
        mission_budget_usd=2.0,
    )
    assert ok.allowed is True

    with pytest.raises(SpawnLimitExceeded) as exc_conc:
        check_spawn_allowed(
            concurrent_agents=4,
            max_concurrent_agents=4,
            depth=10,
            max_depth=2,
            recent_spawns=99,
            max_spawn_rate=5,
            mission_spent_usd=100.0,
            estimated_cost_usd=1.0,
            mission_budget_usd=1.0,
        )
    assert exc_conc.value.code == "spawn_limit_exceeded"
    assert exc_conc.value.field == "max_concurrent_agents"
    assert "max_concurrent_agents=4" in exc_conc.value.message

    with pytest.raises(SpawnLimitExceeded) as exc_depth:
        check_spawn_allowed(concurrent_agents=0, max_concurrent_agents=4, depth=3)
    assert exc_depth.value.code == "spawn_limit_exceeded"
    assert exc_depth.value.field == "max_depth"
    assert "max_depth=2" in exc_depth.value.message

    assert check_spawn_allowed(depth=4, max_depth=4).allowed is True
    with pytest.raises(ValidationFailed):
        check_spawn_allowed(depth=3, max_depth=5)


def test_check_spawn_allowed_rate_and_budget() -> None:
    """Spawn rate and mission budget dimensions enforce bounds and return structured decisions."""
    with pytest.raises(SpawnLimitExceeded) as exc_rate:
        check_spawn_allowed(
            concurrent_agents=0,
            max_concurrent_agents=4,
            depth=1,
            max_depth=2,
            recent_spawns=5,
            max_spawn_rate=5,
            mission_spent_usd=10.0,
            estimated_cost_usd=1.0,
            mission_budget_usd=1.0,
        )
    assert exc_rate.value.code == "spawn_limit_exceeded"
    assert exc_rate.value.field == "max_spawn_rate"
    assert "max_spawn_rate=5" in exc_rate.value.message

    with pytest.raises(SpawnLimitExceeded) as exc_budget:
        check_spawn_allowed(
            mission_spent_usd=4.5,
            estimated_cost_usd=0.6,
            mission_budget_usd=5.0,
        )
    assert exc_budget.value.code == "spawn_limit_exceeded"
    assert exc_budget.value.field == "mission_budget_usd"
    assert "mission_budget_usd=5.0" in exc_budget.value.message

    decision = check_spawn_allowed(concurrent_agents=5, max_concurrent_agents=5, raise_on_exceed=False)
    assert decision.allowed is False
    assert decision.exceeded_limit == "max_concurrent_agents"
    assert decision.limit_value == 5


def test_spawn_sub_agent_pool_scope_and_narrowing(db_env: dict) -> None:
    """Permitted pool succeeds with narrowed token; cross-project pool is rejected."""
    with session_scope() as db:
        parent = db.get(Agent, db_env["parent_id"])
        assert parent is not None

        with pytest.raises(ScopeViolation):
            spawn_sub_agent(
                db,
                parent_agent=parent,
                parent_token=db_env["parent_token"],
                role_id=db_env["role_id"],
                task_id=db_env["task_id"],
                requested_tool_groups=["files"],
                credential_pool_id=db_env["other_pool_id"],
                valkey_client=db_env["valkey"],
            )

        result = spawn_sub_agent(
            db,
            parent_agent=parent,
            parent_token=db_env["parent_token"],
            role_id=db_env["role_id"],
            task_id=db_env["task_id"],
            requested_tool_groups=["files"],
            credential_pool_id=db_env["pool_id"],
            valkey_client=db_env["valkey"],
        )
        assert result.agent.parent_agent_id == parent.id
        assert result.agent.project_id == db_env["project_id"]
        assert result.agent.credential_pool_id == db_env["pool_id"]
        assert result.claims.agent_id == result.agent.id
        assert result.claims.tool_groups == ("files",)
        assert result.decision.allowed is True

        verified = session_tokens.verify_session_token(result.token, client=db_env["valkey"])
        assert verified.agent_id == result.agent.id
        db_env["valkey"].delete(spawn_guard.agent_jtis_key(result.agent.id))


def test_stop_sub_agents_cascades_and_revokes_tokens(db_env: dict) -> None:
    """Stopping a parent's sub-agents marks descendants stopped/offline and revokes their tokens."""
    valkey = db_env["valkey"]
    with session_scope() as db:
        parent = db.get(Agent, db_env["parent_id"])
        assert parent is not None
        child_res = spawn_sub_agent(
            db,
            parent_agent=parent,
            parent_token=db_env["parent_token"],
            role_id=db_env["role_id"],
            task_id=db_env["task_id"],
            requested_tool_groups=["files", "git"],
            credential_pool_id=db_env["pool_id"],
            valkey_client=valkey,
        )
        grandchild_res = spawn_sub_agent(
            db,
            parent_agent=child_res.agent,
            parent_token=child_res.token,
            role_id=db_env["role_id"],
            task_id=db_env["task_id"],
            requested_tool_groups=["files"],
            credential_pool_id=db_env["pool_id"],
            valkey_client=valkey,
        )
        child_id, grandchild_id = child_res.agent.id, grandchild_res.agent.id
        child_token, grandchild_token = child_res.token, grandchild_res.token

        assert session_tokens.verify_session_token(child_token, client=valkey).agent_id == child_id
        assert session_tokens.verify_session_token(grandchild_token, client=valkey).agent_id == grandchild_id

        summary = stop_sub_agents(db, parent_agent_id=parent.id, valkey_client=valkey)
        assert set(summary["stopped_agent_ids"]) == {child_id, grandchild_id}
        assert summary["revoked_tokens"] >= 2

        db.expire_all()
        child_row = db.get(Agent, child_id)
        grandchild_row = db.get(Agent, grandchild_id)
        assert child_row is not None and child_row.status == "stopped" and child_row.state == "offline"
        assert grandchild_row is not None and grandchild_row.status == "stopped" and grandchild_row.state == "offline"

    with pytest.raises(AuthenticationError):
        session_tokens.verify_session_token(child_token, client=valkey)
    with pytest.raises(AuthenticationError):
        session_tokens.verify_session_token(grandchild_token, client=valkey)
    assert session_tokens.verify_session_token(db_env["parent_token"], client=valkey).agent_id == db_env["parent_id"]


CASCADE_STOP_SECONDS = 10.0
REVOCATION_SECONDS = 5.0


def _spawn(db, env: dict, parent: Agent, token: str, groups: list[str]):
    return spawn_sub_agent(
        db, parent_agent=parent, parent_token=token, role_id=env["role_id"], task_id=env["task_id"],
        requested_tool_groups=groups, credential_pool_id=env["pool_id"], valkey_client=env["valkey"],
    )


def test_revoked_token_is_rejected_within_five_seconds(db_env: dict) -> None:
    """A revoked Session_Token fails verification at once, under the key loom-mcp reads."""
    valkey = db_env["valkey"]
    started = time.monotonic()
    jti = session_tokens.revoke_token(db_env["parent_token"], client=valkey)
    with pytest.raises(AuthenticationError):
        session_tokens.verify_session_token(db_env["parent_token"], client=valkey)
    assert time.monotonic() - started < REVOCATION_SECONDS
    assert session_tokens.revoked_key(jti) == f"loom:revoked:jti:{jti}"
    assert valkey.exists(session_tokens.revoked_key(jti)) == 1


def test_sub_agent_cascade_stop_finishes_within_ten_seconds_and_depth_limit_holds(db_env: dict) -> None:
    """Parent, child and grandchild fit the default depth; a fourth level is refused; stop is fast."""
    valkey = db_env["valkey"]
    with session_scope() as db:
        parent = db.get(Agent, db_env["parent_id"])
        child = _spawn(db, db_env, parent, db_env["parent_token"], ["files", "git"])
        grandchild = _spawn(db, db_env, child.agent, child.token, ["files"])
        with pytest.raises(SpawnLimitExceeded) as refused:
            _spawn(db, db_env, grandchild.agent, grandchild.token, ["files"])
        assert refused.value.field == "max_depth"
        assert db.scalar(select(func.count()).select_from(Agent).where(Agent.parent_agent_id == grandchild.agent.id)) == 0
        started = time.monotonic()
        summary = stop_sub_agents(db, parent_agent_id=parent.id, valkey_client=valkey)
        for token in (child.token, grandchild.token):
            with pytest.raises(AuthenticationError):
                session_tokens.verify_session_token(token, client=valkey)
        assert time.monotonic() - started < CASCADE_STOP_SECONDS
        assert set(summary["stopped_agent_ids"]) == {child.agent.id, grandchild.agent.id}


def test_spawn_attenuates_downward_only_across_levels(db_env: dict) -> None:
    """P_child <= P_parent: a child cannot regain a group its parent dropped, at any level."""
    with session_scope() as db:
        parent = db.get(Agent, db_env["parent_id"])
        child = _spawn(db, db_env, parent, db_env["parent_token"], ["files"])
        assert set(child.claims.tool_groups) <= {"files", "git", "tasks"}
        with pytest.raises(AuthorizationError):
            _spawn(db, db_env, child.agent, child.token, ["files", "git"])
        with pytest.raises(AuthorizationError):
            _spawn(db, db_env, child.agent, child.token, ["tasks"])
        assert db.scalar(select(func.count()).select_from(Agent).where(Agent.parent_agent_id == child.agent.id)) == 0


def _usage_row(
    proj_id: str,
    mis_id: str,
    agent_id: str,
    lineage: str,
    in_tok: int,
    out_tok: int,
    micro: int,
) -> UsageLedger:
    return UsageLedger(
        id=new_id("use"),
        project_id=proj_id,
        mission_id=mis_id,
        agent_id=agent_id,
        agent_lineage=lineage,
        input_tokens=in_tok,
        output_tokens=out_tok,
        cost_microcents=micro,
        created_at=utcnow(),
    )


def test_roll_up_sub_agent_cost_hierarchy(db_env: dict) -> None:
    """Cost roll-up aggregates tokens and microcents across parent, child, grandchild, and Mission."""
    valkey = db_env["valkey"]
    with session_scope() as db:
        parent = db.get(Agent, db_env["parent_id"])
        assert parent is not None
        child_res = spawn_sub_agent(
            db,
            parent_agent=parent,
            parent_token=db_env["parent_token"],
            role_id=db_env["role_id"],
            task_id=db_env["task_id"],
            requested_tool_groups=["files", "git"],
            credential_pool_id=db_env["pool_id"],
            valkey_client=valkey,
        )
        grandchild_res = spawn_sub_agent(
            db,
            parent_agent=child_res.agent,
            parent_token=child_res.token,
            role_id=db_env["role_id"],
            task_id=db_env["task_id"],
            requested_tool_groups=["files"],
            credential_pool_id=db_env["pool_id"],
            valkey_client=valkey,
        )
        proj_id, mis_id = db_env["project_id"], db_env["mission_id"]
        db.add_all([
            _usage_row(proj_id, mis_id, parent.id, f",{parent.id},", 100, 50, 1_000_000),
            _usage_row(proj_id, mis_id, child_res.agent.id, f",{parent.id},{child_res.agent.id},", 200, 100, 2_500_000),
            _usage_row(
                proj_id,
                mis_id,
                grandchild_res.agent.id,
                f",{parent.id},{child_res.agent.id},{grandchild_res.agent.id},",
                300,
                150,
                1_500_000,
            ),
        ])
        db.commit()

        rollup = roll_up_sub_agent_cost(db, parent_agent_id=parent.id)
        assert rollup["calls"] == 3
        assert rollup["input_tokens"] == 600
        assert rollup["output_tokens"] == 300
        assert rollup["total_tokens"] == 900
        assert rollup["cost_microcents"] == 5_000_000
        assert rollup["cost_cents"] == 5
        assert set(rollup["descendant_agent_ids"]) == {child_res.agent.id, grandchild_res.agent.id}
        assert rollup["by_agent"][parent.id]["cost_microcents"] == 1_000_000
        assert rollup["by_agent"][child_res.agent.id]["cost_microcents"] == 2_500_000
        assert rollup["by_agent"][grandchild_res.agent.id]["cost_microcents"] == 1_500_000
        assert rollup["by_mission"][mis_id]["total_tokens"] == 900
        assert rollup["by_mission"][mis_id]["cost_microcents"] == 5_000_000

    valkey.delete(spawn_guard.agent_jtis_key(child_res.agent.id))
    valkey.delete(spawn_guard.agent_jtis_key(grandchild_res.agent.id))
