"""Fixture tests for the dependency register, license scan and legacy-name checks."""
from __future__ import annotations

from pathlib import Path

import pytest

from hygiene import check_dependency_register, check_layering, check_legacy_name, check_licenses
from hygiene.common import load_limits

LEGACY = "Con" + "ductor"
HEADER = "| Name | Version | License | Purpose | Decision |\n|---|---|---|---|---|\n"


@pytest.fixture
def limits() -> dict:
    return load_limits()


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def setup_policy(root: Path, rows: str) -> None:
    write(root, ".agents/DEPENDENCY_REGISTER.md", "# Register\n\n" + HEADER + rows)
    write(root, ".agents/approved_licenses.txt", "# comment\n\nMIT\nApache-2.0\n")


def test_dependency_register_passes_when_every_dependency_has_a_row(tmp_path, limits):
    setup_policy(tmp_path, "| FastAPI | 0.115.12 | MIT | web | adopt |\n| uvicorn | 0.34.2 | BSD-3-Clause | server | adopt |\n")
    write(tmp_path, "svc/requirements.txt", "# pins\nfastapi==0.115.12\nuvicorn[standard]==0.34.2\n-r other.txt\n")
    assert check_dependency_register.check(tmp_path, limits) == []


def test_dependency_register_fails_on_missing_row_with_file_and_line(tmp_path, limits):
    setup_policy(tmp_path, "| fastapi | 0.115.12 | MIT | web | adopt |\n")
    write(tmp_path, "svc/requirements.txt", "fastapi==0.115.12\nhttpx>=0.28\n")
    found = check_dependency_register.check(tmp_path, limits)
    assert [(f.path, f.line) for f in found] == [("svc/requirements.txt", 2)]


def test_dependency_register_reads_package_json_and_pyproject(tmp_path, limits):
    setup_policy(tmp_path, "")
    write(tmp_path, "ui/package.json", '{\n  "devDependencies": {\n    "left-pad": "1.0.0"\n  }\n}\n')
    write(tmp_path, "pyproject.toml", '[project]\nname = "x"\ndependencies = ["Some_Pkg>=1"]\n')
    found = {(f.path, f.message) for f in check_dependency_register.check(tmp_path, limits)}
    assert ("ui/package.json", "dependency 'left-pad' has no register row") in found
    assert ("pyproject.toml", "dependency 'some-pkg' has no register row") in found


def test_dependency_register_rejects_avoided_package_and_missing_register(tmp_path, limits):
    assert len(check_dependency_register.check(tmp_path, limits)) == 1
    setup_policy(tmp_path, "| badpkg | n/a | n/a | considered | avoid |\n")
    write(tmp_path, "requirements.txt", "badpkg==1\n")
    found = check_dependency_register.check(tmp_path, limits)
    assert len(found) == 1 and "avoid" in found[0].message


def test_license_scan_pass_and_fail(tmp_path, limits):
    setup_policy(tmp_path, "| a | 1 | MIT | x | adopt |\n| b | n/a | GPL-3.0-only | x | avoid |\n")
    assert check_licenses.check(tmp_path, limits) == []
    setup_policy(tmp_path, "| a | 1 | MIT | x | adopt |\n| c | 2 | GPL-3.0-only | x | adapt |\n")
    found = check_licenses.check(tmp_path, limits)
    assert [(f.path, f.line) for f in found] == [(".agents/DEPENDENCY_REGISTER.md", 6)]


def test_legacy_name_pass_and_fail(tmp_path, limits):
    write(tmp_path, "CHANGELOG.md", f"renamed from {LEGACY}\n")
    write(tmp_path, "src/ok.py", "x = 1\n")
    assert check_legacy_name.check(tmp_path, limits) == []
    write(tmp_path, "src/bad.py", f"x = 1\nname = '{LEGACY.upper()}'\n")
    write(tmp_path, f"{LEGACY.lower()}-core/a.py", "y = 2\n")
    write(tmp_path, f"{LEGACY.lower()}-core/b.py", "y = 3\n")
    found = {(f.path, f.line) for f in check_legacy_name.check(tmp_path, limits)}
    assert found == {("src/bad.py", 2), (f"{LEGACY.lower()}-core", 1)}


def test_layering_matches_architecture_layers(tmp_path, limits):
    write(tmp_path, "loom/config.py", "import os\n")
    write(tmp_path, "loom/lib/db.py", "from loom import config\n")
    write(tmp_path, "loom/models/m.py", "from loom.lib import db\n")
    write(tmp_path, "loom/registry/r.py", "from loom.models import m\nfrom loom.events import bus\n")
    write(tmp_path, "loom/orchestrator/o.py", "from loom.registry import r\n")
    write(tmp_path, "loom/routers/x.py", "from loom.orchestrator import o\nfrom loom import scheduler\n")
    write(tmp_path, "loom-common/src/loom_common/e.py", "import json\n")
    assert check_layering.check(tmp_path, limits) == []
    write(tmp_path, "loom/config.py", "from loom.lib import db\n")
    write(tmp_path, "loom/registry/bad.py", "from loom.orchestrator import o\n")
    write(tmp_path, "loom/events/bad.py", "from loom import routers\n")
    write(tmp_path, "loom/orchestrator/bad.py", "from loom import scheduler\n")
    write(tmp_path, "loom-common/src/loom_common/bad.py", "from loom.lib import db\n")
    found = {f.path for f in check_layering.check(tmp_path, limits)}
    assert found == {
        "loom/config.py", "loom/registry/bad.py", "loom/events/bad.py",
        "loom/orchestrator/bad.py", "loom-common/src/loom_common/bad.py",
    }

def test_legacy_name_allows_only_old_environment_variable_names(tmp_path, limits):
    name = LEGACY.lower()
    write(tmp_path, "docker-compose.yml", f"{name.upper()}_API_URL: x\n")
    assert check_legacy_name.check(tmp_path, limits) == []
    write(tmp_path, "src/prose.py", f'"""Welcome to {LEGACY.title()}."""\n')
    write(tmp_path, f"{name}-api/a.py", "y = 1\n")
    write(tmp_path, "src/imp.py", f"from {name}.config import x\n")
    found = {(f.path, f.line) for f in check_legacy_name.check(tmp_path, limits)}
    assert found == {("src/prose.py", 1), (f"{name}-api", 1), ("src/imp.py", 1)}