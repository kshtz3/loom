"""Operator chat with the Orchestrator, grounded in live Loom state."""
from collections import Counter
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from lib.timeutil import iso, new_id
from models.agent import Agent, AgentRole
from models.comms import AgentMessage, ChatMessage, Event
from models.mcp_api_key import McpApiKey
from models.project import Project
from models.work import Mission, Task
from orchestrator import capacity, llm, policy
from services import messages as inbox_messages, settings_store

HISTORY = 12
_COMMAND_HINT = (
    "Supervisor Chat commands and MCP integration:\n"
    "- /swarm: inspect live Swarm Roster, capacity, and coordinate multi-agent execution.\n"
    "- /brd, /srs, /svs: advance or draft Spec-Driven Pipeline artifacts (BRD -> SRS -> SVS).\n"
    "- /verify: summarize or trigger 4-gate verification (Critic, Challenger, Auditor, Success Auditor).\n"
    "- @architect, @backend, @frontend, @challenger, @auditor: route directives to that SDLC role.\n"
    "- External agents (including Antigravity) connect via Streamable HTTP loom-mcp using scoped MCP keys, "
    "register in the Swarm Roster, and exchange typed handoffs on the AI-to-AI Handoff Message Board."
)


def _agent_brief(db: Session, project_id: str | None) -> list[str]:
    lines: list[str] = []
    role_names = [r.name for r in db.scalars(select(AgentRole).order_by(AgentRole.name))]
    lines.append(f"SDLC Roles ({len(role_names)}): {', '.join(role_names) if role_names else 'none'}")
    agent_query = select(Agent).where(Agent.retired_at.is_(None)).order_by(Agent.display_name)
    if project_id:
        agent_query = agent_query.where((Agent.project_id == project_id) | (Agent.project_id.is_(None)))
    agents_list = list(db.scalars(agent_query))
    lines.append(f"Registered Agents ({len(agents_list)}):")
    for a in agents_list[:15]:
        lines.append(
            f"  agent {a.id} ({a.display_name}): runtime={a.runtime} role={a.role_id or 'unassigned'} "
            f"state={a.state} accepting_work={a.accepting_work} concurrency={a.max_concurrency}"
        )
    mcp_keys = [k for k in db.scalars(select(McpApiKey)) if k.revoked_at is None]
    if mcp_keys:
        lines.append("Connected MCP Keys: " + ", ".join(f"{k.name} (projects={k.project_ids or ['*']})" for k in mcp_keys[:8]))
    msg_query = select(AgentMessage).order_by(AgentMessage.created_at.desc()).limit(8)
    if project_id:
        msg_query = msg_query.where(AgentMessage.project_id == project_id)
    handoffs = list(db.scalars(msg_query))
    if handoffs:
        lines.append(f"Recent AI-to-AI Handoffs ({len(handoffs)}):")
        for h in handoffs:
            summary = str((h.payload or {}).get("summary") or (h.payload or {}).get("message") or h.payload or "")[:120]
            lines.append(f"  handoff {h.sender_agent_id} -> {h.recipient_agent_id or 'swarm'} [{h.message_type}/{h.status}]: {summary}")
    return lines


def state_brief(db: Session, project_id: str | None) -> str:
    lines = [f"Capacity: {capacity.snapshot(db)}"]
    lines.extend(_agent_brief(db, project_id))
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


def _record_directive_handoff(db: Session, project_id: str | None, message: str) -> None:
    """Forward dashboard messages to antigravity-orchestrator inbox and record /commands to handoff board."""
    agents_list = list(db.scalars(
        select(Agent).where(Agent.retired_at.is_(None),
                            (Agent.project_id == project_id) | (Agent.project_id.is_(None)) if project_id else True)
    ))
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
    if not project_id or not agents_list:
        return
    lower = message.lower()
    if not (re.search(r"(^|\s)/(swarm|brd|srs|svs|verify)\b", lower) or "@" in lower or "antigravity" in lower):
        return
    sender = orchestrator or next((a for a in agents_list if "orchestrator" in a.id), agents_list[0])
    recipient = None
    for tag in ("architect", "backend", "frontend", "challenger", "auditor", "antigravity"):
        if tag in lower:
            match = next((a for a in agents_list if tag in a.id.lower() or (a.role_id and tag in a.role_id.lower())), None)
            if match is not None and match.id != sender.id:
                recipient = match.id
                break
    db.add(AgentMessage(
        id=new_id("amsg_"),
        project_id=project_id,
        sender_agent_id=sender.id,
        recipient_agent_id=recipient,
        message_type="handoff",
        payload={"target_agent_id": recipient or "swarm", "summary": message[:500]},
        status="queued",
    ))


def history(db: Session, project_id: str | None, limit: int = 50) -> list[dict]:
    query = select(ChatMessage).order_by(ChatMessage.id.desc()).limit(limit)
    query = query.where(ChatMessage.project_id == project_id) if project_id else query.where(
        ChatMessage.project_id.is_(None))
    rows = list(db.scalars(query))[::-1]
    return [{"id": r.id, "role": r.role, "content": r.content, "created_at": iso(r.created_at)} for r in rows]


def reply(db: Session, project_id: str | None, message: str) -> dict:
    model = str(settings_store.get(db, "orchestrator_model"))
    timeout = int(settings_store.get(db, "inference_timeout_seconds"))
    prior = history(db, project_id, HISTORY)
    system = (f"{policy.POLICY}\n\n{_COMMAND_HINT}\n\nYou are chatting with the human operator. Answer strictly "
              f"from LIVE STATE below (always trust LIVE STATE over older chat messages if capacity, agents, or "
              f"handoffs changed); say so when you do not know.\n\nLIVE STATE:\n{state_brief(db, project_id)}")
    msgs = [{"role": "system", "content": system}]
    msgs += [{"role": m["role"], "content": m["content"]} for m in prior]
    msgs.append({"role": "user", "content": message})
    db.add(ChatMessage(project_id=project_id, role="user", content=message))
    _record_directive_handoff(db, project_id, message)
    db.commit()
    result = llm.chat(model, msgs, timeout=timeout, temperature=0.4, project_id=project_id)
    db.add(ChatMessage(project_id=project_id, role="assistant", content=result.content))
    db.commit()
    return {"reply": result.content, "model": result.model, "latency_ms": result.latency_ms}