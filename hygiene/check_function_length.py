"""Fail on Python functions longer than the configured line limit."""
from __future__ import annotations

import ast
from pathlib import Path

from hygiene.common import Finding, iter_files, read_text, rel, run_main

CHECK = "function-length"


def check(root: Path, limits: dict) -> list[Finding]:
    cfg = limits["function_length"]
    findings: list[Finding] = []
    for path in iter_files(root, limits, cfg["suffixes"]):
        text = read_text(path, limits)
        if text is None:
            continue
        try:
            tree = ast.parse(text)
        except SyntaxError as exc:
            findings.append(Finding(CHECK, rel(root, path), exc.lineno or 1, "file does not parse"))
            continue
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                length = (node.end_lineno or node.lineno) - node.lineno + 1
                if length > cfg["max_lines"]:
                    findings.append(
                        Finding(CHECK, rel(root, path), node.lineno,
                                f"function '{node.name}' has {length} lines, limit is {cfg['max_lines']}")
                    )
    return findings


if __name__ == "__main__":
    raise SystemExit(run_main(CHECK, check))
