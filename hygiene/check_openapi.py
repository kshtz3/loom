"""Fail when an API route lacks a summary or a response schema."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from hygiene.common import Finding, run_main
from hygiene.target_loader import TargetMissing, load_target

CHECK = "openapi"
NO_BODY_STATUS = {204, 304}


def _declared_status(route: Any) -> int | None:
    code = getattr(route, "status_code", None)
    return code if isinstance(code, int) else None


def _has_response_schema(route: Any) -> bool:
    if getattr(route, "response_model", None) is not None:
        return True
    if _declared_status(route) in NO_BODY_STATUS:
        return True
    for code, info in (getattr(route, "responses", None) or {}).items():
        if isinstance(info, dict) and (info.get("model") or info.get("content")):
            return True
    return False


def inspect_app(app: Any, ignored_paths: set[str]) -> list[tuple[str, str]]:
    """Return (route label, problem) pairs for every documented API route."""
    problems: list[tuple[str, str]] = []
    for route in getattr(app, "routes", []):
        methods = getattr(route, "methods", None)
        path = getattr(route, "path", "")
        if not methods or path in ignored_paths or not getattr(route, "include_in_schema", True):
            continue
        label = f"{','.join(sorted(m for m in methods if m != 'HEAD'))} {path}"
        if not (getattr(route, "summary", None) or "").strip():
            problems.append((label, "route has no summary"))
        if not _has_response_schema(route):
            problems.append((label, "route has no response schema"))
    return problems


def check(root: Path, limits: dict) -> list[Finding]:
    cfg = limits["openapi"]
    try:
        app = load_target(root, cfg["app_target"], cfg["source_dirs"])
    except TargetMissing:
        return []
    except Exception as exc:  # the app must import cleanly once it exists
        return [Finding(CHECK, cfg["app_target"], 1, f"cannot import app: {exc!r}")]
    ignored = set(cfg.get("ignored_paths", []))
    return [Finding(CHECK, cfg["app_target"], 1, f"{label}: {problem}")
            for label, problem in inspect_app(app, ignored)]


if __name__ == "__main__":
    raise SystemExit(run_main(CHECK, check))
