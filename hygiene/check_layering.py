"""Fail on imports that violate the layering rules from limits.toml."""
from __future__ import annotations

import ast
from pathlib import Path

from hygiene.common import Finding, iter_files, read_text, rel, run_main

CHECK = "layering"


def _imported_parts(node: ast.AST) -> list[str]:
    """Return every dotted-name part an import statement pulls in."""
    if isinstance(node, ast.Import):
        return [part for alias in node.names for part in alias.name.split(".")]
    if isinstance(node, ast.ImportFrom):
        parts = (node.module or "").split(".") if node.module else []
        # "from pkg import routers" pulls in a sibling module, so imported names count too.
        parts += [alias.name for alias in node.names]
        return [p for p in parts if p]
    return []


def check(root: Path, limits: dict) -> list[Finding]:
    rules = limits["layering"]["rule"]
    findings: list[Finding] = []
    for path in iter_files(root, limits, limits["general"]["python_suffixes"]):
        relative = rel(root, path)
        segments = set(Path(relative).with_suffix("").parts)
        active = [rule for rule in rules if rule["from"] in segments]
        if not active:
            continue
        text = read_text(path, limits)
        if text is None:
            continue
        try:
            tree = ast.parse(text)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            parts = set(_imported_parts(node))
            for rule in active:
                for denied in sorted(parts & set(rule["deny"])):
                    findings.append(
                        Finding(CHECK, relative, node.lineno,
                                f"'{rule['from']}' layer must not import '{denied}'")
                    )
    return findings


if __name__ == "__main__":
    raise SystemExit(run_main(CHECK, check))
