"""100x Proof Ledger (verify/ledger.tsv + event cache) and 4-tier live topology builder."""
from __future__ import annotations

import csv
import hashlib
import json
import logging
from io import StringIO
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from lib.exceptions import NotFoundError, ValidationFailed
from lib.timeutil import iso, utcnow
from models.agent import Agent
from models.comms import AgentMessage, Event
from models.coordination import Evidence, WorkflowCheckpoint
from models.mcp_api_key import McpApiKey
from models.project import Project
from models.work import Mission, Task
from services import events
from workspace import paths

logger = logging.getLogger(__name__)

LEDGER_REL_PATH = "verify/ledger.tsv"
LEDGER_EVENT_KIND = "proof.ledger_updated"
TSV_HEADER = ("entry_id", "status", "combined_sha256", "file_hashes_json", "verified_at", "note")
TOPOLOGY_TIERS: tuple[str, ...] = ("incoming", "orchestrator", "specialists", "checkers_gates")
FOUR_GATES: tuple[tuple[str, str], ...] = (
    ("critic", "Critic"),
    ("challenger", "Challenger"),
    ("auditor", "Auditor"),
    ("success_auditor", "Success Auditor"),
)


def _require_project(db: Session, project_id: str) -> Project:
    project = db.get(Project, project_id)
    if project is None:
        raise NotFoundError(f"project {project_id} not found")
    return project


def _project_root(project: Project) -> Path | None:
    raw = (project.root_path or "").strip()
    if not raw:
        return None
    root = Path(raw).resolve()
    return root if root.is_dir() else None


