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

STEPS: tuple[tuple[str, list[str]], ...] = (
    ("Hygiene checks", [PY, "-c", HYGIENE_BOOT]),
    ("Hygiene unit tests", [PY, "-m", "pytest", "hygiene/tests", "-q", "-p", "no:cacheprovider"]),
    ("Repository tests", [PY, "-m", "pytest", "tests", "-q", "-p", "no:cacheprovider"]),
    ("Runner unit tests", [PY, "-m", "unittest", "discover", "-s", "scripts/automation/tests"]),
    ("loom-api tests", ["docker", "exec", "loom-api", "python", "-m", "pytest", "/app/tests", "-q",
                        "-p", "no:cacheprovider"]),
    ("loom-gateway tests", ["docker", "exec", "loom-gateway", "python", "-m", "pytest", "/app/tests", "-q",
                            "-p", "no:cacheprovider"]),
    ("loom-agent tests", [PY, SONAR_SCAN, "--image-tests", "loom-agent"]),
    ("Sonar quality gate", [PY, SONAR_SCAN]),
)


def run_step(name: str, cmd: list[str]) -> bool:
    """Run one step from the repository root, streaming its output. True when it exits 0."""
    print(f"\n=== {name} ===", flush=True)
    try:
        return subprocess.run(cmd, cwd=REPO, check=False).returncode == 0
    except OSError as err:
        print(f"cannot run {cmd[0]}: {err}", file=sys.stderr)
        return False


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
