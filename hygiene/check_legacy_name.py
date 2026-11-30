"""Fail when the retired product name appears in file contents or paths (Requirement 1.2)."""
from __future__ import annotations

import re
from pathlib import Path

from hygiene.common import Finding, iter_files, read_text, rel, run_main

CHECK = "legacy-name"
# Built from parts so this module does not match its own scan.
LEGACY = "con" + "ductor"


def _offending_prefix(relative: str, allowed_parts: set[str]) -> str | None:
    """Return the shortest leading path whose last part holds the legacy name."""
    parts = relative.split("/")
    for index, part in enumerate(parts):
        if part in allowed_parts:
            continue
        if LEGACY in part.lower():
            return "/".join(parts[: index + 1])
    return None


def _has_legacy(line: str, patterns: list[re.Pattern[str]]) -> bool:
    """True when the line still holds the legacy name after removing allowed forms."""
    for pattern in patterns:
        line = pattern.sub("", line)
    return LEGACY in line.lower()


def check(root: Path, limits: dict) -> list[Finding]:
    cfg = limits["legacy_name"]
    allowed = set(cfg["allow_files"])
    allowed_parts = set(cfg.get("allow_path_parts", []))
    patterns = [re.compile(item) for item in cfg.get("allow_patterns", [])]
    findings: list[Finding] = []
    reported: set[str] = set()
    for path in iter_files(root, limits):
        relative = rel(root, path)
        if relative in allowed:
            continue
        offending = _offending_prefix(relative, allowed_parts)
        if offending and offending not in reported:
            reported.add(offending)
            findings.append(Finding(CHECK, offending, 1, "path contains the legacy product name"))
        text = read_text(path, limits)
        if text is None:
            continue
        for number, line in enumerate(text.splitlines(), start=1):
            if _has_legacy(line, patterns):
                findings.append(Finding(CHECK, relative, number, "contains the legacy product name"))
    return findings


if __name__ == "__main__":
    raise SystemExit(run_main(CHECK, check))
