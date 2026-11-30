"""Fail on os.getenv / os.environ use outside the config module."""
from __future__ import annotations

import ast
from pathlib import Path

from hygiene.common import Finding, iter_files, read_text, rel, run_main

CHECK = "env-access"


def _dotted(node: ast.AST) -> str | None:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return None


def _find_uses(tree: ast.AST, forbidden: set[str]) -> list[tuple[int, str]]:
    uses: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            name = _dotted(node)
            if name in forbidden:
                uses.append((node.lineno, name))
        elif isinstance(node, ast.ImportFrom) and node.module == "os":
            for alias in node.names:
                if f"os.{alias.name}" in forbidden:
                    uses.append((node.lineno, f"os.{alias.name}"))
    return uses


def check(root: Path, limits: dict) -> list[Finding]:
    cfg = limits["env_access"]
    forbidden = set(cfg["forbidden_calls"])
    allowed = tuple(cfg["config_modules"])
    findings: list[Finding] = []
    for path in iter_files(root, limits, limits["general"]["python_suffixes"]):
        relative = rel(root, path)
        if relative.endswith(allowed):
            continue
        text = read_text(path, limits)
        if text is None:
            continue
        try:
            tree = ast.parse(text)
        except SyntaxError:
            continue
        seen: set[tuple[int, str]] = set()
        for line, name in _find_uses(tree, forbidden):
            # An attribute chain like os.environ.get contains os.environ once as its own node.
            if (line, name) not in seen:
                seen.add((line, name))
                findings.append(Finding(CHECK, relative, line, f"{name} used outside the config module"))
    return findings


if __name__ == "__main__":
    raise SystemExit(run_main(CHECK, check))
