"""Starts one Attempt inside a hardened loom-agent Sandbox (task 7.8; BR-SBX-001.1 and 7.6, BR-SWARM-001.4).

For a ready Task the dispatcher calls `start`, which in order:
1. creates the Task's Worktree on `task/{task_id}` (workspace.worktrees) and hands it to the sandbox user;
2. takes the Claim (Valkey lease and Claim row) for the chosen loom-agent;
3. opens the Attempt and a Run row that records it (`runner_id` is `sandbox:{container id}`);
4. creates and starts the container with the project's effective Execution_Profile limits, the loom-agent
   image, only that Worktree mounted at /work, and LOOM_MCP_URL, LOOM_GATEWAY_URL, LOOM_ALLOWED_TOOLS and
   the interim per-Attempt token in LOOM_SESSION_TOKEN (containers.session_token, replaced by task 8.2);
5. moves the Task to running.
A failure at any step undoes the later steps, gives the retry back (uncounted) and delays the Task by the
retry back-off, so a Docker outage does not spin. Ending an Attempt is `orchestrator.sandbox_runs`.

The Execution_Profile contributes limits, egress policy and environment. The image is always the
loom-agent harness image, because the harness is what talks to the gateway and MCP.
"""
import logging
import os
from datetime import timedelta
from pathlib import Path

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from config import settings
from containers import service as container_service
from containers import session_token
from containers.cell_quota import CellAcl, CellLedger, limits_from_credential, reserve_for_cell
from containers.spec import MAX_ENV_VALUE, SANDBOX_USER, CreateRequest
from credentials import resolve as credential_resolve
from lib.exceptions import ConflictError, LoomError, ValidationFailed
from lib.timeutil import new_id, utcnow
from metering import budgets
from models.agent import Agent, AgentRole
from models.coordination import Attempt
from models.project import Project
from models.run import Run
from models.work import Task
from orchestrator import capacity, compiler, policy
from registry.specialist_roles import get_sdlc_role
from services import agents, claims, events, runs, scope, settings_store, tasks
from skills import learning
from workspace import attempt_db, worktrees

logger = logging.getLogger(__name__)

DEFAULT_ALLOWED_TOOLS = "file_read,file_list,file_write,shell,git"
_SANDBOX_ACTION_NAMES = frozenset({"file_read", "file_list", "file_write", "shell", "git"})
DEFAULT_TASK_ROLE = "backend_engineer"
QUARANTINED_ALLOWED_TOOLS = "file_list,file_read"
QUARANTINED_EXPLORER_ROLES = frozenset({
    "explorer_researcher",
    "explorer",
    "quarantined_explorer",
    "researcher",
    "appsec_reviewer",
    "security_reviewer",
    "critic_challenger",
    "code_reviewer",
    "integrity_auditor",
    "independent_verifier",
    "reviewer",
})


def is_quarantined_role(
    role: str, permissions: compiler.PermissionSet | None = None
) -> bool:
    """True when the role is an explorer or read-only reviewer requiring CaMeL quarantine."""
    norm = (role or "").strip().lower().replace("-", "_")
    if norm in QUARANTINED_EXPLORER_ROLES:
        return True
    role_spec = get_sdlc_role(norm)
    if role_spec is not None:
        if role_spec.get("write_scope") == "read_only_quarantined":
            return True
        if bool(role_spec.get("read_only")) and not norm.endswith("_orchestrator"):
            return True
    if permissions is not None and not permissions.can_write and not norm.endswith("_orchestrator"):
        return True
    return False


def _map_sandbox_tool(raw: object) -> set[str]:
    name = str(raw).strip()
    if not name:
        return set()
    base = name.split("(", 1)[0].strip()
    if base in _SANDBOX_ACTION_NAMES:
        return {name}
    if name == "files":
        return {"file_read", "file_list", "file_write"}
    if name == "editor":
        return {"file_read", "file_list"}
    if name in ("terminal", "tests", "quality", "build_run"):
        return {"shell"}
    return set()


def _sandbox_action_tools(compiled_tools: object) -> str:
    """Map compiled role/MCP tool groups into loom-agent local action names."""
    actions: set[str] = set()
    for raw in compiled_tools or ():
        actions.update(_map_sandbox_tool(raw))
    return ",".join(sorted(actions)) or DEFAULT_ALLOWED_TOOLS
