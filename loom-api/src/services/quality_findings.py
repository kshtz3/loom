"""Quality findings of lint, type check and Sonar runs, kept per project and grouped for the inspector."""
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from lib.timeutil import iso
from models.comms import Event
from services import events

TOOLS = ("lint", "type_check", "sonar_scan")
SEVERITIES = ("blocker", "critical", "major", "minor", "info")
MAX_FINDINGS = 500
LOOKBACK = 200
KIND_PREFIX = "quality."


def _clean(item: dict[str, Any]) -> dict[str, Any]:
    return {"file": str(item["file"])[:500], "line": int(item.get("line") or 0), "severity": item["severity"],
            "rule": str(item.get("rule") or "")[:120], "message": str(item.get("message") or "")[:500]}


def record(db: Session, project_id: str, tool: str, findings: list[dict[str, Any]], actor: str,
           task_id: str | None = None) -> dict[str, Any]:
    """Store the findings of one tool run. The newest run of a tool replaces its earlier findings in the view."""
    cleaned = [_clean(item) for item in findings[:MAX_FINDINGS]]
    counts = {name: sum(1 for item in cleaned if item["severity"] == name) for name in SEVERITIES}
    data = {"tool": tool, "task_id": task_id, "findings": cleaned, "counts": counts, "total": len(cleaned)}
    row = events.record(db, KIND_PREFIX + tool, f"{tool}: {len(cleaned)} finding(s)", actor=actor,
                        project_id=project_id, data=data)
    db.commit()
    return {"tool": tool, "total": len(cleaned), "counts": counts, "recorded_at": iso(row.ts)}


def _latest_by_tool(db: Session, project_id: str) -> dict[str, Event]:
    kinds = [KIND_PREFIX + tool for tool in TOOLS]
    rows = db.scalars(select(Event).where(Event.project_id == project_id, Event.kind.in_(kinds))
                      .order_by(Event.id.desc()).limit(LOOKBACK))
    latest: dict[str, Event] = {}
    for row in rows:
        latest.setdefault(row.kind[len(KIND_PREFIX):], row)
    return latest


def findings(db: Session, project_id: str) -> dict[str, Any]:
    """Latest findings of every tool, grouped by file and by severity."""
    latest = _latest_by_tool(db, project_id)
    by_file: dict[str, list[dict[str, Any]]] = {}
    severity = {name: 0 for name in SEVERITIES}
    for tool, row in latest.items():
        for item in (row.data or {}).get("findings", []):
            by_file.setdefault(item["file"], []).append({**item, "tool": tool})
            severity[item["severity"]] += 1
    files = [{"file": name, "total": len(items), "findings": sorted(items, key=lambda i: (i["line"], i["tool"]))}
             for name, items in sorted(by_file.items())]
    tools = {tool: {"recorded_at": iso(row.ts), "total": (row.data or {}).get("total", 0)}
             for tool, row in latest.items()}
    return {"project_id": project_id, "tools": tools, "by_severity": severity, "files": files,
            "total": sum(severity.values())}
