"""JSON views of ORM rows for the API and the console."""
from typing import Any

from lib.timeutil import iso
from models.agent import Agent
from models.comms import Decision, Message
from models.project import Project
from models.run import Run
from models.system import Job
from models.work import Mission, Task


_AUTONOMY_LABELS = {
    "supervised": "supervised_autonomous",
    "autonomous": "autonomous_within_policy",
}


def project_json(row: Project, agent_ids: list[str]) -> dict[str, Any]:
    return {
        "id": row.id, "name": row.name, "description": row.description,
        "root_path": row.root_path, "mount_path": row.mount_path, "status": row.status,
        "autonomous": row.autonomous,
        "autonomy_mode": _AUTONOMY_LABELS.get(row.autonomy_mode, row.autonomy_mode),
        "separation_of_duties": row.separation_of_duties,
        "max_task_attempts": row.max_task_attempts,
          "quality_rules": row.quality_rules or [],
        "context_files": row.context_files or [], "agent_ids": agent_ids,
        "worktree_root": row.worktree_root, "network_name": row.network_name,
        "knowledge_partition": row.knowledge_partition, "env_vars": row.env_vars or {},
        "board": row.board or {}, "budget_cents": row.budget_cents,
        "daily_spend_cap_cents": getattr(row, "daily_spend_cap_cents", None),
        "budget_spent_cents": row.budget_spent_cents, "archived_at": iso(row.archived_at),
        "created_at": iso(row.created_at), "updated_at": iso(row.updated_at),
    }


def agent_json(row: Agent, active: int = 0) -> dict[str, Any]:
    return {
        "id": row.id, "display_name": row.display_name, "runtime": row.runtime,
        "ide": row.ide, "model": row.model, "capabilities": row.capabilities or [],
        "home_project_id": row.home_project_id, "max_concurrency": row.max_concurrency,
        "accepting_work": row.accepting_work, "state": row.state,
        "state_reason": row.state_reason, "active": active,
        "project_id": row.project_id, "role_id": row.role_id,
        "credential_pool_id": row.credential_pool_id, "model_preset": row.model_preset,
        "skills": row.skills or [], "budget_cents": row.budget_cents,
        "max_children": row.max_children, "retired_at": iso(row.retired_at),
        "last_heartbeat": iso(row.last_heartbeat), "last_activity": iso(row.last_activity),
    }


def task_json(row: Task) -> dict[str, Any]:
    return {
        "id": row.id, "project_id": row.project_id, "mission_id": row.mission_id,
        "parent_id": row.parent_id, "title": row.title, "description": row.description,
        "acceptance": row.acceptance or [], "component": row.component,
        "touches": row.touches or [], "depends_on": row.depends_on or [],
        "priority": row.priority, "status": row.status,
        "assigned_agent_id": row.assigned_agent_id, "assigned_agent_name": row.assigned_agent_name,
        "attempts": row.attempts, "max_attempts": row.max_attempts, "result": row.result,
        "review_verdict": row.review_verdict, "review_notes": row.review_notes,
        "created_by": row.created_by, "created_at": iso(row.created_at),
        "updated_at": iso(row.updated_at),
    }


def run_json(row: Run, include_prompt: bool = False) -> dict[str, Any]:
    data = {
        "id": row.id, "task_id": row.task_id, "project_id": row.project_id, "kind": row.kind,
        "agent_id": row.agent_id, "status": row.status, "cwd": row.cwd,
        "runner_id": row.runner_id, "lease_until": iso(row.lease_until),
        "started_at": iso(row.started_at), "finished_at": iso(row.finished_at),
        "exit_code": row.exit_code, "finish_reason": row.finish_reason,
        "result_text": row.result_text, "usage": row.usage or {}, "error": row.error,
        "created_at": iso(row.created_at),
    }
    if include_prompt:
        data["prompt"] = row.prompt
    return data


def mission_json(row: Mission) -> dict[str, Any]:
    return {
        "id": row.id, "project_id": row.project_id, "goal": row.goal, "status": row.status,
        "plan": row.plan or {}, "summary": row.summary, "error": row.error,
        "replans": row.replans, "created_at": iso(row.created_at), "updated_at": iso(row.updated_at),
    }


def message_json(row: Message) -> dict[str, Any]:
    return {
        "id": row.id, "project_id": row.project_id, "task_id": row.task_id,
        "sender": row.sender, "recipient": row.recipient, "kind": row.kind, "body": row.body,
        "status": row.status, "created_at": iso(row.created_at),
        "delivered_at": iso(row.delivered_at), "acked_at": iso(row.acked_at),
    }


def job_json(row: Job) -> dict[str, Any]:
    return {
        "name": row.name, "description": row.description,
        "interval_seconds": row.interval_seconds, "enabled": row.enabled, "paused": row.paused,
        "next_run_at": iso(row.next_run_at), "last_run_at": iso(row.last_run_at),
        "last_duration_ms": row.last_duration_ms, "last_outcome": row.last_outcome,
        "last_detail": row.last_detail, "failure_count": row.failure_count,
        "run_count": row.run_count, "running": row.running_since is not None,
    }


def decision_json(row: Decision) -> dict[str, Any]:
    return {
        "id": row.id, "project_id": row.project_id, "kind": row.kind, "model": row.model,
        "latency_ms": row.latency_ms, "summary": row.summary, "output": row.output or {},
        "accepted": row.accepted or [], "rejected": row.rejected or [], "error": row.error,
        "created_at": iso(row.created_at),
    }
