"""Synthesize Mission decisions, schema changes, and tradeoffs into Markdown ADRs."""
import re
from typing import Any

from sqlalchemy.orm import Session

from knowledge import store
from lib.exceptions import ValidationFailed

_UNICODE_DASHES = ("\u2014", "\u2013", "\u2012", "\u2015")


def _to_ascii_hyphens(text: str) -> str:
    """Replace Unicode dash characters with plain ASCII hyphens."""
    cleaned = text
    for dash in _UNICODE_DASHES:
        cleaned = cleaned.replace(dash, "-")
    return cleaned


def _clean_items(items: list[str] | None) -> list[str]:
    if not items:
        return []
    cleaned: list[str] = []
    for item in items:
        text = _to_ascii_hyphens(str(item)).strip()
        if text:
            cleaned.append(text)
    return cleaned


def _format_bullets(items: list[str]) -> list[str]:
    if not items:
        return ["- None recorded."]
    return [f"- {item}" for item in items]


def _slugify(title: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    return slug[:64] or "mission-adr"


def extract_adr_markdown(
    mission_title: str,
    design_choices: list[str] | None = None,
    schema_changes: list[str] | None = None,
    tradeoffs: list[str] | None = None,
    context: str = "",
    adr_id: str | None = None,
    status: str = "Accepted",
    revisit_trigger: str = "",
) -> str:
    """Synthesize a structured Markdown ADR from Mission outputs using ASCII hyphens only."""
    if not isinstance(mission_title, str) or not mission_title.strip():
        raise ValidationFailed("mission_title must be a non-empty string", field="mission_title")

    title = _to_ascii_hyphens(mission_title.strip())
    clean_status = _to_ascii_hyphens(status.strip() or "Accepted")
    clean_context = _to_ascii_hyphens(context.strip()) or f"Synthesized from Mission: {title}."
    clean_revisit = _to_ascii_hyphens(revisit_trigger.strip()) or (
        "Revisit if architectural assumptions, scale limits, or compliance rules change."
    )

    heading = f"# {_to_ascii_hyphens(adr_id.strip())}: {title}" if adr_id and adr_id.strip() else f"# ADR: {title}"
    lines: list[str] = [
        heading,
        "",
        f"- Status: {clean_status}",
        "",
        "## Context",
        "",
        clean_context,
        "",
        "## Design Choices",
        "",
        *_format_bullets(_clean_items(design_choices)),
        "",
        "## Schema Changes",
        "",
        *_format_bullets(_clean_items(schema_changes)),
        "",
        "## Tradeoffs",
        "",
        *_format_bullets(_clean_items(tradeoffs)),
        "",
        "## Revisit Trigger",
        "",
        clean_revisit,
    ]
    return _to_ascii_hyphens("\n".join(lines)) + "\n"


def build_adr_record_payload(
    project_id: str,
    mission_id: str,
    mission_title: str,
    design_choices: list[str] | None = None,
    schema_changes: list[str] | None = None,
    tradeoffs: list[str] | None = None,
    context: str = "",
    adr_id: str | None = None,
    status: str = "Accepted",
    revisit_trigger: str = "",
) -> dict[str, Any]:
    """Build a knowledge_records payload and docs/adr path for a Mission ADR."""
    markdown = extract_adr_markdown(
        mission_title=mission_title,
        design_choices=design_choices,
        schema_changes=schema_changes,
        tradeoffs=tradeoffs,
        context=context,
        adr_id=adr_id,
        status=status,
        revisit_trigger=revisit_trigger,
    )
    clean_title = _to_ascii_hyphens(mission_title.strip())
    slug = _slugify(clean_title)
    return {
        "project_id": project_id,
        "kind": "decision",
        "title": f"ADR: {clean_title}"[:240],
        "content": markdown,
        "source_task_id": mission_id,
        "source_path": f"docs/adr/{slug}.md",
    }


def persist_mission_adr(
    db: Session,
    project_id: str,
    mission_id: str,
    mission_title: str,
    design_choices: list[str] | None = None,
    schema_changes: list[str] | None = None,
    tradeoffs: list[str] | None = None,
    context: str = "",
    adr_id: str | None = None,
    status: str = "Accepted",
    revisit_trigger: str = "",
) -> dict[str, Any]:
    """Synthesize and index a Mission ADR into the project-scoped knowledge store."""
    payload = build_adr_record_payload(
        project_id=project_id,
        mission_id=mission_id,
        mission_title=mission_title,
        design_choices=design_choices,
        schema_changes=schema_changes,
        tradeoffs=tradeoffs,
        context=context,
        adr_id=adr_id,
        status=status,
        revisit_trigger=revisit_trigger,
    )
    record = store.index_record(
        db,
        project_id=payload["project_id"],
        kind=payload["kind"],
        title=payload["title"],
        content=payload["content"],
        source_task_id=payload["source_task_id"],
        source_path=payload["source_path"],
    )
    return store.serialize_record(record)
