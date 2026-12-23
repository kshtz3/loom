"""Operator chat with the AIDE Orchestrator, grounded in live Loom and AIDE state."""
from collections import Counter
import logging
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from lib.exceptions import LoomError
from lib.timeutil import iso, new_id, utcnow
from models.agent import Agent, AgentRole
from models.comms import AgentGroupThread, AgentMessage, AgentThreadMessage, ChatMessage, Event
from models.mcp_api_key import McpApiKey
from models.project import Project
from models.work import Mission, Task
from orchestrator import capacity, dispatcher, llm, policy
from services import events, messages as inbox_messages, proof_ledger, settings_store

logger = logging.getLogger(__name__)
HISTORY = 12
IDENTITY_NAME = "AIDE Orchestrator"
_IDENTITY_HEADER = (
    "You are the AIDE Orchestrator (honoring legacy Loom Orchestrator references, policies, and tools). "
    "Coordinate specialists, sandboxes, MCP agents, verification gates, and proof ledger freshness accurately."
)
_COMMAND_HINT = (
    "AIDE Orchestrator commands and MCP integration:\n"
    "- /swarm: inspect live Swarm Roster, capacity, and coordinate multi-agent execution.\n"
    "- /brd, /srs, /svs: advance or draft Spec-Driven Pipeline artifacts (BRD -> SRS -> SVS).\n"
    "- /verify: summarize or trigger 4-gate verification (Critic, Challenger, Auditor, Success Auditor).\n"
    "- @architect, @backend, @frontend, @challenger, @auditor: route directives to that SDLC role.\n"
    "- Operational requests (assign, dispatch, start self development, check status) update group threads, "
    "queue typed agent messages, and trigger dispatch when requested."
)
_OPERATIONAL_RE = re.compile(
    r"(^|\s)/(swarm|brd|srs|svs|verify)\b"
    r"|@(architect|backend|frontend|challenger|auditor)\b"
    r"|\b(assign|dispatch|start\s+self[- ]development|start\s+development|check\s+status|antigravity)\b",
    re.IGNORECASE,
)
_DISPATCH_RE = re.compile(
    r"\b(dispatch|start\s+self[- ]development|start\s+swarm)\b",
    re.IGNORECASE,
)
_MENTION_TAGS = ("architect", "backend", "frontend", "challenger", "auditor", "antigravity")


def _active_tasks_by_agent(db: Session, project_id: str | None) -> dict[str, Task]:
    query = select(Task).where(Task.status.in_(("claimed", "running", "in_review")))
    if project_id:
        query = query.where(Task.project_id == project_id)
    return {t.assigned_agent_id: t for t in db.scalars(query) if t.assigned_agent_id}


def _agent_brief(db: Session, project_id: str | None) -> list[str]:
    lines: list[str] = []
    role_names = [r.name for r in db.scalars(select(AgentRole).order_by(AgentRole.name))]
    lines.append(f"SDLC Roles ({len(role_names)}): {', '.join(role_names) if role_names else 'none'}")
    agent_query = select(Agent).where(Agent.retired_at.is_(None)).order_by(Agent.display_name)
    if project_id:
        agent_query = agent_query.where((Agent.project_id == project_id) | (Agent.project_id.is_(None)))
    agents_list = list(db.scalars(agent_query))
    active_by_agent = _active_tasks_by_agent(db, project_id)
    lines.append(f"Registered Agents ({len(agents_list)}):")
    for a in agents_list[:20]:
        task = active_by_agent.get(a.id)
        active_label = f"{task.id}:{task.title[:48]}" if task else "none"
        lines.append(
            f"  agent {a.id} ({a.display_name}): runtime={a.runtime} role={a.role_id or 'unassigned'} "
            f"state={a.state} last_heartbeat={iso(a.last_heartbeat) or 'never'} "
            f"active_task={active_label} accepting_work={a.accepting_work} concurrency={a.max_concurrency}"
        )
    mcp_keys = [k for k in db.scalars(select(McpApiKey)) if k.revoked_at is None]
    if mcp_keys:
        names = ", ".join(f"{k.name} (projects={k.project_ids or ['*']})" for k in mcp_keys[:8])
        lines.append(f"MCP Keys: present (count={len(mcp_keys)}): {names}")
    else:
        lines.append("MCP Keys: none")
    return lines


