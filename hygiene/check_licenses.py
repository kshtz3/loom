"""License scan: every adopted or adapted dependency must carry an approved license (Requirement 39.2)."""
from __future__ import annotations

from pathlib import Path

from hygiene.check_dependency_register import parse_register
from hygiene.common import Finding, run_main

CHECK = "license-scan"


def load_approved(text: str) -> set[str]:
    lines = (line.strip() for line in text.splitlines())
    return {line for line in lines if line and not line.startswith("#")}


def check(root: Path, limits: dict) -> list[Finding]:
    cfg = limits["dependency_register"]
    register_path = root / cfg["register"]
    approved_path = root / cfg["approved_licenses"]
    for needed in (register_path, approved_path):
        if not needed.is_file():
            return [Finding(CHECK, needed.relative_to(root).as_posix(), 1, "required file is missing")]
    approved = load_approved(approved_path.read_text(encoding="utf-8"))
    findings: list[Finding] = []
    for row in parse_register(register_path.read_text(encoding="utf-8")):
        if row.decision == "avoid":
            continue
        if row.license not in approved:
            findings.append(Finding(CHECK, cfg["register"], row.line,
                                    f"license '{row.license}' of '{row.name}' is not approved"))
    return findings


if __name__ == "__main__":
    raise SystemExit(run_main(CHECK, check))
