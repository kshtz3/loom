"""Fail on a Sonar suppression without a rule key, a written reason and a RULES.md entry."""
from __future__ import annotations

import re
from pathlib import Path

from hygiene.common import Finding, iter_files, read_text, rel, run_main

CHECK = "nosonar"
# Built from parts so this module does not contain the marker itself.
MARKER = "NO" + "SONAR"
COMMENT = re.compile(r"(?:#|//)\s*" + MARKER + r"\b(?P<rest>.*)$")
KEYED = re.compile(r"^\s+(?P<rule>S\d+):\s*(?P<reason>.*)$")


def _entries(rules_text: str) -> set[tuple[str, str]]:
    """(path, rule) pairs registered as `- NOSONAR `path` S1234: reason` lines."""
    pattern = re.compile(r"^\s*-\s+" + MARKER + r"\s+`(?P<path>[^`]+)`\s+(?P<rule>S\d+):", re.MULTILINE)
    return {(m["path"], m["rule"]) for m in pattern.finditer(rules_text)}


def _problem(rest: str, relative: str, entries: set[tuple[str, str]], min_reason: int) -> str | None:
    keyed = KEYED.match(rest)
    if keyed is None:
        return f"{MARKER} needs a rule key and reason: `{MARKER} S1234: reason`"
    if len(keyed["reason"].strip()) < min_reason:
        return f"{MARKER} {keyed['rule']} reason is too short"
    if (relative, keyed["rule"]) not in entries:
        return f"{MARKER} {keyed['rule']} has no entry for `{relative}` in the RULES.md register"
    return None


def check(root: Path, limits: dict) -> list[Finding]:
    cfg = limits["nosonar"]
    rules_path = root / cfg["rules_file"]
    entries = _entries(rules_path.read_text(encoding="utf-8")) if rules_path.is_file() else set()
    findings: list[Finding] = []
    for path in iter_files(root, limits, cfg["suffixes"]):
        text = read_text(path, limits)
        if text is None or MARKER not in text:
            continue
        relative = rel(root, path)
        for number, line in enumerate(text.splitlines(), start=1):
            found = COMMENT.search(line)
            problem = _problem(found["rest"], relative, entries, cfg["min_reason_chars"]) if found else None
            if problem:
                findings.append(Finding(CHECK, relative, number, problem))
    return findings


if __name__ == "__main__":
    raise SystemExit(run_main(CHECK, check))
