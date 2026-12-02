"""Test runs started from the console: run in a project container, parse the summary, keep it as an event."""
import re
import shlex
from collections.abc import Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from lib.exceptions import NotFoundError, ValidationFailed
from lib.timeutil import new_id
from models.comms import Event
from services import audit, events, terminal, worktree_files

KIND = "tests.run"
OUTPUT_LIMIT = 20_000
LOOKBACK = 100
FRAMEWORKS = ("pytest", "vitest")
Runner = Callable[[Session, str, str, str, str], tuple[int, str]]
_PYTEST_LABELS = {"passed": "passed", "failed": "failed", "skipped": "skipped", "error": "errors",
                  "errors": "errors"}
_VITEST_COUNT = re.compile(r"Tests\s+(?:(\d+) failed\s*\|\s*)?(?:(\d+) passed)?(?:\s*\|\s*(\d+) skipped)?")
_COVERAGE = re.compile(r"^TOTAL\s+\d+\s+\d+\s+(\d+)%", re.MULTILINE)


def build_command(framework: str, target: str) -> str:
    """The fixed command for a framework. Only the validated relative target is interpolated, quoted."""
    if framework not in FRAMEWORKS:
        raise ValidationFailed(f"framework must be one of {', '.join(FRAMEWORKS)}", field="framework")
    quoted = shlex.quote(target)
    if framework == "pytest":
        return f"python -m pytest {quoted} -q -p no:cacheprovider"
    return f"npx vitest run {quoted}"


def parse_summary(framework: str, output: str) -> dict[str, Any]:
    """Counts and coverage read from the runner's own summary output."""
    counts = {"passed": 0, "failed": 0, "skipped": 0, "errors": 0}
    if framework == "pytest":
        words = output.split()
        for number, label in zip(words, words[1:]):
            key = _PYTEST_LABELS.get(label.rstrip(",;"))
            if key and number.isdigit():
                counts[key] += int(number)
    else:
        match = _VITEST_COUNT.search(output)
        if match:
            counts["failed"], counts["passed"], counts["skipped"] = (int(v or 0) for v in match.groups())
    coverage = _COVERAGE.search(output)
    return {**counts, "coverage_percent": int(coverage.group(1)) if coverage else None}


def run(db: Session, project_id: str, container_id: str, framework: str, target: str, actor: str | None,
        task_id: str | None = None, runner: Runner | None = None) -> dict[str, Any]:
    """Run the tests in a container of the project and record the outcome. `runner` replaces Docker in tests."""
    base = worktree_files.resolve_root(db, project_id, task_id)
    rel, _ = worktree_files.resolve_target(base, target.strip() or ".")
    command = build_command(framework, rel.as_posix() or ".")
    execute = runner or terminal.run_in_container
    exit_code, output = execute(db, project_id, container_id, "", command)
    summary = parse_summary(framework, output)
    run_id = new_id("tr")
    result = {"run_id": run_id, "project_id": project_id, "framework": framework, "target": rel.as_posix() or ".",
              "container_id": container_id, "command": command, "exit_code": exit_code,
              "ok": exit_code == 0, **summary, "output": output[-OUTPUT_LIMIT:]}
    events.record(db, KIND, f"{framework} {result['target']}: {summary['passed']} passed, {summary['failed']} failed",
                  actor=actor or "operator", project_id=project_id, data=result)
    db.commit()
    audit.record("tests.run", actor_user_id=actor, project_id=project_id, target=f"{container_id[:12]}:{command}"[:240],
                 outcome="success" if exit_code == 0 else "failure")
    return result


def results(db: Session, project_id: str, run_id: str | None = None, limit: int = 10) -> list[dict[str, Any]]:
    """Recorded runs of the project, newest first, or the one run named by `run_id`."""
    query = select(Event).where(Event.project_id == project_id, Event.kind == KIND)
    rows = db.scalars(query.order_by(Event.id.desc()).limit(LOOKBACK))
    found = [dict(row.data or {}) for row in rows]
    if run_id:
        found = [item for item in found if item.get("run_id") == run_id]
        if not found:
            raise NotFoundError(f"test run {run_id} not found", field="run_id")
    return found[:max(1, min(limit, LOOKBACK))]
