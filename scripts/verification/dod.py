#!/usr/bin/env python3
"""Pre-completion gate: the Definition of Done in one command (Requirement 52.6).

Runs, in order and without stopping at the first failure: the Hygiene_CI checks and their unit
tests, the host test suites, the loom-api and loom-gateway suites inside their containers, the loom-agent suite in a throwaway
container built from its image, and the SonarQube quality gate scan. Exits 0 only when every step passes. Run it before reporting any task complete.

Usage: python scripts/verification/dod.py [--skip-sonar]
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PY = sys.executable
SONAR_SCAN = "scripts/verification/sonar_scan.py"

# The hygiene route check imports the loom-api app, whose settings refuse to load without these.
# Throwaway values for that import only; the real .env is never read or printed.
HYGIENE_ENV = {
    "LOOM_DATABASE_URL": "sqlite+pysqlite:///./hygiene-check.db",
    "LOOM_API_TOKEN": "hygiene-operator-token-0001",
    "LOOM_RUNNER_TOKEN": "hygiene-runner-token-0001",
}

HYGIENE_BOOT = (f"import os, runpy; os.environ.update({HYGIENE_ENV!r}); "
                "runpy.run_module('hygiene.run_all', run_name='__main__')")

# Repository tests split by where they can import their code. The host group imports scripts and uses
# tests/security/component_paths.py to load one component at a time; the container group imports
# loom-api modules and runs inside loom-api against loom_test only (run_repo_tests.sh refuses otherwise).
HOST_REPO_TESTS = ("tests/security", "tests/acceptance/test_wave_contracts.py", "tests/acceptance/test_evidence.py",
                   "tests/acceptance/test_chaos_live.py", "tests/test_backup_tooling.py",
                   "tests/test_sonar_bootstrap.py", "tests/test_sonar_gate.py")
HOST_REPO_PATHS = ("scripts", "scripts/verification", "tests/security", "tests/acceptance")
# Hypothesis writes its example database to ./.hypothesis by default, which the root-files hygiene check
# rejects on the next run. Keep it under the temp directory instead.
HOST_HYPOTHESIS_DIR = str(Path(tempfile.gettempdir()) / "loom-dod-hypothesis")
HOST_REPO_BOOT = ("import os, sys; "
                  f"os.environ['HYPOTHESIS_STORAGE_DIRECTORY'] = {HOST_HYPOTHESIS_DIR!r}; "
                  "import pytest; "
                  f"sys.path[:0] = [{', '.join(repr(str(REPO / p)) for p in HOST_REPO_PATHS)}]; "
                  f"sys.exit(pytest.main([*{list(HOST_REPO_TESTS)!r}, '-q', '-p', 'no:cacheprovider', "
                  f"'--basetemp', {str(Path(tempfile.gettempdir()) / 'loom-dod-repo-tests')!r}]))")
CONTAINER_REPO_DIR = "/tmp/repo-tests"
CONTAINER_REPO_STEP: tuple[list[str], ...] = (
    ["docker", "exec", "loom-api", "sh", "-c", f"rm -rf {CONTAINER_REPO_DIR} && mkdir -p {CONTAINER_REPO_DIR}"],
    ["docker", "cp", "tests/.", f"loom-api:{CONTAINER_REPO_DIR}/"],
    ["docker", "cp", "scripts/verification/run_repo_tests.sh", "loom-api:/tmp/run_repo_tests.sh"],
    ["docker", "exec", "-e", "LOOM_ACCEPTANCE_EVIDENCE_DIR=/tmp/acceptance-evidence", "loom-api", "sh",
     "/tmp/run_repo_tests.sh", ".", *(f"--ignore={t[len('tests/'):]}" for t in HOST_REPO_TESTS)],
)

STEPS: tuple[tuple[str, list[str] | tuple[list[str], ...]], ...] = (
    ("Hygiene checks", [PY, "-c", HYGIENE_BOOT]),
    ("Hygiene unit tests", [PY, "-m", "pytest", "hygiene/tests", "-q", "-p", "no:cacheprovider"]),
    ("Repository tests (host)", [PY, "-c", HOST_REPO_BOOT]),
    ("Repository tests (loom-api container)", CONTAINER_REPO_STEP),
    ("Runner unit tests", [PY, "-m", "unittest", "discover", "-s", "scripts/automation/tests"]),
    ("loom-api tests", ["docker", "exec", "loom-api", "python", "-m", "pytest", "/app/tests", "-q",
                        "-p", "no:cacheprovider"]),
    ("loom-gateway tests", ["docker", "exec", "loom-gateway", "python", "-m", "pytest", "/app/tests", "-q",
                            "-p", "no:cacheprovider"]),
    ("loom-agent tests", [PY, SONAR_SCAN, "--image-tests", "loom-agent"]),
    ("loom-mcp tests", [PY, SONAR_SCAN, "--image-tests", "loom-mcp"]),
    ("Sonar quality gate", [PY, SONAR_SCAN]),
)


def run_step(name: str, cmd: list[str] | tuple[list[str], ...]) -> bool:
    """Run one step from the repository root, streaming its output. True when it exits 0.

    A tuple holds several commands that run in order; the step stops at the first that fails.
    """
    print(f"\n=== {name} ===", flush=True)
    for command in (cmd if isinstance(cmd, tuple) else (cmd,)):
        try:
            if subprocess.run(command, cwd=REPO, check=False).returncode != 0:
                return False
        except OSError as err:
            print(f"cannot run {command[0]}: {err}", file=sys.stderr)
            return False
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--skip-sonar", action="store_true",
                        help="local iteration only; a task is not done until the Sonar step passes")
    args = parser.parse_args(argv)
    steps = [s for s in STEPS if not (args.skip_sonar and s[0] == "Sonar quality gate")]
    results = [(name, run_step(name, cmd)) for name, cmd in steps]
    print("\n=== Definition of Done summary ===")
    for name, ok in results:
        print(f"{'PASS' if ok else 'FAIL'}  {name}")
    failed = [name for name, ok in results if not ok]
    if failed:
        print(f"{len(failed)} of {len(results)} steps failed.", file=sys.stderr)
        return 1
    print(f"All {len(results)} steps passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