TOKEN_GRACE_SECONDS = 300
ACTOR = "orchestrator"
SANDBOX_UID = int(SANDBOX_USER.split(":")[0])
SANDBOX_GID = int(SANDBOX_USER.split(":")[1])


def agent_env(
    token: str,
    *,
    policy_hash: str = "",
    role: str = "",
    allowed_tools: str = DEFAULT_ALLOWED_TOOLS,
    writable_paths: str = "",
    activated_skills: str = "",
    compiled_tiers: str = "",
    quarantined_explorer: bool | None = None,
    attempt_db_name: str = "",
) -> dict[str, str]:
    """The environment a loom-agent container receives. The token is the only credential in it."""
    quarantined = is_quarantined_role(role) if quarantined_explorer is None else bool(quarantined_explorer)
    effective_tools = QUARANTINED_ALLOWED_TOOLS if quarantined else (allowed_tools or DEFAULT_ALLOWED_TOOLS)
    env = {
        "LOOM_SESSION_TOKEN": token,
        "LOOM_MCP_URL": settings.mcp_url,
        "LOOM_GATEWAY_URL": settings.gateway_url,
        "LOOM_ALLOWED_TOOLS": effective_tools[:MAX_ENV_VALUE],
    }
    if quarantined:
        env["LOOM_QUARANTINED_EXPLORER"] = "true"
    if policy_hash:
        env["LOOM_POLICY_HASH"] = policy_hash[:MAX_ENV_VALUE]
        env["LOOM_POLICY_VERSION"] = policy.POLICY_VERSION[:MAX_ENV_VALUE]
    if role:
        env["LOOM_AGENT_ROLE"] = role[:120]
    if writable_paths and not quarantined:
        env["LOOM_WRITABLE_PATHS"] = writable_paths[:MAX_ENV_VALUE]
    if activated_skills:
        env["LOOM_ACTIVATED_SKILLS"] = activated_skills[:MAX_ENV_VALUE]
    if compiled_tiers:
        env["LOOM_COMPILED_TIERS"] = compiled_tiers[:MAX_ENV_VALUE]
    if attempt_db_name:
        env["LOOM_ATTEMPT_DB_NAME"] = attempt_db_name[:120]
    return env


def _open_entry(path: str, is_dir: bool) -> None:
    try:
        os.lchown(path, SANDBOX_UID, SANDBOX_GID)
    except (OSError, AttributeError):
        if not os.path.islink(path):
            os.chmod(path, 0o777 if is_dir else 0o666)


def hand_over(root: Path) -> None:
    """Let the unprivileged sandbox user write the Worktree. Owner change first, open permissions as a fallback."""
    _open_entry(str(root), True)
    for base, dirs, files in os.walk(root):
        for name in dirs:
            _open_entry(os.path.join(base, name), True)
        for name in files:
            _open_entry(os.path.join(base, name), False)


def allowance(db: Session, project: Project, platform_free: int) -> int:
    """How many Sandboxes this project may start now: platform free slots, project quota, and its budget."""
    if platform_free <= 0 or not budgets.check_call(db, project_id=project.id).allowed:
        return 0
    return min(platform_free, capacity.project_sandbox_room(db, project.id))


def _credential_key_id(headroom: object) -> str | None:
    if not isinstance(headroom, dict):
        return None
    credential = headroom.get("credential")
    if isinstance(credential, dict) and credential.get("id"):
        return str(credential["id"])
    return None


def _parse_allowed_roles(cred: dict) -> tuple[bool, frozenset[str]]:
    has_constraint = "allowed_roles" in cred or "roles" in cred
    raw_roles = cred.get("allowed_roles") if "allowed_roles" in cred else cred.get("roles")
    if isinstance(raw_roles, str):
        cleaned = raw_roles.strip()
        return has_constraint, frozenset({cleaned}) if cleaned else frozenset()
    if isinstance(raw_roles, (list, tuple, set, frozenset)):
        return has_constraint, frozenset(str(item).strip() for item in raw_roles if str(item).strip())
    return has_constraint, frozenset()


