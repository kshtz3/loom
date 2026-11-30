"""Fail on source files longer than the configured line limit."""
from __future__ import annotations

from pathlib import Path

from hygiene.common import Finding, iter_files, read_text, rel, run_main

CHECK = "file-length"


def check(root: Path, limits: dict) -> list[Finding]:
    cfg = limits["file_length"]
    findings: list[Finding] = []
    for path in iter_files(root, limits, cfg["suffixes"]):
        text = read_text(path, limits)
        if text is None:
            continue
        count = len(text.splitlines())
        if count > cfg["max_lines"]:
            findings.append(
                Finding(CHECK, rel(root, path), cfg["max_lines"] + 1,
                        f"file has {count} lines, limit is {cfg['max_lines']}")
            )
    return findings


if __name__ == "__main__":
    raise SystemExit(run_main(CHECK, check))
