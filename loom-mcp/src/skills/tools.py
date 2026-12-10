"""Skills MCP tool group: progressive-disclosure skill listing, description, and resource loading."""
from pathlib import Path, PurePosixPath
from typing import Any

from lib import client as api_client
from lib.errors import CrossProjectAccessError, ValidationFailed
from lib.spec import ToolSpec

ALLOWED_RESOURCE_DIRS: frozenset[str] = frozenset({"references", "assets", "scripts"})

_SKILL_ROOTS: dict[str, Path] = {}


def set_skill_root(skill_name: str, root: Path) -> None:
    """Register a local skill directory root (primarily for local resolution and tests)."""
    _SKILL_ROOTS[skill_name] = root.resolve()


def clear_skill_roots() -> None:
    """Clear registered local skill roots."""
    _SKILL_ROOTS.clear()


def resolve_skill_resource_path(skill_dir: Path, relative_path: str) -> Path:
    """Resolve `relative_path` strictly one level deep under references/, assets/, or scripts/."""
    if not isinstance(relative_path, str) or not relative_path.strip():
        raise ValidationFailed("resource path must be a non-empty string", field="resource_path")
    cleaned = relative_path.strip()
    if "\\" in cleaned or cleaned.startswith("/") or ":" in cleaned:
        raise CrossProjectAccessError("resource path must be relative with forward slashes", field="resource_path")
    pure = PurePosixPath(cleaned)
    parts = pure.parts
    if len(parts) != 2 or ".." in parts or "." in parts:
        raise CrossProjectAccessError(
            "resource path must be exactly one level deep under references/, assets/, or scripts/",
            field="resource_path",
        )
    folder, filename = parts
    if folder not in ALLOWED_RESOURCE_DIRS or not filename:
        raise CrossProjectAccessError(
            "resource folder must be one of references, assets, or scripts",
            field="resource_path",
        )
    base = skill_dir.resolve()
    target = (base / folder / filename).resolve()
    if target.parent.parent != base:
        raise CrossProjectAccessError("resource path escapes skill directory", field="resource_path")
    return target


def list_skills(project_id: str | None = None) -> dict[str, Any]:
    """Return metadata only (name, description) for skills permitted in the caller's project."""
    rows = api_client.call("GET", f"/api/skills?project_id={project_id or ''}&enabled=true")
    items = rows if isinstance(rows, list) else (rows.get("skills", []) if isinstance(rows, dict) else [])
    return {
        "project_id": project_id,
        "skills": [
            {"name": str(s.get("name", "")), "description": str(s.get("description", ""))}
            for s in items
            if isinstance(s, dict)
        ],
    }


def describe_skill(skill_name: str, project_id: str | None = None) -> dict[str, Any]:
    """Return the full body for one enabled, role-permitted Skill in the caller's project."""
    if not isinstance(skill_name, str) or not skill_name.strip():
        raise ValidationFailed("skill_name must be a non-empty string", field="skill_name")
    name = skill_name.strip()
    if "/" in name or "\\" in name or ".." in name:
        raise CrossProjectAccessError("invalid skill_name", field="skill_name")
    data = api_client.call("GET", f"/api/skills/{name}?project_id={project_id or ''}")
    if isinstance(data, dict) and data.get("enabled") is False:
        raise CrossProjectAccessError(f"skill {name} is disabled", field="skill_name")
    return {"project_id": project_id, "skill": data}


def load_resource(
    skill_name: str,
    resource_path: str,
    project_id: str | None = None,
) -> dict[str, Any]:
    """Load one named file under a Skill's references/, assets/, or scripts/ folder."""
    if not isinstance(skill_name, str) or not skill_name.strip():
        raise ValidationFailed("skill_name must be a non-empty string", field="skill_name")
    name = skill_name.strip()
    if "/" in name or "\\" in name or ".." in name:
        raise CrossProjectAccessError("invalid skill_name", field="skill_name")

    root = _SKILL_ROOTS.get(name)
    if root is not None:
        target = resolve_skill_resource_path(root, resource_path)
        if not target.is_file():
            raise ValidationFailed(f"resource not found: {resource_path}", field="resource_path")
        return {
            "project_id": project_id,
            "skill_name": name,
            "resource_path": resource_path,
            "content": target.read_text(encoding="utf-8", errors="replace"),
        }

    # Validate path rules even when delegating to loom-api
    resolve_skill_resource_path(Path("/skills") / name, resource_path)
    data = api_client.call(
        "GET",
        f"/api/skills/{name}/resource?project_id={project_id or ''}&path={resource_path}",
    )
    return {"project_id": project_id, "skill_name": name, "resource_path": resource_path, "data": data}


GROUP_TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec(
        name="list_skills",
        group="skills",
        description="List enabled Skills (name and description metadata only) permitted for the caller's project.",
        risk_class="low",
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        handler=list_skills,
    ),
    ToolSpec(
        name="describe_skill",
        group="skills",
        description="Load the full Markdown body for one enabled, role-permitted Skill.",
        risk_class="low",
        input_schema={
            "type": "object",
            "properties": {"skill_name": {"type": "string", "minLength": 1}},
            "required": ["skill_name"],
            "additionalProperties": False,
        },
        handler=describe_skill,
    ),
    ToolSpec(
        name="load_resource",
        group="skills",
        description="Load one named resource file one level deep under a Skill's references/, assets/, or scripts/ folder.",
        risk_class="low",
        input_schema={
            "type": "object",
            "properties": {
                "skill_name": {"type": "string", "minLength": 1},
                "resource_path": {"type": "string", "minLength": 1},
            },
            "required": ["skill_name", "resource_path"],
            "additionalProperties": False,
        },
        handler=load_resource,
    ),
    ToolSpec(
        name="skills.describe_skill",
        group="skills",
        description="Load the full Markdown body for one enabled, role-permitted Skill.",
        risk_class="low",
        input_schema={
            "type": "object",
            "properties": {"skill_name": {"type": "string", "minLength": 1}},
            "required": ["skill_name"],
            "additionalProperties": False,
        },
        handler=describe_skill,
    ),
    ToolSpec(
        name="skills.load_resource",
        group="skills",
        description="Load one named resource file one level deep under a Skill's references/, assets/, or scripts/ folder.",
        risk_class="low",
        input_schema={
            "type": "object",
            "properties": {
                "skill_name": {"type": "string", "minLength": 1},
                "resource_path": {"type": "string", "minLength": 1},
            },
            "required": ["skill_name", "resource_path"],
            "additionalProperties": False,
        },
        handler=load_resource,
    ),
)