def _authorize_cell(project: Project, headroom: object, role: str) -> None:
    """Enforce per-cell project and role ACLs fail-closed when credential metadata specifies restrictions."""
    if not isinstance(headroom, dict):
        raise ValidationFailed("credential cell headroom metadata is invalid", field="credential_key_id")
    cred = headroom.get("credential")
    if cred is None:
        return
    if not isinstance(cred, dict):
        raise ValidationFailed("credential cell metadata is invalid", field="credential_key_id")
    cred_project_id = str(cred.get("project_id") or "").strip()
    has_role_constraint, roles = _parse_allowed_roles(cred)
    if not cred_project_id and not has_role_constraint:
        return
    effective_roles = roles if has_role_constraint else frozenset({role})
    CellAcl(project_id=cred_project_id or project.id, roles=effective_roles).authorize(project.id, role)


def _pool_key_id(headroom: object) -> str | None:
    if isinstance(headroom, dict) and headroom.get("pool_id"):
        return str(headroom["pool_id"])
    return None


def _admit_cell(project: Project, headroom: object, role: str, *, ledger: CellLedger | None = None) -> str | None:
    """Enforce cell ACLs and Valkey quota reservation; returns credential_key_id."""
    _authorize_cell(project, headroom, role)
    credential_key_id = _credential_key_id(headroom)
    cred = headroom.get("credential") if isinstance(headroom, dict) else None
    cell_key = credential_key_id or _pool_key_id(headroom)
    allowed, exceeded = reserve_for_cell(project.id, cell_key, limits_from_credential(cred), ledger=ledger)
    if not allowed:
        raise ValidationFailed(f"credential cell quota exhausted ({exceeded})", field="credential_key_id")
    return credential_key_id


def start(
    db: Session,
    project: Project,
    task: Task,
    agent: Agent,
    *,
    ledger: CellLedger | None = None,
) -> bool:
    """Start the Attempt in a new Sandbox. True when it runs, False when the Task stays ready."""
    if not budgets.check_call(db, project_id=project.id, mission_id=task.mission_id).allowed:
        logger.info("task %s not dispatched: budget limit reached", task.id)
        return False
    headroom = credential_resolve.ensure_agent_pool_headroom(db, project.id, agent, task_id=task.id, actor=ACTOR)
    if headroom is None:
        logger.info("task %s not dispatched: agent %s pool has no headroom", task.id, agent.id)
        return False
    role = _resolve_task_role(task, agent=agent, db=db)
    try:
        credential_key_id = _admit_cell(project, headroom, role, ledger=ledger)
        return _launch(db, project, task, agent, credential_key_id=credential_key_id)
    except LoomError as exc:
        _defer(db, task, f"sandbox did not start ({exc.code}): {exc.message}")
        return False


def start_review(
    db: Session,
    project: Project,
    task: Task,
    run: Run,
    agent: Agent,
    *,
    ledger: CellLedger | None = None,
) -> bool:
    """Launch a quarantined `loom_agent` sandbox for an `in_review` review Run."""
    if not budgets.check_call(db, project_id=project.id, mission_id=task.mission_id).allowed:
        return False
    headroom = credential_resolve.ensure_agent_pool_headroom(db, project.id, agent, task_id=task.id, actor=ACTOR)
    if headroom is None:
        return False
    try:
        credential_key_id = _admit_cell(project, headroom, "code_reviewer", ledger=ledger)
        tree = worktrees.create_worktree(db, task.id, agent.id, ACTOR)
        manager, effective = container_service.manager_for(db, project.id)
        review_attempt = Attempt(id=new_id("a"), task_id=task.id, agent_id=agent.id)
        if hasattr(db, "add"):
            db.add(review_attempt)
            db.flush()
        run.cwd = tree["path"]
        ttl = int(settings_store.get(db, "run_timeout_seconds")) + TOKEN_GRACE_SECONDS
        token = session_token.issue(project_id=project.id, task_id=task.id, attempt_id=review_attempt.id,
                                    agent_id=agent.id, ttl_seconds=ttl)
        env = agent_env(token, role="code_reviewer", allowed_tools=QUARANTINED_ALLOWED_TOOLS, quarantined_explorer=True)
        started = _start_container(db, manager, project.id, effective["profile"], task, run,
                                   env=env, credential_key_id=credential_key_id, is_review=True)
        now = utcnow()
        lease = int(settings_store.get(db, "run_lease_seconds"))
        run.status, run.started_at, run.lease_until = "running", now, now + timedelta(seconds=lease)
        run.runner_id = f"{agents.SANDBOX_RUN_PREFIX}{started['id'][:12]}"
        agents.touch(db, agent.id, "working", f"reviewing {task.title[:80]}")
        events.record(db, "sandbox.started", f"{agent.display_name} started review in {started['name']}",
                      actor=ACTOR, project_id=task.project_id,
                      data={"task_id": task.id, "run_id": run.id, "container_id": started["id"], "role": "code_reviewer"})
        return True
    except LoomError as exc:
        logger.warning("review sandbox start failed for %s: %s", task.id, exc.message)
        return False


