"""Parse VS Code / Antigravity .code-workspace files into Loom projects and Docker mounts."""
import json
import re
from pathlib import Path, PurePosixPath
from typing import Any

from sqlalchemy.orm import Session

from lib.exceptions import NotFoundError, ValidationFailed
from lib.schemas import ProjectIn
from models.project import Project
from services import projects

_LINE_COMMENT_RE = re.compile(r"(^|\s)//[^\n]*")
_BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)
_TRAILING_COMMA_RE = re.compile(r",(\s*[}\]])")
_SAFE_ID_RE = re.compile(r"[^a-z0-9._-]+")


def parse_workspace_json(raw: str) -> dict[str, Any]:
    """Parse JSONC (.code-workspace) stripping comments and trailing commas."""
    cleaned = _BLOCK_COMMENT_RE.sub("", raw)
    cleaned = _LINE_COMMENT_RE.sub(r"\1", cleaned)
    cleaned = _TRAILING_COMMA_RE.sub(r"\1", cleaned)
    data = json.loads(cleaned)
    if not isinstance(data, dict) or not isinstance(data.get("folders"), list):
        raise ValidationFailed("workspace file must contain a 'folders' list", field="folders")
    return data


def _slugify(name: str) -> str:
    slug = _SAFE_ID_RE.sub("-", name.strip().lower()).strip("._-")
    if not slug or not slug[0].isalnum():
        slug = f"ws-{slug}" if slug else "workspace"
    return slug[:64]


def resolve_workspace_folders(workspace_file: Path) -> list[dict[str, str]]:
    """Resolve each folder entry from a .code-workspace file into {id, name, host_path, container_path}."""
    if not workspace_file.is_file():
        raise NotFoundError(f"workspace file not found: {workspace_file}")
    data = parse_workspace_json(workspace_file.read_text(encoding="utf-8"))
    base_dir = workspace_file.parent.resolve()
    resolved: list[dict[str, str]] = []
    seen_ids: set[str] = set()
    for entry in data["folders"]:
        if not isinstance(entry, dict) or not entry.get("path"):
            continue
        raw_path = str(entry["path"]).strip()
        candidate = Path(raw_path)
        host_path = (base_dir / candidate).resolve() if not candidate.is_absolute() else candidate.resolve()
        display = str(entry.get("name") or host_path.name or "workspace").strip()
        pid = _slugify(display)
        if pid in seen_ids:
            pid = _slugify(f"{pid}-{len(seen_ids) + 1}")
        seen_ids.add(pid)
        resolved.append(
            {
                "id": pid,
                "name": display[:120],
                "host_path": str(host_path),
                "container_path": str(PurePosixPath("/projects") / pid),
            }
        )
    return resolved


def import_workspace_folders(
    db: Session,
    folders: list[dict[str, str]],
    *,
    actor: str = "operator",
) -> dict[str, Any]:
    """Idempotently register each resolved workspace folder as a Loom Project."""
    created: list[dict[str, Any]] = []
    existing: list[str] = []
    for folder in folders:
        pid = folder["id"]
        if db.get(Project, pid) is not None:
            existing.append(pid)
            continue
        proj = projects.create(
            db,
            ProjectIn(
                id=pid,
                name=folder["name"],
                root_path=folder["container_path"],
            ),
            actor=actor,
        )
        created.append(proj)
    return {"created": created, "existing": existing, "total": len(folders)}


def render_compose_override(folders: list[dict[str, str]]) -> str:
    """Render a docker-compose override mounting every workspace folder read-only into /projects/<id>."""
    volumes = [f"      - {f['host_path']}:{f['container_path']}:ro" for f in folders]
    vol_block = "\n".join(volumes) if volumes else "      - ./backups:/projects:ro"
    return (
        "services:\n"
        "  loom-api:\n"
        "    volumes:\n"
        f"{vol_block}\n"
        "  loom-api-scheduler:\n"
        "    volumes:\n"
        f"{vol_block}\n"
    )
