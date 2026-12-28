"""Orchestrator status, model selection, chat, decisions, immediate dispatch and loop cycles."""
import asyncio
import logging
import re
from typing import Any

import httpx
from fastapi import APIRouter, Body, Depends, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from config import settings
from lib.db import get_db, session_scope
from lib.exceptions import OrchestratorUnavailable
from lib.schemas import ChatIn
from lib.timeutil import utcnow
from models.comms import Decision
from models.credential import Credential, CredentialPool, CredentialPoolMember, CredentialUsage
from orchestrator import auth_hub, capacity, chat, dispatcher, llm, llm_fallback, loop_engine, policy, roundtable, watchdog, workflows
from scheduler import engine
from services import settings_store, system
from services.serialize import decision_json

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/orchestrator", tags=["orchestrator"])
_DISPATCH_COUNT_RE = re.compile(r"\b(runs|ide|sandbox)=(\d+)")
_GATEWAY_METRICS_TIMEOUT = 2.0


class LoopStartIn(BaseModel):
    project_id: str
    goal: str = ""
    autonomy_mode: str | None = None
    max_iterations: int = Field(default=10, ge=1, le=100)
    no_progress_limit: int = Field(default=3, ge=1, le=20)
    failure_limit: int = Field(default=3, ge=1, le=20)
    loop_id: str | None = None


class LoopStepIn(BaseModel):
    project_id: str
    loop_id: str | None = None
    operator_action: bool = False


class AutonomyModeIn(BaseModel):
    project_id: str
    autonomy_mode: str


class DispatchIn(BaseModel):
    """Optional scope hint for immediate orchestrator dispatch."""

    project_id: str | None = Field(default=None, max_length=64)


class OrchestratorStatusOut(BaseModel):
    """Orchestrator health, active model, policy rules, and capacity snapshot."""

    model_config = ConfigDict(extra="allow")

    model: str
    health: dict[str, Any]
    policy_version: str
    policy: dict[str, Any] | str
    plan_rules: dict[str, Any] | str
    capacity: dict[str, Any]


class DynamicDictOut(BaseModel):
    """Typed dictionary response model for dynamic orchestrator payloads."""

    model_config = ConfigDict(extra="allow")


class CycleOut(BaseModel):
    """Response after queuing an orchestrator cycle."""

    queued: bool


class DispatchOut(BaseModel):
    """Immediate watchdog sweep + task dispatch summary and live capacity snapshot."""

    watchdog: str
    dispatch: str
    runs_started: int = 0
    ide_assigned: int = 0
    sandbox_started: int = 0
    blocked_reason: str | None = None
    project_id: str | None = None
    capacity: dict[str, Any]
    dispatched_at: str


class ProvidersOut(BaseModel):
    """Available AI providers catalog with active model and provider hint."""

    providers: list[dict[str, Any]]
    active_model: str
    active_provider: str


class WorkflowSaveIn(BaseModel):
    """Request body to create or update a custom orchestrator workflow playbook."""

    id: str | None = Field(default=None, max_length=64)
    workflow_id: str | None = Field(default=None, max_length=64)
    project_id: str | None = Field(default=None, max_length=64)
    name: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=1000)
    slash_command: str = Field(default="", max_length=64)
    steps: list[str] = Field(default_factory=list, max_length=20)
    prompt_template: str = Field(default="", max_length=16000)
    mode: str = Field(default="agent", max_length=24, pattern="^(ask|plan|agent|swarm|spec)$")


class WorkflowRunIn(BaseModel):
    """Request body to expand and execute a workflow through orchestrator chat."""

    project_id: str | None = Field(default=None, max_length=64)
    input: str = Field(default="", max_length=8000)
    provider: str | None = Field(default=None, max_length=60)
    model: str | None = Field(default=None, max_length=200)
    mode: str | None = Field(default=None, max_length=24, pattern="^(ask|plan|agent|swarm|spec)$")
    reasoning_effort: str | None = Field(default=None, max_length=16, pattern="^(low|medium|high|xhigh)$")
    temperature: float = Field(default=0.35, ge=0.0, le=2.0)
    max_tokens: int = Field(default=4096, ge=64, le=32768)


