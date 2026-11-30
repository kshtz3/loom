"""Passing and failing fixture tests for each Hygiene_CI check."""
from __future__ import annotations

from pathlib import Path

import pytest

from hygiene import (
    check_dashes,
    check_env_access,
    check_file_length,
    check_function_length,
    check_layering,
    check_root_files,
    check_routes,
)
from hygiene.common import load_limits

EM = chr(0x2014)
EN = chr(0x2013)


@pytest.fixture
def limits() -> dict:
    data = load_limits()
    data["file_length"]["max_lines"] = 10
    data["function_length"]["max_lines"] = 5
    return data


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_limits_file_has_every_section():
    data = load_limits()
    for key in ("general", "root", "file_length", "function_length", "env_access", "routes", "layering"):
        assert key in data


def test_dashes_pass_and_fail(tmp_path, limits):
    write(tmp_path, "ok.md", "plain - hyphen only\n")
    assert check_dashes.check(tmp_path, limits) == []
    write(tmp_path, "docs/bad.md", f"line one\nbad {EM} here\nalso {EN} there\n")
    found = check_dashes.check(tmp_path, limits)
    assert [(f.path, f.line) for f in found] == [("docs/bad.md", 2), ("docs/bad.md", 3)]


def test_root_files_pass_and_fail(tmp_path, limits):
    write(tmp_path, "README.md", "x")
    (tmp_path / "hygiene").mkdir()
    assert check_root_files.check(tmp_path, limits) == []
    write(tmp_path, "stray.txt", "x")
    (tmp_path / "junkdir").mkdir()
    names = sorted(f.path for f in check_root_files.check(tmp_path, limits))
    assert names == ["junkdir", "stray.txt"]


def test_file_length_pass_and_fail(tmp_path, limits):
    write(tmp_path, "short.py", "x = 1\n" * 10)
    assert check_file_length.check(tmp_path, limits) == []
    write(tmp_path, "long.py", "x = 1\n" * 11)
    found = check_file_length.check(tmp_path, limits)
    assert [f.path for f in found] == ["long.py"]


def test_function_length_pass_and_fail(tmp_path, limits):
    write(tmp_path, "ok.py", "def f():\n    return 1\n")
    assert check_function_length.check(tmp_path, limits) == []
    body = "\n".join(f"    a{i} = {i}" for i in range(6))
    write(tmp_path, "bad.py", f"x = 0\ndef big():\n{body}\n")
    found = check_function_length.check(tmp_path, limits)
    assert [(f.path, f.line) for f in found] == [("bad.py", 2)]


def test_env_access_pass_and_fail(tmp_path, limits):
    write(tmp_path, "loom-api/src/config.py", "import os\nX = os.environ.get('A')\n")
    write(tmp_path, "loom-api/src/ok.py", "import config\n")
    assert check_env_access.check(tmp_path, limits) == []
    write(tmp_path, "loom-api/src/bad.py", "import os\nA = os.getenv('A')\nB = os.environ['B']\n")
    write(tmp_path, "loom-api/src/bad2.py", "from os import environ\nfrom os import getenv\n")
    found = {(f.path, f.line) for f in check_env_access.check(tmp_path, limits)}
    assert found == {("loom-api/src/bad.py", 2), ("loom-api/src/bad.py", 3), ("loom-api/src/bad2.py", 1), ("loom-api/src/bad2.py", 2)}


def test_routes_pass_and_fail(tmp_path, limits):
    write(tmp_path, "loom/routers/items.py", "@router.get('/x')\ndef items():\n    return 1\n")
    write(tmp_path, "loom/util.py", "def helper():\n    return 1\n")
    assert check_routes.check(tmp_path, limits) == []
    write(tmp_path, "loom/main.py", "@app.post('/y')\nasync def y():\n    return 1\n")
    found = check_routes.check(tmp_path, limits)
    assert [(f.path, f.line) for f in found] == [("loom/main.py", 1)]


def test_layering_pass_and_fail(tmp_path, limits):
    write(tmp_path, "loom/routers/a.py", "from loom.lib import db\n")
    write(tmp_path, "loom/lib/b.py", "import json\nfrom loom import config\n")
    assert check_layering.check(tmp_path, limits) == []
    write(tmp_path, "loom/lib/bad.py", "import json\nfrom loom.routers import a\n")
    write(tmp_path, "loom/models/bad.py", "from ..orchestrator import chat\nfrom .. import routers\n")
    found = {(f.path, f.line) for f in check_layering.check(tmp_path, limits)}
    assert found == {("loom/lib/bad.py", 2), ("loom/models/bad.py", 1), ("loom/models/bad.py", 2)}
