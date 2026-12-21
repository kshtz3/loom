"""Fail when a direct dependency has no row in the dependency register (Requirement 39.4)."""
from __future__ import annotations

import fnmatch
import json
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from hygiene.common import Finding, iter_files, read_text, rel, run_main

CHECK = "dependency-register"
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*")
_SEPARATOR = re.compile(r"^[\s:|-]+$")


@dataclass(frozen=True)
class RegisterRow:
    name: str
    version: str
    license: str
    purpose: str
    decision: str
    line: int


def normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name.strip().strip("`").lower())


def parse_register(text: str) -> list[RegisterRow]:
    """Parse the markdown table. The header row and the separator row are skipped."""
    rows: list[RegisterRow] = []
    for number, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped.startswith("|") or _SEPARATOR.match(stripped):
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if len(cells) != 5 or cells[0].lower() == "name":
            continue
        rows.append(RegisterRow(normalize(cells[0]), cells[1].strip("`"), cells[2].strip("`"),
                                cells[3], cells[4].strip("`").lower(), number))
    return rows


def _requirement_name(spec: str) -> str | None:
    spec = spec.split("#", 1)[0].strip()
    if not spec or spec.startswith("-") or "://" in spec.split(";")[0].split("@")[0]:
        return None
    match = _NAME.match(spec)
    return normalize(match.group(0)) if match else None


def _line_of(text: str, needle: str) -> int:
    for number, line in enumerate(text.splitlines(), start=1):
        if needle in line:
            return number
    return 1


def _from_requirements(text: str) -> list[tuple[str, int]]:
    found = []
    for number, line in enumerate(text.splitlines(), start=1):
        name = _requirement_name(line)
        if name:
            found.append((name, number))
    return found


def _from_package_json(text: str) -> list[tuple[str, int]]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return []
    names: list[str] = []
    for key in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
        names.extend(data.get(key, {}))
    return [(normalize(name), _line_of(text, f'"{name}"')) for name in names]


def _from_pyproject(text: str) -> list[tuple[str, int]]:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return []
    specs = list(data.get("project", {}).get("dependencies", []))
    for group in data.get("project", {}).get("optional-dependencies", {}).values():
        specs.extend(group)
    for group in data.get("dependency-groups", {}).values():
        specs.extend(item for item in group if isinstance(item, str))
    found = []
    for spec in specs:
        name = _requirement_name(spec)
        if name:
            found.append((name, _line_of(text, spec)))
    return found


def _from_cargo_toml(text: str) -> list[tuple[str, int]]:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return []
    names: list[str] = []
    for section in ("dependencies", "dev-dependencies", "build-dependencies"):
        section_data = data.get(section, {})
        if isinstance(section_data, dict):
            names.extend(section_data.keys())
    return [(normalize(name), _line_of(text, name)) for name in names]


def collect_dependencies(root: Path, limits: dict) -> list[tuple[str, str, int]]:
    """Return (relative path, normalized name, line) for every direct dependency."""
    cfg = limits["dependency_register"]
    kinds = [
        (cfg["python_requirement_files"], _from_requirements),
        (cfg["package_json_files"], _from_package_json),
        (cfg["pyproject_files"], _from_pyproject),
        (cfg.get("cargo_toml_files", []), _from_cargo_toml),
    ]
    found = []
    for path in iter_files(root, limits):
        for patterns, parser in kinds:
            if any(fnmatch.fnmatch(path.name, pattern) for pattern in patterns):
                text = read_text(path, limits)
                for name, line in parser(text or ""):
                    found.append((rel(root, path), name, line))
    return found


def check(root: Path, limits: dict) -> list[Finding]:
    cfg = limits["dependency_register"]
    register_path = root / cfg["register"]
    if not register_path.is_file():
        return [Finding(CHECK, cfg["register"], 1, "dependency register file is missing")]
    rows = parse_register(register_path.read_text(encoding="utf-8"))
    findings: list[Finding] = []
    for row in rows:
        if row.decision not in cfg["decisions"]:
            findings.append(Finding(CHECK, cfg["register"], row.line,
                                    f"'{row.name}' has unknown decision '{row.decision}'"))
    by_name = {row.name: row for row in rows}
    for path, name, line in collect_dependencies(root, limits):
        row = by_name.get(name)
        if row is None:
            findings.append(Finding(CHECK, path, line, f"dependency '{name}' has no register row"))
        elif row.decision == "avoid":
            findings.append(Finding(CHECK, path, line, f"dependency '{name}' has decision 'avoid'"))
    return findings


if __name__ == "__main__":
    raise SystemExit(run_main(CHECK, check))
