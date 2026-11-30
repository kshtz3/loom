"""Fail when a requirement has no task or docs/TRACEABILITY.md is stale (Requirement 40.4)."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

from hygiene.common import Finding, run_main

CHECK = "traceability"
GENERATOR = Path(__file__).resolve().parent.parent / "scripts" / "gen_traceability.py"


def _load_generator() -> ModuleType:
    spec = importlib.util.spec_from_file_location("gen_traceability", GENERATOR)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses resolve their module through sys.modules
    spec.loader.exec_module(module)
    return module


def check(root: Path, limits: dict) -> list[Finding]:
    gen = _load_generator()
    if not (root / gen.SPEC_DIR / "tasks.md").is_file():
        return []
    markdown, problems = gen.build(root)
    findings = [Finding(CHECK, (gen.SPEC_DIR / "tasks.md").as_posix(), 1, problem) for problem in problems]
    target = root / gen.OUTPUT
    current = target.read_text(encoding="utf-8") if target.is_file() else None
    if current != markdown:
        findings.append(Finding(CHECK, gen.OUTPUT.as_posix(), 1, "matrix is missing or out of date; run scripts/gen_traceability.py"))
    return findings


if __name__ == "__main__":
    raise SystemExit(run_main(CHECK, check))
