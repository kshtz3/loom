"""Import isolation for the security suite.

Components share top-level module names (`config`, `lib`, `tools`, `models`), so one interpreter cannot
import two of them side by side. `use()` drops every cached module that belongs to a component source
tree, then puts only the requested trees on `sys.path`. A test module calls it once, before its imports.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
COMPONENTS = ("loom-agent", "loom-api", "loom-common", "loom-gateway", "loom-mcp")

# Throwaway values so that component config modules can be imported on the host. Never real secrets.
FAKE_ENV = {
    "LOOM_DATABASE_URL": "sqlite+pysqlite:///./security-suite.db",
    "LOOM_API_TOKEN": "security-operator-token-0001",
    "LOOM_RUNNER_TOKEN": "security-runner-token-0001",
}


def _source_dir(component: str) -> Path:
    return REPO_ROOT / component / "src"


def _top_level_names() -> set[str]:
    names: set[str] = set()
    for component in COMPONENTS:
        source = _source_dir(component)
        if source.is_dir():
            names.update(p.stem for p in source.iterdir() if p.suffix == ".py" or (p / "__init__.py").exists())
    return names


def use(*components: str) -> None:
    """Make `components` the only importable component source trees."""
    patch = pytest.MonkeyPatch()  # process-wide on purpose: component config modules read these at import
    for key, value in FAKE_ENV.items():
        patch.setenv(key, value)
    owned = {str(_source_dir(c)) for c in COMPONENTS}
    sys.path[:] = [entry for entry in sys.path if entry not in owned]
    names = _top_level_names()
    for module in list(sys.modules):
        if module.split(".")[0] in names:
            del sys.modules[module]
    for component in reversed(components):
        sys.path.insert(0, str(_source_dir(component)))