def _normalize_rel(raw_path: str) -> str:
    return raw_path.replace("\\", "/").strip().lstrip("./")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65_536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _combined_hash(file_hashes: dict[str, str]) -> str:
    return hashlib.sha256(json.dumps(file_hashes, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def _read_tsv(root: Path) -> dict[str, dict[str, Any]]:
    ledger_file = root / LEDGER_REL_PATH
    if not ledger_file.is_file():
        return {}
    try:
        raw = ledger_file.read_text(encoding="utf-8")
    except OSError:
        return {}
    entries: dict[str, dict[str, Any]] = {}
    for row in csv.DictReader(StringIO(raw), delimiter="\t"):
        entry_id = (row.get("entry_id") or "").strip()
        if not entry_id:
            continue
        try:
            hashes = json.loads(row.get("file_hashes_json") or "{}")
        except ValueError:
            hashes = {}
        hashes = hashes if isinstance(hashes, dict) else {}
        entries[entry_id] = {
            "entry_id": entry_id,
            "status": (row.get("status") or "verified").strip(),
            "combined_sha256": (row.get("combined_sha256") or "").strip(),
            "file_hashes": {str(k): str(v) for k, v in hashes.items()},
            "file_paths": sorted(str(k) for k in hashes),
            "verified_at": (row.get("verified_at") or "").strip() or None,
            "note": (row.get("note") or "").strip(),
        }
    return entries


def _write_tsv(root: Path, entries: dict[str, dict[str, Any]]) -> bool:
    ledger_file = root / LEDGER_REL_PATH
    try:
        ledger_file.parent.mkdir(parents=True, exist_ok=True)
        buf = StringIO()
        writer = csv.writer(buf, delimiter="\t", lineterminator="\n")
        writer.writerow(TSV_HEADER)
        for entry_id in sorted(entries):
            item = entries[entry_id]
            note = (item.get("note") or "").replace("\t", " ").replace("\n", " ")[:500]
            writer.writerow([
                entry_id, item.get("status", "verified"), item.get("combined_sha256", ""),
                json.dumps(item.get("file_hashes", {}), sort_keys=True, separators=(",", ":")),
                item.get("verified_at") or "", note,
            ])
        ledger_file.write_text(buf.getvalue(), encoding="utf-8")
        return True
    except OSError:
        logger.warning("unable to write proof ledger file %s", ledger_file, exc_info=True)
        return False


def _load_db_snapshot(db: Session, project_id: str) -> dict[str, dict[str, Any]]:
    row = db.scalar(
        select(Event)
        .where(Event.project_id == project_id, Event.kind == LEDGER_EVENT_KIND)
        .order_by(Event.id.desc())
        .limit(1)
    )
    if row is None or not isinstance(row.data, dict):
        return {}
    raw_entries = row.data.get("entries")
    if not isinstance(raw_entries, dict):
        return {}
    return {str(k): dict(v) for k, v in raw_entries.items() if isinstance(v, dict)}


def _load_entries(db: Session, project: Project) -> dict[str, dict[str, Any]]:
    merged = _load_db_snapshot(db, project.id)
    root = _project_root(project)
    if root is not None:
        for entry_id, item in _read_tsv(root).items():
            existing = merged.get(entry_id)
            if existing is None or (item.get("verified_at") or "") >= (existing.get("verified_at") or ""):
                merged[entry_id] = item
    return merged


def _check_disk_drift(root: Path | None, entry: dict[str, Any]) -> dict[str, Any]:
    out = dict(entry)
    drifted: list[str] = []
    if root is not None:
        for rel, recorded_sha in (out.get("file_hashes") or {}).items():
            target = (root / rel).resolve()
            if root not in target.parents or not target.is_file() or _sha256_file(target) != recorded_sha:
                drifted.append(rel)
    if drifted:
        out["status"] = "stale"
        out["drifted_files"] = sorted(drifted)
    return out


def list_ledger(db: Session, project_id: str) -> dict[str, Any]:
    """Return all proof ledger entries for a project, flagging any drifted file SHA-256 hashes."""
    project = _require_project(db, project_id)
    root = _project_root(project)
    entries_map = _load_entries(db, project)
    ordered = [_check_disk_drift(root, entries_map[k]) for k in sorted(entries_map)]
    return {
        "project_id": project_id,
        "ledger_path": LEDGER_REL_PATH,
        "entries": ordered,
        "total": len(ordered),
        "verified_count": sum(1 for item in ordered if item.get("status") == "verified"),
        "stale_count": sum(1 for item in ordered if item.get("status") == "stale"),
    }


def verify_entry(
    db: Session, project_id: str, entry_id: str, file_paths: list[str], note: str = ""
) -> dict[str, Any]:
    """Hash files under the project root and record a verified proof ledger entry."""
    clean_id = (entry_id or "").strip()
    if not clean_id:
        raise ValidationFailed("entry_id must be non-empty", field="entry_id")
    if not file_paths:
        raise ValidationFailed("file_paths must contain at least one path", field="file_paths")
    project = _require_project(db, project_id)
    root = _project_root(project)
    if root is None:
        raise NotFoundError(f"project root for {project_id} not found on disk")
    file_hashes: dict[str, str] = {}
    for raw in file_paths:
        rel = paths.safe_relative(root, raw).as_posix()
        target = (root / rel).resolve()
        if not target.is_file():
            raise NotFoundError(f"proof target file not found: {rel}")
        file_hashes[rel] = _sha256_file(target)
    entries = _load_entries(db, project)
    entry: dict[str, Any] = {
        "entry_id": clean_id, "status": "verified", "file_paths": sorted(file_hashes),
        "file_hashes": file_hashes, "combined_sha256": _combined_hash(file_hashes),
        "verified_at": utcnow().isoformat(), "note": (note or "").strip()[:500],
    }
    entries[clean_id] = entry
    disk_written = _write_tsv(root, entries)
    events.record(
        db, LEDGER_EVENT_KIND, f"Proof entry {clean_id} verified ({len(file_hashes)} files)",
        actor="proof_ledger", project_id=project_id,
        data={"entry_id": clean_id, "entries": entries, "disk_written": disk_written},
        stream="file_changed",
    )
    events.emit(
        db, "file_changed",
        {"project_id": project_id, "entry_id": clean_id, "paths": entry["file_paths"], "status": "verified"},
        event_type="proof.verified", project_id=project_id,
    )
    db.commit()
    return {**entry, "project_id": project_id, "ledger_path": LEDGER_REL_PATH, "disk_written": disk_written}


def _path_matches(entry_path: str, changed_paths: list[str]) -> bool:
    return any(entry_path == c or entry_path.startswith(c.rstrip("/") + "/") for c in changed_paths)


def mark_stale_for_paths(db: Session, project_id: str, changed_paths: list[str]) -> int:
    """Mark any proof ledger entries covering `changed_paths` as stale. Returns count changed."""
    project = _require_project(db, project_id)
    normalized = [_normalize_rel(p) for p in changed_paths if _normalize_rel(p)]
    if not normalized:
        return 0
    entries = _load_entries(db, project)
    now_iso = utcnow().isoformat()
    marked = 0
    for item in entries.values():
        if item.get("status") == "stale":
            continue
        matched = [p for p in (item.get("file_paths") or []) if _path_matches(_normalize_rel(p), normalized)]
        if not matched:
            continue
        item["status"] = "stale"
        item["stale_reason"] = f"changed: {', '.join(sorted(matched)[:5])}"
        item["marked_stale_at"] = now_iso
        marked += 1
    if marked == 0:
        return 0
    root = _project_root(project)
    disk_written = _write_tsv(root, entries) if root is not None else False
    events.record(
        db, LEDGER_EVENT_KIND, f"Marked {marked} proof ledger entries stale",
        actor="proof_ledger", project_id=project_id,
        data={"stale_count": marked, "paths": normalized, "entries": entries, "disk_written": disk_written},
        stream="file_changed",
    )
    events.emit(
        db, "file_changed",
        {"project_id": project_id, "paths": normalized, "stale_count": marked, "status": "stale"},
        event_type="proof.stale", project_id=project_id,
    )
    db.commit()
    return marked


def _gate_verdicts(db: Session, project_id: str) -> dict[str, dict[str, Any]]:
    task_ids = list(db.scalars(select(Task.id).where(Task.project_id == project_id)))
    verdicts = {gid: {"status": "pending", "label": lbl, "last_task_id": None} for gid, lbl in FOUR_GATES}
    if not task_ids:
        return verdicts
    rows = db.scalars(
        select(Evidence)
        .where(Evidence.task_id.in_(task_ids), Evidence.acceptance_criterion_id.like("gate:%"))
        .order_by(Evidence.created_at.desc())
    )
    for ev in rows:
        gid = ev.acceptance_criterion_id.removeprefix("gate:")
        if gid in verdicts and verdicts[gid]["status"] == "pending":
            verdicts[gid]["status"] = "pass" if ev.evidence_type == "gate_pass" else "fail"
            verdicts[gid]["last_task_id"] = ev.task_id
    return verdicts


def _node(nid: str, tier: str, label: str, x: int, y: int, data: dict[str, Any]) -> dict[str, Any]:
    return {"id": nid, "tier": tier, "label": label, "position": {"x": x, "y": y}, "data": data}


def _edge(
    eid: str, source: str, target: str, label: str, animated: bool, data: dict[str, Any]
) -> dict[str, Any]:
    return {"id": eid, "source": source, "target": target, "label": label, "animated": animated, "data": data}


def _topology_nodes(
    project: Project,
    agents_list: list[Agent],
    active_by_agent: dict[str, Task],
    gate_verdicts: dict[str, dict[str, Any]],
    ledger: dict[str, Any],
    missions_count: int,
    mcp_count: int,
    loop_state: dict[str, Any],
) -> list[dict[str, Any]]:
    nodes = [
        _node("intake:operator", "incoming", "Operator / Chat", 0, 80, {"kind": "intake", "project_id": project.id}),
        _node("intake:mcp", "incoming", f"MCP Streamable HTTP ({mcp_count} keys)", 0, 220,
              {"kind": "mcp", "active_keys": mcp_count}),
        _node("orchestrator:aide", "orchestrator", "AIDE Orchestrator", 300, 150, {
            "kind": "orchestrator", "active_missions": missions_count,
            "loop_phase": loop_state.get("phase"), "loop_status": loop_state.get("status"),
        }),
    ]
    for idx, agent in enumerate(agents_list):
        task = active_by_agent.get(agent.id)
        nodes.append(_node(f"agent:{agent.id}", "specialists", agent.display_name, 620, idx * 110, {
            "kind": "specialist", "agent_id": agent.id, "role_id": agent.role_id,
            "runtime": agent.runtime, "state": agent.state,
            "active_task_id": task.id if task else None, "active_task_title": task.title if task else None,
            "last_heartbeat": iso(agent.last_heartbeat),
        }))
    for idx, (gid, label) in enumerate(FOUR_GATES):
        info = gate_verdicts[gid]
        nodes.append(_node(f"gate:{gid}", "checkers_gates", label, 960, idx * 100, {
            "kind": "gate", "gate": gid, "status": info["status"], "last_task_id": info["last_task_id"],
        }))
    nodes.append(_node("gate:proof_ledger", "checkers_gates", "Proof Ledger", 960, len(FOUR_GATES) * 100, {
        "kind": "proof_ledger", "verified_count": ledger["verified_count"], "stale_count": ledger["stale_count"],
        "status": "stale" if ledger["stale_count"] > 0 else "verified",
    }))
    return nodes


def _topology_edges(
    agents_list: list[Agent],
    active_by_agent: dict[str, Task],
    handoffs: list[AgentMessage],
    gate_verdicts: dict[str, dict[str, Any]],
    ledger: dict[str, Any],
    missions_count: int,
    mcp_count: int,
) -> list[dict[str, Any]]:
    edges = [
        _edge("e:operator->orch", "intake:operator", "orchestrator:aide", "directives",
              missions_count > 0, {"kind": "intake"}),
        _edge("e:mcp->orch", "intake:mcp", "orchestrator:aide", "mcp", mcp_count > 0, {"kind": "mcp"}),
    ]
    agent_ids = {a.id for a in agents_list}
    for agent in agents_list:
        task = active_by_agent.get(agent.id)
        edges.append(_edge(
            f"e:orch->{agent.id}", "orchestrator:aide", f"agent:{agent.id}",
            task.title[:36] if task else agent.state, task is not None,
            {"kind": "assignment", "task_id": task.id if task else None},
        ))
    for msg in handoffs:
        if msg.sender_agent_id in agent_ids and msg.recipient_agent_id in agent_ids:
            edges.append(_edge(
                f"e:handoff:{msg.id}", f"agent:{msg.sender_agent_id}", f"agent:{msg.recipient_agent_id}",
                msg.message_type, msg.status == "queued", {"kind": "handoff", "status": msg.status},
            ))
    for gid, _ in FOUR_GATES:
        status = gate_verdicts[gid]["status"]
        edges.append(_edge(
            f"e:orch->gate:{gid}", "orchestrator:aide", f"gate:{gid}", status,
            status == "fail", {"kind": "gate_verdict", "status": status},
        ))
    edges.append(_edge(
        "e:auditor->proof", "gate:auditor", "gate:proof_ledger",
        f"{ledger['verified_count']} ok / {ledger['stale_count']} stale",
        ledger["stale_count"] > 0, {"kind": "proof_ledger"},
    ))
    return edges


def build_topology(db: Session, project_id: str) -> dict[str, Any]:
    """Build a 4-tier @xyflow/react topology graph reflecting live tasks, handoffs, and gates."""
    project = _require_project(db, project_id)
    agents_list = list(db.scalars(
        select(Agent)
        .where(Agent.retired_at.is_(None), (Agent.project_id == project_id) | (Agent.project_id.is_(None)))
        .order_by(Agent.display_name)
    ))
    active_tasks = list(db.scalars(
        select(Task).where(Task.project_id == project_id, Task.status.in_(("claimed", "running", "in_review")))
    ))
    active_by_agent = {t.assigned_agent_id: t for t in active_tasks if t.assigned_agent_id}
    handoffs = list(db.scalars(
        select(AgentMessage).where(AgentMessage.project_id == project_id)
        .order_by(AgentMessage.created_at.desc()).limit(12)
    ))
    missions_count = len(list(db.scalars(
        select(Mission.id).where(Mission.project_id == project_id, Mission.status.in_(("planning", "running")))
    )))
    mcp_count = sum(1 for k in db.scalars(select(McpApiKey)) if k.revoked_at is None)
    latest_cp = db.scalar(
        select(WorkflowCheckpoint)
        .where(WorkflowCheckpoint.workflow_type == "loop", WorkflowCheckpoint.workflow_key == f"loop-{project_id}")
        .order_by(WorkflowCheckpoint.id.desc()).limit(1)
    )
    loop_state = dict(latest_cp.state_json or {}) if latest_cp is not None else {}
    gate_verdicts = _gate_verdicts(db, project_id)
    ledger = list_ledger(db, project_id)
    nodes = _topology_nodes(
        project, agents_list, active_by_agent, gate_verdicts, ledger, missions_count, mcp_count, loop_state
    )
    edges = _topology_edges(agents_list, active_by_agent, handoffs, gate_verdicts, ledger, missions_count, mcp_count)
    return {
        "project_id": project_id, "tiers": list(TOPOLOGY_TIERS), "nodes": nodes, "edges": edges,
        "summary": {
            "node_count": len(nodes), "edge_count": len(edges),
            "active_agents": sum(1 for a in agents_list if a.state == "working"),
            "active_tasks": len(active_tasks), "stale_proofs": ledger["stale_count"],
        },
        "generated_at": utcnow().isoformat(),
    }