def _comms_brief(db: Session, project_id: str | None) -> list[str]:
    lines: list[str] = []
    msg_query = select(AgentMessage).order_by(AgentMessage.created_at.desc()).limit(8)
    if project_id:
        msg_query = msg_query.where(AgentMessage.project_id == project_id)
    handoffs = list(db.scalars(msg_query))
    if handoffs:
        lines.append(f"Recent AI-to-AI Handoffs ({len(handoffs)}):")
        for h in handoffs:
            summary = str((h.payload or {}).get("summary") or (h.payload or {}).get("message") or h.payload or "")[:120]
            lines.append(
                f"  handoff {h.sender_agent_id} -> {h.recipient_agent_id or 'swarm'} "
                f"[{h.message_type}/{h.status}]: {summary}"
            )
    thread_query = select(AgentGroupThread).order_by(AgentGroupThread.updated_at.desc()).limit(5)
    if project_id:
        thread_query = thread_query.where(AgentGroupThread.project_id == project_id)
    threads = list(db.scalars(thread_query))
    if threads:
        lines.append(f"Recent Group Threads ({len(threads)}):")
        for th in threads:
            last_msg = db.scalar(
                select(AgentThreadMessage)
                .where(AgentThreadMessage.thread_id == th.id)
                .order_by(AgentThreadMessage.seq.desc())
                .limit(1)
            )
            snippet = (last_msg.content[:100] if last_msg else "").replace("\n", " ")
            lines.append(
                f"  thread {th.id} [{th.topic}/{th.status}] {th.title[:60]} "
                f"participants={len(th.participants_json or [])} latest='{snippet}'"
            )
    return lines


def _proof_ledger_brief(db: Session, project_id: str | None) -> list[str]:
    if not project_id:
        return []
    try:
        ledger = proof_ledger.list_ledger(db, project_id)
    except LoomError:
        return []
    stale = [e for e in ledger.get("entries", []) if e.get("status") == "stale"]
    if not stale:
        return [f"Proof Ledger: verified={ledger.get('verified_count', 0)} stale=0"]
    items = ", ".join(str(e.get("entry_id")) for e in stale[:6])
    return [f"Stale Proof Ledger Warnings ({len(stale)}): {items}"]


def state_brief(db: Session, project_id: str | None) -> str:
    snap = capacity.snapshot(db)
    exec_mode = (
        "sandbox_and_ide (legacy host CLI runners disabled; headless_capacity=0 is normal when sandbox_free > 0)"
        if not snap.get("legacy_host_runner_enabled")
        else "legacy_host_runner_enabled"
    )
    lines = [
        f"Identity: {IDENTITY_NAME} (legacy Loom compatible)",
        f"Execution Mode: {exec_mode}",
        (
            f"Sandbox Capacity: free={snap.get('sandbox_free', 0)} "
            f"in_use={snap.get('sandbox_in_use', 0)} ide_ready={snap.get('ide_capacity', 0)} "
            f"total_capacity={snap.get('total_capacity', 0)} limiting_factor={snap.get('limiting_factor')}"
        ),
        f"Capacity: {snap}",
    ]
    lines.extend(_agent_brief(db, project_id))
    lines.extend(_proof_ledger_brief(db, project_id))
    lines.extend(_comms_brief(db, project_id))
    for project in db.scalars(select(Project)):
        if project_id and project.id != project_id:
            continue
        counts = Counter(t.status for t in db.scalars(select(Task).where(Task.project_id == project.id)))
        lines.append(f"Project {project.name} ({project.id}): autonomous={project.autonomous} "
                     f"status={project.status} tasks={dict(counts)}")
        for mission in db.scalars(select(Mission).where(Mission.project_id == project.id)
                                  .order_by(Mission.created_at.desc()).limit(3)):
            lines.append(f"  mission {mission.id} [{mission.status}]: {mission.goal[:160]}")
        for task in db.scalars(select(Task).where(Task.project_id == project.id,
                                                  Task.status.in_(("failed", "blocked"))).limit(5)):
            lines.append(f"  needs attention: {task.title} [{task.status}] {task.review_notes[:160]}")
    for ev in db.scalars(select(Event).order_by(Event.id.desc()).limit(8)):
        lines.append(f"event {iso(ev.ts)} {ev.kind}: {ev.summary[:140]}")
    return "\n".join(lines)


