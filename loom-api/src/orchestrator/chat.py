"""Operator chat with the Orchestrator, grounded in live Loom state."""
from collections import Counter

from sqlalchemy import select
from sqlalchemy.orm import Session

from lib.timeutil import iso
from models.comms import ChatMessage, Event
from models.project import Project
from models.work import Mission, Task
from orchestrator import capacity, llm, policy
from services import settings_store

HISTORY = 12


def state_brief(db: Session, project_id: str | None) -> str:
    lines = [f"Capacity: {capacity.snapshot(db)}"]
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
    system = (f"{policy.POLICY}\n\nYou are chatting with the human operator. Answer from the live state "
              f"below; say so when you do not know.\n\nLIVE STATE:\n{state_brief(db, project_id)}")
    msgs = [{"role": "system", "content": system}]
    msgs += [{"role": m["role"], "content": m["content"]} for m in prior]
    msgs.append({"role": "user", "content": message})
    db.add(ChatMessage(project_id=project_id, role="user", content=message))
    db.commit()
    result = llm.chat(model, msgs, timeout=timeout, temperature=0.4, project_id=project_id)
    db.add(ChatMessage(project_id=project_id, role="assistant", content=result.content))
    db.commit()
    return {"reply": result.content, "model": result.model, "latency_ms": result.latency_ms}