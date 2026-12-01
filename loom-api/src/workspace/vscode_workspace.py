"""Parse VS Code / Antigravity .code-workspace files into Loom projects and Docker mounts."""
import json
import re
from pathlib import Path, PurePosixPath
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from lib.exceptions import NotFoundError, ValidationFailed
from lib.schemas import ProjectIn
from models.project import Project
from services import events, projects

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


def resolve_folder_entries(
    raw_folders: list[dict[str, Any]],
    base_dir: Path | None = None,
) -> list[dict[str, str]]:
    """Resolve raw folder entries into {id, name, host_path, container_path} dicts."""
    resolved: list[dict[str, str]] = []
    seen_ids: set[str] = set()
    root_dir = base_dir.resolve() if base_dir is not None else Path.cwd()
    for entry in raw_folders:
        if not isinstance(entry, dict) or not entry.get("path"):
            continue
        raw_path = str(entry["path"]).strip()
        candidate = Path(raw_path)
        host_path = (root_dir / candidate).resolve() if not candidate.is_absolute() else candidate.resolve()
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


def resolve_workspace_folders(workspace_file: Path) -> list[dict[str, str]]:
    """Resolve each folder entry from a .code-workspace file into {id, name, host_path, container_path}."""
    if not workspace_file.is_file():
        raise NotFoundError(f"workspace file not found: {workspace_file}")
    data = parse_workspace_json(workspace_file.read_text(encoding="utf-8"))
    return resolve_folder_entries(data["folders"], base_dir=workspace_file.parent)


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


def _norm_path(value: str) -> str:
    return value.strip().rstrip("/\\")


def _match_project(folder: dict[str, str], known_projects: list[dict[str, str]]) -> str | None:
    fid = folder["id"]
    host_p = _norm_path(folder.get("host_path", ""))
    cont_p = _norm_path(folder.get("container_path", ""))
    for proj in known_projects:
        if proj["id"] == fid:
            return proj["id"]
        known_paths = {_norm_path(proj.get("root_path", "")), _norm_path(proj.get("mount_path", ""))} - {""}
        if (host_p and host_p in known_paths) or (cont_p and cont_p in known_paths):
            return proj["id"]
    return None


def compute_workspace_diff(
    folders: list[dict[str, str]],
    known_projects: list[dict[str, str]],
) -> dict[str, Any]:
    """Compute added, removed, and unchanged folder diffs against known project paths."""
    added: list[dict[str, str]] = []
    matched_ids: set[str] = set()
    for folder in folders:
        hit = _match_project(folder, known_projects)
        if hit is None:
            added.append(folder)
        else:
            matched_ids.add(hit)
    removed = [proj for proj in known_projects if proj["id"] not in matched_ids]
    return {
        "added": added,
        "removed": removed,
        "unchanged": sorted(matched_ids),
    }


def sync_workspace_folders(
    db: Session,
    folders: list[dict[str, str]],
    *,
    apply: bool = True,
    archive_removed: bool = False,
    actor: str = "operator",
) -> dict[str, Any]:
    """Compute a workspace sync plan and optionally apply additions/archives to Loom projects."""
    active_rows = list(
        db.scalars(
            select(Project).where(Project.archived_at.is_(None), Project.deleted_at.is_(None)).order_by(Project.id)
        )
    )
    known = [
        {"id": p.id, "name": p.name, "root_path": p.root_path, "mount_path": p.mount_path}
        for p in active_rows
    ]
    diff = compute_workspace_diff(folders, known)
    created_ids: list[str] = []
    archived_ids: list[str] = []
    if apply:
        for folder in diff["added"]:
            pid = folder["id"]
            if db.get(Project, pid) is None:
                projects.create(
                    db,
                    ProjectIn(
                        id=pid,
                        name=folder["name"],
                        root_path=folder["container_path"],
                        mount_path=folder["host_path"],
                    ),
                    actor=actor,
                )
                created_ids.append(pid)
        if archive_removed:
            for rem in diff["removed"]:
                projects.archive(db, rem["id"], actor=actor)
                archived_ids.append(rem["id"])
        events.record(
            db,
            "workspace.synced",
            f"Workspace synced: {len(created_ids)} added, {len(archived_ids)} archived",
            actor=actor,
            data={"created": created_ids, "archived": archived_ids, "total": len(folders)},
        )
        db.commit()
    return {
        "added": diff["added"],
        "removed": diff["removed"],
        "unchanged": diff["unchanged"],
        "created": created_ids,
        "archived": archived_ids,
        "applied": apply,
        "total_folders": len(folders),
        "compose_override": render_compose_override(folders),
    }