def _match_recipient(agents_list: list[Agent], sender: Agent, lower: str) -> tuple[Agent | None, list[str]]:
    mentions = [tag for tag in _MENTION_TAGS if tag in lower]
    recipient = None
    for tag in mentions:
        match = next(
            (a for a in agents_list if tag in a.id.lower() or (a.role_id and tag in a.role_id.lower())),
            None,
        )
        if match is not None and match.id != sender.id:
            recipient = match
            break
    return recipient, mentions


def _create_thread_record(
    db: Session,
    *,
    project_id: str,
    message: str,
    mentions: list[str],
    participants: list[str],
    dispatch_summary: str | None,
) -> str:
    topic = "swarm" if "/swarm" in message.lower() else ("dispatch" if dispatch_summary else "directive")
    now = utcnow()
    thread_id = new_id("thr")
    next_seq = 3 if dispatch_summary else 2
    thread = AgentGroupThread(
        id=thread_id,
        project_id=project_id,
        title=message.strip()[:120] or "AIDE Orchestrator Directive",
        topic=topic,
        status="open",
        participants_json=participants,
        created_by="orchestrator",
        next_seq=next_seq,
        created_at=now,
        updated_at=now,
    )
    db.add(thread)
    db.flush()
    db.add(AgentThreadMessage(
        id=new_id("tmsg"),
        thread_id=thread_id,
        project_id=project_id,
        seq=1,
        sender_kind="user",
        sender_label="operator",
        message_type="directive",
        mentions_json=mentions,
        content=message[:2000],
        metadata_json={"source": "chat"},
        created_at=now,
    ))
    if dispatch_summary:
        db.add(AgentThreadMessage(
            id=new_id("tmsg"),
            thread_id=thread_id,
            project_id=project_id,
            seq=2,
            sender_kind="orchestrator",
            sender_label=IDENTITY_NAME,
            message_type="status",
            mentions_json=mentions,
            content=f"Dispatch triggered: {dispatch_summary}",
            metadata_json={"dispatch": dispatch_summary},
            created_at=now,
        ))
    events.emit(
        db,
        "thread",
        {"project_id": project_id, "thread_id": thread_id, "topic": topic, "mentions": mentions},
        event_type="thread.updated",
        project_id=project_id,
    )
    return thread_id


def _record_directive_handoff(
    db: Session,
    project_id: str | None,
    message: str,
    *,
    dispatch_summary: str | None = None,
) -> dict[str, str | None]:
    """Forward operator directives to orchestrator inbox, handoff board, and group threads."""
    agent_query = select(Agent).where(Agent.retired_at.is_(None))
    if project_id:
        agent_query = agent_query.where((Agent.project_id == project_id) | (Agent.project_id.is_(None)))
    agents_list = list(db.scalars(agent_query))
    orchestrator = next((a for a in agents_list if a.id == "antigravity-orchestrator"), None)
    if orchestrator is not None:
        inbox_messages.post(
            db,
            recipient=orchestrator.id,
            body=message[:2000],
            kind="directive",
            sender="supervisor",
            project_id=project_id,
        )
    out: dict[str, str | None] = {"agent_message_id": None, "thread_id": None}
    if not project_id or db.get(Project, project_id) is None:
        return out
    lower = message.lower()
    if not _OPERATIONAL_RE.search(lower):
        return out
    mentions = [tag for tag in _MENTION_TAGS if tag in lower]
    participants: list[str] = ["operator", IDENTITY_NAME]
    if agents_list:
        sender = orchestrator or next((a for a in agents_list if "orchestrator" in a.id), agents_list[0])
        recipient, mentions = _match_recipient(agents_list, sender, lower)
        participants.append(sender.id)
        if recipient is not None:
            participants.append(recipient.id)
        msg_id = new_id("amsg")
        db.add(AgentMessage(
            id=msg_id,
            project_id=project_id,
            sender_agent_id=sender.id,
            recipient_agent_id=recipient.id if recipient else None,
            message_type="handoff",
            payload={"target_agent_id": recipient.id if recipient else "swarm", "summary": message[:500]},
            status="queued",
        ))
        out["agent_message_id"] = msg_id
        events.emit(
            db,
            "agent_message",
            {
                "id": msg_id,
                "project_id": project_id,
                "sender_agent_id": sender.id,
                "recipient_agent_id": recipient.id if recipient else None,
                "message_type": "handoff",
            },
            event_type="agent_message.new",
            project_id=project_id,
        )
    out["thread_id"] = _create_thread_record(
        db,
        project_id=project_id,
        message=message,
        mentions=mentions,
        participants=list(dict.fromkeys(participants)),
        dispatch_summary=dispatch_summary,
    )
    return out


