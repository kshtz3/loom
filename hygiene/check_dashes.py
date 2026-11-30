"""Fail on em-dash and en-dash characters in text files."""
from __future__ import annotations

from pathlib import Path

from hygiene.common import Finding, iter_files, read_text, rel, run_main

# Built from code points so this file itself contains no such characters.
FORBIDDEN = {chr(0x2014): "em-dash", chr(0x2013): "en-dash"}
CHECK = "dashes"


def check(root: Path, limits: dict) -> list[Finding]:
    findings: list[Finding] = []
    suffixes = limits["general"]["text_suffixes"]
    for path in iter_files(root, limits, suffixes):
        text = read_text(path, limits)
        if text is None:
            continue
        for number, line in enumerate(text.splitlines(), start=1):
            for char, name in FORBIDDEN.items():
                if char in line:
                    findings.append(Finding(CHECK, rel(root, path), number, f"{name} character found"))
    return findings


if __name__ == "__main__":
    raise SystemExit(run_main(CHECK, check))