def _defer(db: Session, task: Task, reason: str) -> None:
    backoff = int(settings_store.get(db, "retry_backoff_seconds"))
    task.not_before = utcnow() + timedelta(seconds=max(backoff, 10))
    events.record(db, "sandbox.start_failed", reason[:300], actor=ACTOR, project_id=task.project_id,
                  data={"task_id": task.id})


def _role_from_agent(agent: Agent | None, db: Session | None) -> str | None:
    if agent is None:
        return None
    agent_role = getattr(agent, "role", None)
    if isinstance(agent_role, str) and agent_role.strip():
        return agent_role.strip()
    role_id = getattr(agent, "role_id", None)
    if not isinstance(role_id, str) or not role_id.strip():
        return None
    clean_rid = role_id.strip()
    if get_sdlc_role(clean_rid) is not None:
        return clean_rid
    if db is not None and hasattr(db, "get"):
        try:
            role_row = db.get(AgentRole, clean_rid)
        except SQLAlchemyError:
            return None
        if role_row is not None and getattr(role_row, "name", ""):
            return str(role_row.name).strip()
    return None


def _resolve_task_role(
    task: Task, agent: Agent | None = None, db: Session | None = None
) -> str:
    raw = getattr(task, "role", None)
    if isinstance(raw, str) and raw.strip():
        return raw.strip()
    from_agent = _role_from_agent(agent, db)
    if from_agent:
        return from_agent
    comp = str(getattr(task, "component", "") or "").strip()
    if comp and get_sdlc_role(comp) is not None:
        return comp
    return DEFAULT_TASK_ROLE


def _compile_task_launch(
    db: Session, project: Project, task: Task, agent: Agent | None = None
) -> tuple[str, compiler.CompiledAssignment, list[dict], object]:
    role = _resolve_task_role(task, agent=agent, db=db)
    desc = str(getattr(task, "description", "") or "").strip()
    task_text = f"{task.title}\n{desc}".strip() if desc else str(task.title)
    skills, decision = compiler.route_assignment_skills(
        db, project_id=project.id, task_text=task_text, role=role
    )
    touches = scope.effective_touches(getattr(task, "touches", None) or [], getattr(task, "component", "") or "")
    permissions = compiler.permissions_for_sdlc_role(role, touches=touches)
    role_spec = get_sdlc_role(role)
    role_rulebooks = list(role_spec.get("mandatory_rulebooks", [])) if role_spec else []
    learning_brief = ""
    if db is not None and hasattr(db, "execute"):
        try:
            learning_brief = str(learning.summarize_role_learnings(db, role, limit=5).get("brief") or "")
        except SQLAlchemyError:
            logger.warning("role learning lookup skipped during compile", exc_info=True)
    untrusted_note = f"Distilled role learnings (prior attempts):\n{learning_brief}" if learning_brief else ""
    compiled = compiler.compile_assignment(
        project,
        task,
        permissions,
        skills=skills,
        untrusted_context=untrusted_note,
        role=role,
        role_rulebooks=role_rulebooks,
    )
    return role, compiled, skills, decision


def _start_container(
    db: Session,
    manager,
    project_id: str,
    base_profile: dict,
    task: Task,
    run: Run,
    *,
    env: dict[str, str],
    credential_key_id: str | None,
    is_review: bool = False,
) -> dict:
    """Create and start one hardened sandbox container with rollback on start error."""
    request = CreateRequest(
        task_id=task.id,
        worktree=f"{worktrees.WORKTREES_DIRNAME}/{task.id}",
        env=env,
        credential_key_id=credential_key_id,
    )
    profile = {**base_profile, "image": settings.agent_image}
    container_id = None
    try:
        container_id = manager.create(project_id, profile, request)["id"]
        if db is not None and hasattr(db, "commit"):
            db.commit()
        return manager.start(project_id, container_id)
    except Exception:
        _undo(db, manager, project_id, task, run, container_id, is_review=is_review)
        raise


