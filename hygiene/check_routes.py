"""Fail on API route declarations outside the routers directory."""
from __future__ import annotations

import ast
from pathlib import Path

from hygiene.common import Finding, iter_files, read_text, rel, run_main

CHECK = "routes"


def _is_route_decorator(node: ast.AST, methods: set[str], receivers: set[str]) -> bool:
    target = node.func if isinstance(node, ast.Call) else node
    return (
        isinstance(target, ast.Attribute)
        and target.attr in methods
        and isinstance(target.value, ast.Name)
        and target.value.id in receivers
    )


def check(root: Path, limits: dict) -> list[Finding]:
    cfg = limits["routes"]
    methods = set(cfg["route_methods"])
    receivers = set(cfg["route_receivers"])
    findings: list[Finding] = []
    for path in iter_files(root, limits, limits["general"]["python_suffixes"]):
        relative = rel(root, path)
        parts = Path(relative).parts[:-1]
        if cfg["routers_dir"] in parts or any(d in parts for d in cfg.get("skip_dirs", [])):
            continue
        text = read_text(path, limits)
        if text is None:
            continue
        try:
            tree = ast.parse(text)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for deco in node.decorator_list:
                if _is_route_decorator(deco, methods, receivers):
                    findings.append(
                        Finding(CHECK, relative, deco.lineno,
                                f"route '{node.name}' declared outside the {cfg['routers_dir']} directory")
                    )
    return findings


if __name__ == "__main__":
    raise SystemExit(run_main(CHECK, check))
