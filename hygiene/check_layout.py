"""Fail on component folder layouts that break BR-STRUCT-001 (flat docker/src/tests/README shape)."""
from __future__ import annotations

import ast
import fnmatch
import re
from pathlib import Path

from hygiene.common import Finding, iter_files, read_text, rel, run_main

CHECK = "layout"
SNAKE_CASE = re.compile(r"^[a-z0-9_]+$")
PREFIX = re.compile(r"^loom[-_]")


def _components(root: Path, cfg: dict) -> list[Path]:
    prefix = cfg["component_prefix"]
    return [entry for entry in sorted(root.iterdir()) if entry.is_dir() and entry.name.startswith(prefix)]


def _stripped(name: str) -> str:
    return PREFIX.sub("", name).replace("-", "").replace("_", "")


def _visible(entries: list[Path], limits: dict) -> list[Path]:
    excluded = set(limits["general"]["exclude_dirs"])
    return [entry for entry in entries if entry.name not in excluded]


def _component_entries(root: Path, comp: Path, limits: dict, cfg: dict) -> list[Finding]:
    allowed = set(cfg["component_entries"]) | set(cfg["component_extra_entries"].get(comp.name, []))
    return [
        Finding(CHECK, rel(root, entry), 1, "entry is not part of the flat component layout")
        for entry in _visible(sorted(comp.iterdir()), limits)
        if entry.name not in allowed
    ]


def _readme(root: Path, comp: Path) -> list[Finding]:
    if (comp / "README.md").is_file():
        return []
    return [Finding(CHECK, rel(root, comp), 1, "component is missing its README.md")]


def _doubled_names(root: Path, comp: Path, cfg: dict) -> list[Finding]:
    src = comp / "src"
    if not src.is_dir():
        return []
    banned = {_stripped(comp.name), cfg["legacy_root_package"]}
    findings: list[Finding] = []
    for child in sorted(src.iterdir()):
        if not child.is_dir() or f"{comp.name}/{child.name}" in cfg["approved_doubled"]:
            continue
        if child.name == "__pycache__":
            continue
        if _stripped(child.name) in banned or child.name in banned:
            findings.append(Finding(CHECK, rel(root, child), 1, "folder repeats the component's own name"))
    return findings


def _loose_files(root: Path, comp: Path, cfg: dict) -> list[Finding]:
    src = comp / "src"
    if not src.is_dir():
        return []
    allowed = set(cfg["entrypoints"]) | set(cfg["extra_entrypoints"].get(comp.name, []))
    return [
        Finding(CHECK, rel(root, child), 1, "loose non-entrypoint file in src/ root")
        for child in sorted(src.iterdir())
        if child.is_file() and child.name not in allowed
    ]


def _manifests(root: Path, comp: Path, limits: dict, cfg: dict) -> list[Finding]:
    patterns = cfg["manifest_patterns"]
    found = [path for path in iter_files(comp, limits)
             if any(fnmatch.fnmatch(path.name, pattern) for pattern in patterns)]
    if comp.name in cfg["no_manifest_components"]:
        return [Finding(CHECK, rel(root, path), 1, "component must not carry a dependency manifest")
                for path in found]
    return [Finding(CHECK, rel(root, path), 1, "second dependency manifest for the same component")
            for path in found[1:]]


def _dockerfiles(root: Path, comp: Path, limits: dict) -> list[Finding]:
    found = [path for path in iter_files(comp, limits) if path.name.startswith("Dockerfile")]
    expected = comp / "docker" / "Dockerfile"
    findings = [Finding(CHECK, rel(root, path), 1, "Dockerfile must live at <component>/docker/Dockerfile")
                for path in found if path != expected]
    return findings


def _is_reexport_only(text: str) -> bool:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return False
    imports = 0
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            imports += 1
        elif not _is_docstring_or_all(node):
            return False
    return imports > 0


def _is_docstring_or_all(node: ast.stmt) -> bool:
    if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
        return True
    if isinstance(node, ast.Assign):
        return all(isinstance(target, ast.Name) and target.id == "__all__" for target in node.targets)
    return False


def _shims(root: Path, comp: Path, limits: dict) -> list[Finding]:
    src = comp / "src"
    if not src.is_dir():
        return []
    findings: list[Finding] = []
    for path in iter_files(src, limits, [".py"]):
        if path.name == "__init__.py" and _is_reexport_only(read_text(path, limits) or ""):
            findings.append(Finding(CHECK, rel(root, path), 1, "__init__.py only re-exports other modules"))
    return findings


def _naming(root: Path, comp: Path, limits: dict, cfg: dict) -> list[Finding]:
    findings: list[Finding] = []
    if "_" in comp.name:
        findings.append(Finding(CHECK, rel(root, comp), 1, "component folder must be kebab-case"))
    src = comp / "src"
    if not src.is_dir() or comp.name in cfg["kebab_source_components"]:
        return findings
    for path in sorted(src.rglob("*")):
        stem = path.name.split(".")[0] if path.is_file() else path.name
        if path.name == "__pycache__" or (path.is_file() and path.suffix != ".py"):
            continue
        if not SNAKE_CASE.match(stem):
            findings.append(Finding(CHECK, rel(root, path), 1, "python module or package must be snake_case"))
    findings.extend(_package_word_boundaries(root, comp, src))
    return findings


def _package_word_boundaries(root: Path, comp: Path, src: Path) -> list[Finding]:
    expected = comp.name.replace("-", "_")
    findings: list[Finding] = []
    for child in sorted(src.iterdir()):
        if child.is_dir() and child.name.replace("_", "-") == comp.name and child.name != expected:
            findings.append(Finding(CHECK, rel(root, child), 1,
                                    f"package name and component name disagree on word boundaries ({expected})"))
    return findings


def _depth(root: Path, comp: Path, limits: dict, cfg: dict) -> list[Finding]:
    src = comp / "src"
    if not src.is_dir():
        return []
    limit = cfg["max_src_dir_depth"]
    return [
        Finding(CHECK, rel(root, path), 1, f"path nests more than {limit} directories below src/")
        for path in iter_files(src, limits)
        if len(path.relative_to(src).parts) - 1 > limit
    ]


def _scripts(root: Path, cfg: dict) -> list[Finding]:
    scripts = root / "scripts"
    if not scripts.is_dir():
        return []
    findings: list[Finding] = []
    for entry in sorted(scripts.iterdir()):
        allowed = cfg["scripts_allow_dirs"] if entry.is_dir() else cfg["scripts_allow_files"]
        if entry.name not in allowed and entry.name != "__pycache__":
            findings.append(Finding(CHECK, rel(root, entry), 1, "script is outside the approved scripts layout"))
    return findings


def check(root: Path, limits: dict) -> list[Finding]:
    cfg = limits["layout"]
    findings = _scripts(root, cfg)
    for comp in _components(root, cfg):
        findings.extend(_component_entries(root, comp, limits, cfg))
        findings.extend(_readme(root, comp))
        findings.extend(_doubled_names(root, comp, cfg))
        findings.extend(_loose_files(root, comp, cfg))
        findings.extend(_manifests(root, comp, limits, cfg))
        findings.extend(_dockerfiles(root, comp, limits))
        findings.extend(_shims(root, comp, limits))
        findings.extend(_naming(root, comp, limits, cfg))
        findings.extend(_depth(root, comp, limits, cfg))
    return findings


if __name__ == "__main__":
    raise SystemExit(run_main(CHECK, check))