def _launch(
    db: Session,
    project: Project,
    task: Task,
    agent: Agent,
    *,
    credential_key_id: str | None = None,
) -> bool:
    role, compiled, skills, decision = _compile_task_launch(db, project, task, agent=agent)
    quarantined = is_quarantined_role(role, compiled.permissions)
    compiled_prompt = f"{compiled.system_prompt}\n\n{compiled.user_prompt}"
    tree = worktrees.create_worktree(db, task.id, agent.id, ACTOR)
    hand_over(Path(tree["path"]))
    manager, effective = container_service.manager_for(db, project.id)
    claims.hold(db, task, agent)
    attempt = claims.begin_attempt(db, task, agent.id)
    attempt_db_name = attempt_db.provision_for_session(db, attempt.id)
    run = runs.create(db, task, "implement", agent, compiled_prompt)
    run.cwd = tree["path"]
    ttl = int(settings_store.get(db, "run_timeout_seconds")) + TOKEN_GRACE_SECONDS
    token = session_token.issue(project_id=project.id, task_id=task.id, attempt_id=attempt.id,
                                agent_id=agent.id, ttl_seconds=ttl)
    env = agent_env(
        token,
        policy_hash=compiled.policy_hash,
        role=role,
        allowed_tools=QUARANTINED_ALLOWED_TOOLS if quarantined else _sandbox_action_tools(compiled.permissions.tools),
        writable_paths="" if quarantined else ",".join(sorted(compiled.permissions.paths)),
        activated_skills=",".join(str(item.get("name", "")) for item in skills if item.get("name")),
        compiled_tiers=",".join(compiled.tiers.keys()),
        quarantined_explorer=quarantined,
        attempt_db_name=attempt_db_name,
    )
    compiler.record_skill_activations(db, attempt_id=attempt.id, agent_id=agent.id, decision=decision)
    started = _start_container(db, manager, project.id, effective["profile"], task, run,
                               env=env, credential_key_id=credential_key_id)
    _record(db, task, agent, run, started, policy_hash=compiled.policy_hash, role=role)
    return True


def _undo(
    db: Session,
    manager,
    project_id: str,
    task: Task,
    run: Run,
    container_id: str | None,
    *,
    is_review: bool = False,
) -> None:
    """Remove the container if it exists, free the Claim and give the retry back."""
    if container_id:
        try:
            manager.destroy(project_id, container_id)
        except LoomError:
            logger.warning("container %s could not be removed after a failed start", container_id, exc_info=True)
    if not is_review:
        claims.release(db, task.id)
    claims.end_attempt(db, task, "start_failed", counted=is_review)
    run.status, run.finished_at = "failed", utcnow()
    run.finish_reason, run.error = "spawn_failed", "the sandbox could not be created or started"


def _record(
    db: Session,
    task: Task,
    agent: Agent,
    run: Run,
    started: dict,
    *,
    policy_hash: str = "",
    role: str = "",
) -> None:
    now = utcnow()
    lease = int(settings_store.get(db, "run_lease_seconds"))
    run.status, run.started_at, run.lease_until = "running", now, now + timedelta(seconds=lease)
    run.runner_id = f"{agents.SANDBOX_RUN_PREFIX}{started['id'][:12]}"
    task.assigned_agent_id, task.assigned_agent_name = agent.id, agent.display_name
    tasks.set_status(db, task, "claimed", ACTOR, f"sandbox created for {agent.display_name}")
    tasks.set_status(db, task, "running", ACTOR, "agent started in its sandbox")
    agents.touch(db, agent.id, "working", f"sandbox on {task.title[:80]}")
    event_data = {"task_id": task.id, "run_id": run.id, "container_id": started["id"], "image": started["image"]}
    if policy_hash:
        event_data["policy_hash"] = policy_hash
    if role:
        event_data["role"] = role
    events.record(db, "sandbox.started", f"{agent.display_name} started in {started['name']}", actor=ACTOR,
                  project_id=task.project_id, data=event_data)