def _maybe_dispatch(db: Session, message: str) -> str | None:
    if not _DISPATCH_RE.search(message):
        return None
    try:
        return dispatcher.dispatch_all(db)
    except Exception:
        logger.warning("dispatch requested from chat failed", exc_info=True)
        return "dispatch_failed"


def history(db: Session, project_id: str | None, limit: int = 50) -> list[dict]:
    query = select(ChatMessage).order_by(ChatMessage.id.desc()).limit(limit)
    query = query.where(ChatMessage.project_id == project_id) if project_id else query.where(
        ChatMessage.project_id.is_(None))
    rows = list(db.scalars(query))[::-1]
    return [{"id": r.id, "role": r.role, "content": r.content, "created_at": iso(r.created_at)} for r in rows]


def reply(db: Session, project_id: str | None, message: str) -> dict[str, Any]:
    model = str(settings_store.get(db, "orchestrator_model"))
    timeout = int(settings_store.get(db, "inference_timeout_seconds"))
    prior = history(db, project_id, HISTORY)
    dispatch_summary = _maybe_dispatch(db, message)
    db.add(ChatMessage(project_id=project_id, role="user", content=message))
    recorded = _record_directive_handoff(db, project_id, message, dispatch_summary=dispatch_summary)
    events.emit(
        db,
        "chat",
        {"project_id": project_id, "role": "user", "identity": IDENTITY_NAME},
        event_type="chat.user",
        project_id=project_id,
    )
    db.commit()
    dispatch_line = f"\nDISPATCH RESULT: {dispatch_summary}" if dispatch_summary else ""
    system = (
        f"{_IDENTITY_HEADER}\n\n{policy.POLICY}\n\n{_COMMAND_HINT}\n\n"
        f"You are chatting with the human operator. Answer strictly from LIVE STATE below "
        f"(always trust LIVE STATE over older chat messages if capacity, agents, or handoffs changed); "
        f"say so when you do not know.\n\nLIVE STATE:\n{state_brief(db, project_id)}{dispatch_line}"
    )
    msgs = [{"role": "system", "content": system}]
    msgs += [{"role": m["role"], "content": m["content"]} for m in prior]
    msgs.append({"role": "user", "content": message})
    result = llm.chat(model, msgs, timeout=timeout, temperature=0.4, project_id=project_id)
    db.add(ChatMessage(project_id=project_id, role="assistant", content=result.content))
    events.emit(
        db,
        "chat",
        {"project_id": project_id, "role": "assistant", "identity": IDENTITY_NAME},
        event_type="chat.assistant",
        project_id=project_id,
    )
    db.commit()
    payload: dict[str, Any] = {
        "reply": result.content,
        "model": result.model,
        "latency_ms": result.latency_ms,
        "identity": IDENTITY_NAME,
    }
    if dispatch_summary is not None:
        payload["dispatched"] = dispatch_summary
    if recorded.get("thread_id"):
        payload["thread_id"] = recorded["thread_id"]
    if recorded.get("agent_message_id"):
        payload["agent_message_id"] = recorded["agent_message_id"]
    return payload