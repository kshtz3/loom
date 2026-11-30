"""Resolve a 'package.module:attribute' target for checks that inspect live objects."""
from __future__ import annotations

import importlib
import sys
from pathlib import Path
from typing import Any


class TargetMissing(Exception):
    """The target module does not exist yet, so the check has nothing to inspect."""


def load_target(root: Path, target: str, source_dirs: list[str]) -> Any:
    """Import the module part of target with root-relative source dirs on sys.path.

    Raises TargetMissing when the module (or its top-level package) is not found.
    Any other import error propagates so the caller can report it.
    """
    module_name, _, attribute = target.partition(":")
    added = []
    for directory in source_dirs:
        candidate = str((root / directory).resolve())
        if (root / directory).is_dir() and candidate not in sys.path:
            sys.path.insert(0, candidate)
            added.append(candidate)
    try:
        importlib.invalidate_caches()
        try:
            module = importlib.import_module(module_name)
        except ModuleNotFoundError as exc:
            if exc.name and (module_name == exc.name or module_name.startswith(exc.name + ".")):
                raise TargetMissing(module_name) from exc
            raise
        if not attribute:
            return module
        if not hasattr(module, attribute):
            raise TargetMissing(target)
        return getattr(module, attribute)
    finally:
        for entry in added:
            if entry in sys.path:
                sys.path.remove(entry)
