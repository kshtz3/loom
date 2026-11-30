"""Verify Architecture Decision Records: required ADRs exist and each has every required section."""
from __future__ import annotations

import re
from pathlib import Path

from hygiene.common import Finding, rel, run_main

CHECK = "adr"
HEADING = re.compile(r"^##\s+(.+?)\s*$", re.MULTILINE)


def _sections(text: str) -> dict[str, str]:
    """Map lower-cased level-two heading to its body text."""
    parts = HEADING.split(text)
    return {parts[i].lower(): parts[i + 1] for i in range(1, len(parts) - 1, 2)}


def _check_file(root: Path, path: Path, cfg: dict) -> list[Finding]:
    text = path.read_text(encoding="utf-8")
    sections = _sections(text)
    findings = []
    for name in cfg["required_sections"]:
        body = sections.get(name.lower())
        if body is None:
            findings.append(Finding(CHECK, rel(root, path), 1, f"missing section: {name}"))
        elif not body.strip():
            findings.append(Finding(CHECK, rel(root, path), 1, f"empty section: {name}"))
    return findings


def check(root: Path, limits: dict) -> list[Finding]:
    cfg = limits["adr"]
    adr_dir = root / cfg["dir"]
    if not adr_dir.is_dir():
        return [Finding(CHECK, cfg["dir"], 1, "ADR directory is missing")]
    pattern = re.compile(cfg["file_pattern"])
    present: dict[int, Path] = {}
    findings: list[Finding] = []
    for path in sorted(adr_dir.glob("*.md")):
        match = pattern.match(path.name)
        if match:
            present[int(match.group(1))] = path
            findings.extend(_check_file(root, path, cfg))
    for number in range(1, cfg["required_count"] + 1):
        if number not in present:
            findings.append(Finding(CHECK, cfg["dir"], 1, f"ADR-{number:03d} is missing"))
    return findings


if __name__ == "__main__":
    raise SystemExit(run_main(CHECK, check))