class WorkflowDeleteOut(BaseModel):
    """Result of deleting a custom workflow playbook."""

    deleted: bool
    workflow_id: str


def _actor(request: Request) -> str:
    principal = getattr(request.state, "principal", None)
    return principal.user_id if principal is not None else "operator"


def _parse_dispatch_counts(summary: str) -> tuple[int, int, int, str | None]:
    counts = {match.group(1): int(match.group(2)) for match in _DISPATCH_COUNT_RE.finditer(summary)}
    blocked = summary if summary.startswith(("dispatch refused:", "kill switch ")) else None
    return counts.get("runs", 0), counts.get("ide", 0), counts.get("sandbox", 0), blocked


@router.get(
    "/status",
    response_model=OrchestratorStatusOut,
    summary="Get orchestrator model, policy and capacity status",
)
def orchestrator_status(db: Session = Depends(get_db)) -> dict[str, Any]:
    model = str(settings_store.get(db, "orchestrator_model"))
    return {
        "model": model,
        "health": system.ollama_status(model),
        "policy_version": policy.POLICY_VERSION,
        "policy": policy.POLICY,
        "plan_rules": policy.PLAN_RULES,
        "capacity": capacity.snapshot(db),
    }


def _remote_provider_models(db: Session, project_id: str | None = None) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for entry in llm_fallback.provider_catalog(db, project_id):
        if entry["id"] == "ollama" or not entry.get("configured"):
            continue
        for model_name in entry.get("models", []):
            items.append({
                "name": model_name,
                "size": 0,
                "family": entry["id"],
                "parameters": "",
                "provider": entry["id"],
                "label": entry.get("label", entry["id"]),
                "supports_reasoning": bool(entry.get("supports_reasoning")),
            })
    return items


def _active_provider(catalog: list[dict[str, Any]], active_model: str) -> str:
    for entry in catalog:
        if entry.get("configured") and active_model in entry.get("models", []):
            return str(entry["id"])
    for entry in catalog:
        if entry["id"] != "ollama" and entry.get("configured"):
            return str(entry["id"])
    return "ollama"


