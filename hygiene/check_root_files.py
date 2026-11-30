"""Fail on repository root entries outside the allow-list."""
from __future__ import annotations

from pathlib import Path

from hygiene.common import Finding, run_main

CHECK = "root-files"


def check(root: Path, limits: dict) -> list[Finding]:
    cfg = limits["root"]
    allowed_files = set(cfg["allow_files"])
    allowed_dirs = set(cfg["allow_dirs"])
    findings: list[Finding] = []
    for entry in sorted(root.iterdir()):
        allowed = allowed_dirs if entry.is_dir() else allowed_files
        if entry.name not in allowed:
            kind = "directory" if entry.is_dir() else "file"
            findings.append(Finding(CHECK, entry.name, 1, f"root {kind} is not in the allow-list"))
    return findings


if __name__ == "__main__":
    raise SystemExit(run_main(CHECK, check))
