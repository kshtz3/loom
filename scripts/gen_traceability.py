"""Generate docs/TRACEABILITY.md linking each BR requirement to design, tasks and tests.

Usage:
    python scripts/gen_traceability.py [--root DIR] [--check]

Without --check the matrix is written to docs/TRACEABILITY.md. In both modes the exit code is
non-zero when a requirement has no task, a task cites an unknown requirement or criterion, or
(with --check) the committed matrix is out of date. Requirement 40.4.
"""
from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

SPEC_DIR = Path(".kiro") / "specs" / "loom-platform"
OUTPUT = Path("docs") / "TRACEABILITY.md"

REQ_HEADING = re.compile(r"^### Requirement (\d+): \[(BR-[A-Z]+-\d+)\] (.+?)\s*$")
CRITERION = re.compile(r"^\d+\. ")
TASK_LINE = re.compile(r"^\s*- \[[ x~\-]\](\*)? (\d+\.\d+) (.+?)\s*$")
ANY_CHECKBOX = re.compile(r"^\s*- \[[ x~\-]\]")
REF_LINE = re.compile(r"_Requirements:\s*(.*?)_|\*\*Validates: Requirements\s*(.*?)\*\*")
REF_ITEM = re.compile(r"\b(\d+)\.(\d+)\b")
DESIGN_ROW = re.compile(r"^\|\s*(BR-[A-Z]+-\d+)\s*\([^)]*\)\s*\|\s*(.*?)\s*\|\s*$")
TEST_WORD = re.compile(r"\btests?\b|\bproperty\b", re.IGNORECASE)


@dataclass
class Requirement:
    number: int
    br_id: str
    title: str
    criteria: int = 0
    design: list[str] = field(default_factory=list)
    tasks: list[str] = field(default_factory=list)
    tests: list[str] = field(default_factory=list)


@dataclass
class Task:
    task_id: str
    title: str
    is_test: bool
    refs: list[tuple[int, int]]


def parse_requirements(text: str) -> dict[int, Requirement]:
    found: dict[int, Requirement] = {}
    current: Requirement | None = None
    for line in text.splitlines():
        match = REQ_HEADING.match(line)
        if match:
            current = Requirement(int(match.group(1)), match.group(2), match.group(3))
            found[current.number] = current
        elif current and CRITERION.match(line):
            current.criteria += 1
    return found


def parse_design(text: str) -> dict[str, list[str]]:
    """Read the design's Requirements Traceability table, keyed by BR id."""
    rows: dict[str, list[str]] = {}
    inside = False
    for line in text.splitlines():
        if line.startswith("## "):
            inside = line.strip() == "## Requirements Traceability"
        match = DESIGN_ROW.match(line) if inside else None
        if match:
            rows[match.group(1)] = [part.strip() for part in match.group(2).split(";") if part.strip()]
    return rows


def _flush(blocks: list[tuple[str, str, list[str]]], current: tuple[str, str, list[str]] | None) -> None:
    if current:
        blocks.append(current)


def _task_blocks(text: str) -> list[tuple[str, str, list[str]]]:
    blocks: list[tuple[str, str, list[str]]] = []
    current: tuple[str, str, list[str]] | None = None
    for line in text.splitlines():
        if ANY_CHECKBOX.match(line):
            _flush(blocks, current)
            match = TASK_LINE.match(line)
            current = (match.group(2), match.group(3), []) if match else None
        elif current:
            current[2].append(line)
    _flush(blocks, current)
    return blocks


def parse_tasks(text: str) -> list[Task]:
    tasks: list[Task] = []
    for task_id, title, body in _task_blocks(text):
        refs: list[tuple[int, int]] = []
        for line in body:
            for match in REF_LINE.finditer(line):
                items = match.group(1) or match.group(2) or ""
                refs.extend((int(a), int(b)) for a, b in REF_ITEM.findall(items))
        checkpoint = title.lower().startswith("checkpoint")
        is_test = not checkpoint and bool(TEST_WORD.search(" ".join([title] + body)))
        tasks.append(Task(task_id, title, is_test, refs))
    return tasks


def link(requirements: dict[int, Requirement], tasks: list[Task]) -> list[str]:
    """Attach tasks and tests to requirements. Return problems found while linking."""
    problems: list[str] = []
    for task in tasks:
        for number, criterion in task.refs:
            req = requirements.get(number)
            if req is None:
                problems.append(f"task {task.task_id} cites unknown requirement {number}.{criterion}")
            elif criterion < 1 or criterion > req.criteria:
                problems.append(f"task {task.task_id} cites missing criterion {number}.{criterion}")
            else:
                if task.task_id not in req.tasks:
                    req.tasks.append(task.task_id)
                if task.is_test and task.task_id not in req.tests:
                    req.tests.append(task.task_id)
    for req in requirements.values():
        if not req.tasks:
            problems.append(f"requirement {req.number} ({req.br_id}) has no task")
    return problems


def _cell(items: list[str]) -> str:
    return ", ".join(items).replace("|", "/") if items else "none"


def render(requirements: dict[int, Requirement], titles: dict[str, str]) -> str:
    lines = [
        "# Requirements Traceability Matrix",
        "",
        "Generated by `scripts/gen_traceability.py` from `requirements.md`, `design.md` and `tasks.md`.",
        "Do not edit by hand. Regenerate with `python scripts/gen_traceability.py`.",
        "",
        "| Req | BR ID | Title | Design elements | Tasks | Tests |",
        "|---|---|---|---|---|---|",
    ]
    for number in sorted(requirements):
        req = requirements[number]
        design = "; ".join(req.design).replace("|", "/") if req.design else "none"
        lines.append(
            f"| {req.number} | {req.br_id} | {req.title} | {design} | "
            f"{_cell(sorted(req.tasks, key=_task_key))} | {_cell(sorted(req.tests, key=_task_key))} |"
        )
    lines += ["", "## Task index", "", "| Task | Title |", "|---|---|"]
    for task_id in sorted(titles, key=_task_key):
        lines.append(f"| {task_id} | {titles[task_id].replace('|', '/')} |")
    return "\n".join(lines) + "\n"


def _task_key(task_id: str) -> tuple[int, int]:
    major, minor = task_id.split(".")
    return int(major), int(minor)


def build(root: Path) -> tuple[str, list[str]]:
    """Return the matrix markdown and the list of problems for the repository at root."""
    spec = root / SPEC_DIR
    requirements = parse_requirements((spec / "requirements.md").read_text(encoding="utf-8"))
    design = parse_design((spec / "design.md").read_text(encoding="utf-8"))
    tasks = parse_tasks((spec / "tasks.md").read_text(encoding="utf-8"))
    for req in requirements.values():
        req.design = design.get(req.br_id, [])
    problems = link(requirements, tasks)
    titles = {task.task_id: task.title for task in tasks}
    return render(requirements, titles), problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", default=".", help="repository root")
    parser.add_argument("--check", action="store_true", help="do not write; fail if the matrix is stale")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    markdown, problems = build(root)
    target = root / OUTPUT
    if args.check:
        current = target.read_text(encoding="utf-8") if target.exists() else ""
        if current != markdown:
            problems.append(f"{OUTPUT.as_posix()} is out of date; run scripts/gen_traceability.py")
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(markdown, encoding="utf-8", newline="\n")
    for problem in problems:
        print(f"traceability: {problem}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
