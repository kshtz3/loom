"""Shared helpers for Hygiene_CI checks."""
from __future__ import annotations

import os
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterator

LIMITS_PATH = Path(__file__).resolve().parent / "limits.toml"


@dataclass(frozen=True)
class Finding:
    check: str
    path: str
    line: int
    message: str

    def render(self) -> str:
        return f"{self.path}:{self.line}: [{self.check}] {self.message}"


def load_limits(path: Path | None = None) -> dict:
    with open(path or LIMITS_PATH, "rb") as handle:
        return tomllib.load(handle)


def rel(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def iter_files(root: Path, limits: dict, suffixes: list[str] | None = None) -> Iterator[Path]:
    """Yield files under root, pruning excluded directories, sorted for stable output."""
    excluded = set(limits["general"]["exclude_dirs"])
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in excluded)
        base = Path(dirpath)
        for name in sorted(filenames):
            path = base / name
            if suffixes is not None and path.suffix not in suffixes:
                continue
            yield path


def read_text(path: Path, limits: dict) -> str | None:
    try:
        if path.stat().st_size > limits["general"]["max_text_bytes"]:
            return None
        return path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return None


def run_main(name: str, check: Callable[[Path, dict], list[Finding]], argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    root = Path(args[0]).resolve() if args else Path.cwd()
    findings = check(root, load_limits())
    for finding in findings:
        print(finding.render())
    if findings:
        print(f"{name}: {len(findings)} finding(s)")
        return 1
    return 0
