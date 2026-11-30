"""Fail on inline CSS in loom-console HTML and JavaScript sources."""
from __future__ import annotations

import re
from pathlib import Path

from hygiene.common import Finding, iter_files, read_text, rel, run_main

CHECK = "no_inline_css"
SCAN_SUFFIXES = [".html", ".js", ".mjs", ".ts", ".tsx"]
SKIP_DIRS = {"tests"}

STYLE_ATTR_RE = re.compile(r"\bstyle\s*=", re.IGNORECASE)
STYLE_PROP_RE = re.compile(r"\.style\.")
CSS_TEXT_RE = re.compile(r"\bcssText\b")
H_CALL_RE = re.compile(r"\bh\s*\(")
STYLE_KEY_RE = re.compile(r"(?:^|[{,])\s*style\s*:")


def _strip_line_comment(line: str) -> str:
    idx = line.find("//")
    return line if idx < 0 else line[:idx]


def _scan_file(root: Path, path: Path, text: str) -> list[Finding]:
    findings: list[Finding] = []
    rel_path = rel(root, path)
    paren_depth = 0
    in_h_call = False
    for number, raw_line in enumerate(text.splitlines(), start=1):
        line = _strip_line_comment(raw_line)
        if not line.strip():
            continue
        if STYLE_ATTR_RE.search(line):
            findings.append(Finding(CHECK, rel_path, number, "inline style= attribute is forbidden"))
        if STYLE_PROP_RE.search(line):
            findings.append(Finding(CHECK, rel_path, number, "inline .style. mutation is forbidden"))
        if CSS_TEXT_RE.search(line):
            findings.append(Finding(CHECK, rel_path, number, "inline cssText usage is forbidden"))
        if not in_h_call and H_CALL_RE.search(line):
            in_h_call = True
            paren_depth = 0
        if in_h_call:
            if STYLE_KEY_RE.search(line):
                findings.append(Finding(CHECK, rel_path, number, "inline style: prop in h() is forbidden"))
            paren_depth += line.count("(") - line.count(")")
            if paren_depth <= 0:
                in_h_call = False
                paren_depth = 0
    return findings


def check(root: Path, limits: dict) -> list[Finding]:
    """Scan loom-console/ (excluding tests/) for inline CSS usages."""
    console_root = root / "loom-console"
    if not console_root.is_dir():
        return []
    findings: list[Finding] = []
    for path in iter_files(console_root, limits, SCAN_SUFFIXES):
        parts = path.relative_to(console_root).parts
        if any(part in SKIP_DIRS for part in parts[:-1]):
            continue
        text = read_text(path, limits)
        if text is None:
            continue
        findings.extend(_scan_file(root, path, text))
    return findings


if __name__ == "__main__":
    raise SystemExit(run_main(CHECK, check))
