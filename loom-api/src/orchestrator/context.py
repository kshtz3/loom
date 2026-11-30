"""Reads a managed project's repository context from the read-only mount."""
import logging
import subprocess
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from knowledge import store as knowledge_store
from models.project import Project

logger = logging.getLogger(__name__)

SKIP_DIRS = {".git", ".github", ".vscode", ".idea", ".agents", ".kiro", "node_modules", "storage",
             "logs", "__pycache__", ".pytest_cache", "backups", "assets", "temp"}
PER_FILE_CHARS = 2500
TOTAL_CHARS = 9000


def project_dir(project: Project) -> Path | None:
    if not project.mount_path:
        return None
    path = Path(project.mount_path)
    return path if path.is_dir() else None


def components(base: Path) -> list[str]:
    names = [p.name for p in base.iterdir()
             if p.is_dir() and not p.name.startswith(".") and p.name not in SKIP_DIRS]
    return sorted(names)


def read_files(base: Path, files: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    budget = TOTAL_CHARS
    for rel in files:
        path = (base / rel).resolve()
        if base.resolve() not in path.parents or not path.is_file() or budget <= 0:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")[: min(PER_FILE_CHARS, budget)]
        out[rel] = text
        budget -= len(text)
    return out


def git_summary(base: Path) -> str:
    def _git(*args: str) -> str:
        try:
            done = subprocess.run(["git", "-c", "core.autocrlf=true", "-c", "core.filemode=false", "-C", str(base), *args], capture_output=True,
                                  text=True, timeout=20, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return f"git unavailable: {exc}"
        return (done.stdout or done.stderr).strip()

    status = "\n".join(_git("status", "--short", "--branch", "--", ".").splitlines()[:40])
    log = _git("log", "--oneline", "-5", "--", ".")
    return f"{status}\nRecent commits:\n{log}".strip()


def build(project: Project) -> dict[str, Any]:
    base = project_dir(project)
    if base is None:
        return {"available": False, "components": [], "files": {}, "git": "",
                "reason": f"project files not mounted at '{project.mount_path or '(none)'}'"}
    return {"available": True, "components": components(base),
            "files": read_files(base, project.context_files or []), "git": git_summary(base)}


def render(ctx: dict[str, Any]) -> str:
    if not ctx.get("available"):
        return f"Repository context unavailable: {ctx.get('reason', 'unknown')}."
    parts = [f"Components (top-level directories): {', '.join(ctx['components'])}",
             f"Git state:\n{ctx['git']}"]
    for name, text in ctx["files"].items():
        parts.append(f"--- {name} (excerpt) ---\n{text}")
    return "\n\n".join(parts)


def knowledge_context(db: Session, project_id: str, goal: str, token_budget: int = 1000) -> str:
    """Retrieve project-scoped knowledge entries relevant to a mission goal or task."""
    items = knowledge_store.search_knowledge(
        db, project_id=project_id, query=goal, token_budget=token_budget, limit=8
    )
    if not items:
        return ""
    lines = [f"- [{item['kind']}] {item['title']}: {item['content']}" for item in items]
    return "Project knowledge:\n" + "\n".join(lines)