@router.get("/models", response_model=list[DynamicDictOut], summary="List available orchestrator models")
def models(project_id: str | None = None, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    try:
        return llm.list_models()
    except OrchestratorUnavailable:
        return _remote_provider_models(db, project_id)


@router.get("/providers", response_model=ProvidersOut,
            summary="List configured AI providers and active model selection")
def providers(project_id: str | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    catalog = llm_fallback.provider_catalog(db, project_id)
    active_model = str(settings_store.get(db, "orchestrator_model"))
    return {
        "providers": catalog,
        "active_model": active_model,
        "active_provider": _active_provider(catalog, active_model),
    }


def _float_list(value: Any) -> list[float]:
    if not isinstance(value, list):
        return []
    return [float(x) for x in value if isinstance(x, (int, float)) and not isinstance(x, bool)]


def _metric_num(raw: Any, fallback: float) -> float:
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return float(raw)
    return fallback


def _parse_gateway_providers(payload: Any) -> dict[str, dict[str, Any]]:
    raw = payload.get("providers") if isinstance(payload, dict) else None
    if isinstance(raw, dict):
        return {llm_fallback.canonical_provider(str(k)): v for k, v in raw.items() if isinstance(v, dict)}
    if isinstance(raw, list):
        return {llm_fallback.canonical_provider(str(item["provider"])): item
                for item in raw if isinstance(item, dict) and item.get("provider")}
    return {}


def _fetch_gateway_metrics() -> tuple[dict[str, dict[str, Any]], bool]:
    headers = {"Authorization": f"Bearer {settings.gateway_token}"} if settings.gateway_token else {}
    try:
        resp = httpx.get(settings.gateway_url.rstrip("/") + "/v1/metrics",
                         timeout=_GATEWAY_METRICS_TIMEOUT, headers=headers)
        resp.raise_for_status()
        return _parse_gateway_providers(resp.json()), True
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning("gateway provider metrics fetch failed: %s", exc.__class__.__name__)
        return {}, False


def _db_provider_usage(db: Session, project_id: str | None) -> dict[str, dict[str, int]]:
    stmt = (select(Credential.provider, func.coalesce(func.sum(CredentialUsage.requests), 0),
                   func.coalesce(func.sum(CredentialUsage.tokens), 0),
                   func.coalesce(func.sum(CredentialUsage.cost_cents), 0))
            .join(CredentialUsage, CredentialUsage.credential_id == Credential.id))
    if project_id:
        cred_ids = (select(CredentialPoolMember.credential_id)
                    .join(CredentialPool, CredentialPool.id == CredentialPoolMember.pool_id)
                    .where(CredentialPool.project_id == project_id))
        stmt = stmt.where(Credential.id.in_(cred_ids))
    usage: dict[str, dict[str, int]] = {}
    for raw_provider, reqs, tokens, cost in db.execute(stmt.group_by(Credential.provider)).all():
        key = llm_fallback.canonical_provider(str(raw_provider))
        bucket = usage.setdefault(key, {"requests": 0, "tokens": 0, "cost_cents": 0})
        bucket["requests"] += int(reqs or 0)
        bucket["tokens"] += int(tokens or 0)
        bucket["cost_cents"] += int(cost or 0)
    return usage


def _provider_entry(provider: str, db_row: dict[str, int], gw_row: dict[str, Any]) -> dict[str, Any]:
    lat_series = _float_list(gw_row.get("latency_series"))
    err_series = _float_list(gw_row.get("error_series"))
    avg_lat = _metric_num(gw_row.get("avg_latency_ms"), sum(lat_series) / len(lat_series) if lat_series else 0.0)
    err_rate = _metric_num(gw_row.get("error_rate"), sum(err_series) / len(err_series) if err_series else 0.0)
    return {
        "provider": provider,
        "requests": db_row.get("requests", int(_metric_num(gw_row.get("requests"), 0.0))),
        "tokens": db_row.get("tokens", int(_metric_num(gw_row.get("tokens"), 0.0))),
        "cost_cents": db_row.get("cost_cents", int(_metric_num(gw_row.get("cost_cents"), 0.0))),
        "avg_latency_ms": round(avg_lat, 2),
        "error_rate": round(err_rate, 4),
        "latency_series": lat_series,
        "error_series": err_series,
    }


@router.get("/provider-metrics", response_model=DynamicDictOut,
            summary="Aggregate per-provider usage, latency, and error metrics")
def provider_metrics(project_id: str | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return per-provider DB usage merged with best-effort gateway latency and error sparklines."""
    usage = _db_provider_usage(db, project_id)
    gw_map, reachable = _fetch_gateway_metrics()
    items = [_provider_entry(prov, usage.get(prov, {}), gw_map.get(prov, {}))
             for prov in sorted(set(usage) | set(gw_map))]
    totals = {k: sum(item[k] for item in items) for k in ("requests", "tokens", "cost_cents")}
    return {"providers": items, "gateway_reachable": reachable, "totals": totals,
            "generated_at": utcnow().isoformat()}


@router.get("/workflows", response_model=list[DynamicDictOut],
            summary="List built-in, workspace, and custom workflows")
def list_workflows(project_id: str | None = None, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    return workflows.list_workflows(db, project_id)


@router.post("/workflows", response_model=DynamicDictOut,
             summary="Create or update a custom workflow playbook")
def save_workflow(body: WorkflowSaveIn, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    wf_id = (body.id or body.workflow_id or body.name).strip()
    return workflows.save_workflow(
        db, body.project_id, workflow_id=wf_id, name=body.name, description=body.description,
        slash_command=body.slash_command, steps=body.steps, prompt_template=body.prompt_template,
        mode=body.mode, actor=_actor(request),
    )


@router.delete("/workflows/{workflow_id}", response_model=WorkflowDeleteOut,
               summary="Delete a custom workflow playbook")
def delete_workflow(workflow_id: str, request: Request, project_id: str | None = None,
                    db: Session = Depends(get_db)) -> dict[str, Any]:
    deleted = workflows.delete_workflow(db, project_id, workflow_id, actor=_actor(request))
    return {"deleted": deleted, "workflow_id": workflow_id}


def _run_workflow(workflow_id: str, body: WorkflowRunIn) -> dict[str, Any]:
    with session_scope() as db:
        wf = workflows.get_workflow(db, body.project_id, workflow_id)
        user_input = body.input.strip() or str(wf.get("name") or workflow_id)
        mode = body.mode or str(wf.get("mode") or "agent")
        return chat.reply(
            db, body.project_id, user_input, provider=body.provider, model=body.model,
            mode=mode, reasoning_effort=body.reasoning_effort, temperature=body.temperature,
            max_tokens=body.max_tokens, workflow_id=wf["id"],
        )


@router.post("/workflows/{workflow_id}/run", response_model=DynamicDictOut,
             summary="Expand and execute a workflow through orchestrator chat")
async def run_workflow(workflow_id: str, body: WorkflowRunIn = Body(default_factory=WorkflowRunIn)) -> dict[str, Any]:
    return await asyncio.to_thread(_run_workflow, workflow_id, body)


@router.get("/chat", response_model=list[DynamicDictOut], summary="Get orchestrator chat history")
def chat_history(project_id: str | None = None, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    return chat.history(db, project_id)


def _chat(body: ChatIn) -> dict[str, Any]:
    with session_scope() as db:
        return chat.reply(
            db, body.project_id, body.message, provider=body.provider, model=body.model,
            mode=body.mode, reasoning_effort=body.reasoning_effort, temperature=body.temperature,
            max_tokens=body.max_tokens, workflow_id=body.workflow_id, thread_id=body.thread_id,
            mentions=body.mentions, attachments=body.attachments, ai_settings=body.ai_settings,
        )


@router.post("/chat", response_model=DynamicDictOut, summary="Send a message to the orchestrator chat")
async def chat_send(body: ChatIn) -> dict[str, Any]:
    return await asyncio.to_thread(_chat, body)


def _team_roundtable(body: roundtable.TeamRoundtableIn) -> dict[str, Any]:
    with session_scope() as db:
        return roundtable.run_roundtable(
            db, body.project_id, body.topic, roles=body.roles,
            provider=body.provider, model=body.model, max_turns=body.max_turns,
        )


@router.post("/team-roundtable", response_model=DynamicDictOut,
             summary="Run a live multi-agent roundtable persisted to a group thread")
async def team_roundtable(body: roundtable.TeamRoundtableIn) -> dict[str, Any]:
    """Execute sequential role turns in a group thread and emit live SSE thread events."""
    return await asyncio.to_thread(_team_roundtable, body)


@router.get("/integrations", response_model=DynamicDictOut,
            summary="Get live readiness status for providers, MCP, Chrome CDP and Antigravity")
def integrations(project_id: str | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return provider catalog, MCP snippet without secrets, Chrome CDP and Antigravity status."""
    return roundtable.integrations_status(db, project_id)


class CopilotDevicePollIn(BaseModel):
    """Request body for polling GitHub OAuth Device Flow."""

    device_code: str = Field(min_length=1, max_length=256)


@router.get("/auth-hub", response_model=DynamicDictOut,
            summary="Get sanctioned provider auth methods, credential status and local CLI detection")
def get_auth_hub(project_id: str | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return sanctioned connection flows for Copilot, Gemini, Kiro, Nemotron and local models."""
    return auth_hub.auth_hub_status(db, project_id)


@router.post("/auth-hub/copilot/device-code", response_model=DynamicDictOut,
             summary="Initiate official GitHub OAuth Device Flow for Copilot")
def start_copilot_device_flow() -> dict[str, Any]:
    """Start GitHub Device Flow using operator-supplied LOOM_GITHUB_OAUTH_CLIENT_ID."""
    return auth_hub.start_github_device_flow()


@router.post("/auth-hub/copilot/poll", response_model=DynamicDictOut,
             summary="Poll official GitHub OAuth Device Flow status")
def poll_copilot_device_flow(body: CopilotDevicePollIn) -> dict[str, Any]:
    """Check whether the operator approved the GitHub Device Flow without echoing raw secrets."""
    return auth_hub.poll_github_device_token(body.device_code)


@router.get("/decisions", response_model=list[DynamicDictOut], summary="List recent orchestrator decisions")
def decisions(
    project_id: str | None = None, limit: int = 30, db: Session = Depends(get_db)
) -> list[dict[str, Any]]:
    query = select(Decision).order_by(Decision.created_at.desc()).limit(min(limit, 200))
    if project_id:
        query = query.where(Decision.project_id == project_id)
    return [decision_json(d) for d in db.scalars(query)]


@router.post("/cycle", response_model=CycleOut, summary="Queue an immediate orchestrator cycle")
def run_cycle() -> dict[str, bool]:
    for name in ("watchdog", "mission_planner", "dispatcher", "mission_monitor"):
        engine.run_now(name)
    return {"queued": True}


@router.post("/dispatch", response_model=DispatchOut,
             summary="Run watchdog sweep and immediate task dispatch, returning summary and live capacity")
def dispatch_now(
    body: DispatchIn | None = Body(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Run watchdog.sweep and dispatcher.dispatch_all immediately and report capacity."""
    watchdog_summary = watchdog.sweep(db)
    dispatch_summary = dispatcher.dispatch_all(db)
    runs_started, ide_assigned, sandbox_started, blocked = _parse_dispatch_counts(dispatch_summary)
    return {
        "watchdog": watchdog_summary,
        "dispatch": dispatch_summary,
        "runs_started": runs_started,
        "ide_assigned": ide_assigned,
        "sandbox_started": sandbox_started,
        "blocked_reason": blocked,
        "project_id": body.project_id if body is not None else None,
        "capacity": capacity.snapshot(db),
        "dispatched_at": utcnow().isoformat(),
    }


@router.post("/loop/start", response_model=DynamicDictOut,
             summary="Start a 10-phase autonomous loop for a project")
def loop_start(body: LoopStartIn, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    cfg = loop_engine.LoopConfig(
        max_iterations=body.max_iterations, no_progress_limit=body.no_progress_limit,
        failure_limit=body.failure_limit, actor=_actor(request),
    )
    return loop_engine.start_loop(
        db, body.project_id, goal=body.goal, mode=body.autonomy_mode, config=cfg, loop_id=body.loop_id,
    )


@router.post("/loop/step", response_model=DynamicDictOut,
             summary="Advance the autonomous loop by one phase")
def loop_step(body: LoopStepIn, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    return loop_engine.step(
        db, body.project_id, loop_id=body.loop_id, operator_action=body.operator_action,
        config=loop_engine.LoopConfig(actor=_actor(request)),
    )


@router.post("/loop/run", response_model=DynamicDictOut,
             summary="Run the autonomous loop until paused, completed, or escalated")
def loop_run(body: LoopStepIn, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    return loop_engine.run(
        db, body.project_id, loop_id=body.loop_id, operator_action=body.operator_action,
        config=loop_engine.LoopConfig(actor=_actor(request)),
    )


@router.get("/loop/status", response_model=DynamicDictOut,
            summary="Get autonomous loop status and checkpoints for a project")
def loop_status(project_id: str, loop_id: str | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    return loop_engine.get_status(db, project_id, loop_id=loop_id)


@router.put("/loop/mode", response_model=DynamicDictOut,
            summary="Set the autonomy mode for a project")
def loop_set_mode(body: AutonomyModeIn, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    return loop_engine.set_autonomy_mode(db, body.project_id, body.autonomy_mode, actor=_actor(request))
