#!/usr/bin/env python3
"""Run the SonarQube quality gate for every Loom component (Requirement 52).

Steps: start or reuse the Sonar Compose profile, wait for it to be UP, provision the "Loom" quality
gate idempotently, run each component's tests with coverage inside the component's own container
(a throwaway Node container for loom-console, whose nginx image has no Node runtime),
run the sonarsource/sonar-scanner-cli image once per sonar-project.properties, poll the gate result
and exit non-zero naming each failing component and failed condition.

LOOM_SONAR_TOKEN is read from the environment or the repository .env. It is passed to the scanner
through the container environment and never appears on a command line or in output.

Routine scans authenticate only with that token (user "loom-ci", least privilege). The admin password
is used solely by the one-time flag --bootstrap-ci-user, which also stores the new token in .env.

Usage: python scripts/verification/sonar_scan.py [--components loom-api ...] [--skip-coverage]
       python scripts/verification/sonar_scan.py --bootstrap-ci-user
"""
from __future__ import annotations

import argparse
import base64
import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sonar_bootstrap import bootstrap_ci_user, ensure_admin_secret  # noqa: E402
from sonar_gate import (  # noqa: E402
    GATE_NAME, build_properties, format_failure, parse_gate_status, parse_task_id,
    plan_gate_changes, rewrite_coverage_xml, summarize_issues, wait_for,
)

REPO = Path(__file__).resolve().parents[2]
COMPOSE_FILE = "docker-compose.sonar.yml"
SCANNER_IMAGE = "sonarsource/sonar-scanner-cli:latest"
SONAR_NETWORK = "loom_sonar_net"
SONAR_HOST_URL = "http://sonarqube:9000"
COMPONENTS = ("loom-api", "loom-mcp", "loom-gateway", "loom-agent", "loom-common", "loom-console")
PYTHON_CONTAINERS = {"loom-api": "loom-api", "loom-gateway": "loom-gateway"}
# Components with no container of their own: tests run in the container whose image copies their source.
HOSTED_PYTHON_COMPONENTS = {"loom-common": "loom-api"}
HOSTED_TEST_DIR = "/tmp/{component}-tests"
NODE_TEST_IMAGES = {"loom-console": "node:22-alpine"}
# Components that run no long-lived service: tests run in a throwaway container built from the
# `test` stage of the component's own Dockerfile (same base and source as the shipped image).
IMAGE_TEST_COMPONENTS = {"loom-agent": "loom-agent-tests:local", "loom-mcp": "loom-mcp-tests:local"}
# Suites that also import repository-level code (the loom-mcp tests run hygiene.check_mcp_docs against
# the checkout). Only the listed folders are mounted, read-only, at /repo; .env and the rest stay out.
REPO_MOUNTED_TESTS = {"loom-mcp": ("loom-mcp", "loom-common", "hygiene")}
REPO_MOUNT = "/repo"
CONTAINER_ROOT = "/app"


@contextlib.contextmanager
def shared_tmpdir():
    """A temp directory Docker Desktop can bind-mount.

    `tempfile.TemporaryDirectory` creates an owner-only directory on Windows (Python 3.13), which the
    Docker daemon cannot read ("Access is denied"). A plain `mkdir` inherits the normal ACL.
    """
    path = Path(tempfile.gettempdir()) / f"loom-sonar-{uuid.uuid4().hex}"
    path.mkdir()
    try:
        yield str(path)
    finally:
        shutil.rmtree(path, ignore_errors=True)

def _env_file_value(key: str) -> str:
    env_file = REPO / ".env"
    if not env_file.is_file():
        return ""
    for line in env_file.read_text(encoding="utf-8").splitlines():
        name, _, value = line.strip().partition("=")
        if name.strip() == key:
            return value.strip().strip('"').strip("'")
    return ""


def read_setting(key: str, default: str = "") -> str:
    return os.environ.get(key) or _env_file_value(key) or default


class SonarApi:
    """Minimal Sonar web API client using token Basic auth."""

    def __init__(self, base_url: str, user: str, secret: str = "") -> None:
        self.base_url = base_url.rstrip("/")
        raw = base64.b64encode(f"{user}:{secret}".encode()).decode()
        self._auth = f"Basic {raw}"

    def call(self, path: str, params: dict | None = None, post: bool = False) -> dict:
        data = urllib.parse.urlencode(params or {})
        url = f"{self.base_url}/{path}"
        request = urllib.request.Request(url if post else f"{url}?{data}",
                                         data=data.encode() if post else None, method="POST" if post else "GET")
        request.add_header("Authorization", self._auth)
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                body = response.read().decode("utf-8")
        except urllib.error.HTTPError as err:
            detail = err.read().decode("utf-8", "replace")[:300]
            raise RuntimeError(f"Sonar API {path} returned {err.code}: {detail}") from None
        return json.loads(body) if body.strip() else {}


def run(cmd: list[str], env: dict | None = None, cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, env=env, cwd=cwd, capture_output=True, text=True, check=False)


def start_sonar() -> None:
    result = run(["docker", "compose", "-f", COMPOSE_FILE, "up", "-d"], cwd=REPO)
    if result.returncode != 0:
        raise RuntimeError(f"cannot start the Sonar profile: {result.stderr.strip()[:400]}")


def wait_until_up(base_url: str, attempts: int = 60) -> None:
    def is_up() -> bool:
        try:
            with urllib.request.urlopen(f"{base_url}/api/system/status", timeout=5) as response:
                return json.loads(response.read()).get("status") == "UP"
        except (OSError, ValueError):
            return False
    if not wait_for(is_up, attempts, lambda: time.sleep(5)):
        raise RuntimeError("SonarQube did not reach status UP in time")


def ensure_project(api: SonarApi, key: str) -> None:
    """Create the project directly (Create Projects permission only); an existing key counts as success."""
    try:
        api.call("api/projects/create", {"project": key, "name": key}, post=True)
    except RuntimeError as err:
        if "already exists" not in str(err):
            raise


def provision_gate(api: SonarApi, projects: list[str]) -> None:
    """Create the Loom gate when missing, align its conditions, make it default, assign projects."""
    existing = api.call("api/qualitygates/list").get("qualitygates", [])
    if not any(item.get("name") == GATE_NAME for item in existing):
        api.call("api/qualitygates/create", {"name": GATE_NAME}, post=True)
    shown = api.call("api/qualitygates/show", {"name": GATE_NAME})
    endpoints = {"create": "create_condition", "update": "update_condition", "delete": "delete_condition"}
    for action, params in plan_gate_changes(shown.get("conditions", [])):
        api.call(f"api/qualitygates/{endpoints[action]}", params, post=True)
    api.call("api/qualitygates/set_as_default", {"name": GATE_NAME}, post=True)
    for key in projects:
        ensure_project(api, key)
        api.call("api/qualitygates/select", {"projectKey": key, "gateName": GATE_NAME}, post=True)


def _copy_out(container: str, source: str, target: Path) -> bool:
    return run(["docker", "cp", f"{container}:{source}", str(target)]).returncode == 0


def _stage_hosted_tests(component: str, container: str) -> tuple[bool, str]:
    """Copy a hosted component's tests into the host container (never into its image build)."""
    target = HOSTED_TEST_DIR.format(component=component)
    run(["docker", "exec", container, "rm", "-rf", target])
    copied = run(["docker", "cp", str(REPO / component / "tests"), f"{container}:{target}"])
    return copied.returncode == 0, copied.stderr.strip()[:300]


def python_coverage(component: str) -> tuple[bool, str]:
    """Run pytest with coverage inside the component container and copy a host-relative coverage.xml.

    loom-common has no container of its own. Its source is already copied into the loom-api image
    (COPY loom-common/src /app/src), so its tests are copied into that running container and run
    there, measuring only /app/src/loom_common.
    """
    hosted = component in HOSTED_PYTHON_COMPONENTS
    container = HOSTED_PYTHON_COMPONENTS[component] if hosted else PYTHON_CONTAINERS[component]
    report = f"/tmp/coverage-{component}.xml"
    tests_dir, cov_target, prefix = "tests", f"{CONTAINER_ROOT}/src", "src"
    if hosted:
        staged, error = _stage_hosted_tests(component, container)
        if not staged:
            return False, f"cannot copy tests into {container}. {error}"
        tests_dir = HOSTED_TEST_DIR.format(component=component)
        package = component.replace("-", "_")
        cov_target = f"{CONTAINER_ROOT}/src/{package}"
        prefix = f"src/{package}"
    # Non-root service images (loom-gateway) cannot write the data file into /app, so it goes to /tmp.
    test = run(["docker", "exec", "-e", "COVERAGE_FILE=/tmp/.coverage", "-w", CONTAINER_ROOT, container, "python", "-m", "pytest", tests_dir, "-q",
                f"--cov={cov_target}", f"--cov-report=xml:{report}", "-p", "no:cacheprovider",
                *(["--rootdir", tests_dir] if hosted else [])])
    tail = "\n".join((test.stdout or "").strip().splitlines()[-3:])
    folder = REPO / component
    with shared_tmpdir() as tmp:
        raw = Path(tmp) / "coverage.xml"
        if not _copy_out(container, report, raw):
            return False, f"no coverage report produced. {tail}"
        (folder / "coverage.xml").write_text(rewrite_coverage_xml(raw.read_text(encoding="utf-8"), folder, prefix),
                                             encoding="utf-8")
    return test.returncode == 0, tail


def _image_test_args(component: str, image: str) -> list[str]:
    """`docker run` arguments after the common hardening flags: mounts, image and the pytest command.

    A suite in REPO_MOUNTED_TESTS runs from the read-only /repo mounts, measuring /repo/<component>/src,
    with Hypothesis and pytest temp files under /tmp. Any other suite runs the tests baked into the image.
    """
    cov = ["--cov-report=xml:/tmp/coverage.xml", "-p", "no:cacheprovider"]
    folders = REPO_MOUNTED_TESTS.get(component)
    if not folders:
        return [image, "python", "-m", "pytest", "tests", "-q", f"--cov={CONTAINER_ROOT}/src", *cov]
    mounts = [arg for folder in folders for arg in ("-v", f"{REPO / folder}:{REPO_MOUNT}/{folder}:ro")]
    sources = [f"{REPO_MOUNT}/{folder}/src" for folder in folders if folder.startswith("loom-")]
    python_path = ":".join([*sources, REPO_MOUNT])
    return [*mounts, "-w", REPO_MOUNT, "-e", f"PYTHONPATH={python_path}",
            "-e", "HYPOTHESIS_STORAGE_DIRECTORY=/tmp/hypothesis", image, "python", "-m", "pytest",
            f"{component}/tests", "-q", f"--cov={REPO_MOUNT}/{component}/src", "--basetemp", "/tmp/pytest", *cov]


def run_image_tests(component: str, report_target: Path | None = None) -> tuple[bool, str]:
    """Build the component's `test` image stage and run pytest with coverage in a locked-down container.

    The container has no network (the suites use loopback fakes only), no capabilities, and capped
    memory and pids. The coverage report is copied to `report_target` when one is given.
    """
    image = IMAGE_TEST_COMPONENTS[component]
    built = run(["docker", "build", "--target", "test", "-t", image, "-f", f"{component}/docker/Dockerfile", "."],
                cwd=REPO)
    if built.returncode != 0:
        return False, f"cannot build the {component} test image. {(built.stderr or built.stdout).strip()[-300:]}"
    name = f"{component}-tests-{os.getpid()}"
    try:
        test = run(["docker", "run", "--name", name, "--network", "none", "--cap-drop", "ALL",
                    "--security-opt", "no-new-privileges", "--memory", "512m", "--pids-limit", "256",
                    "-e", "COVERAGE_FILE=/tmp/.coverage", *_image_test_args(component, image)])
        tail = "\n".join((test.stdout or test.stderr or "").strip().splitlines()[-15:])
        if report_target is not None:
            _copy_out(name, "/tmp/coverage.xml", report_target)
    finally:
        run(["docker", "rm", "-f", name])
    return test.returncode == 0, tail


def image_coverage(component: str) -> tuple[bool, str]:
    """Coverage for an image-only component, rewritten to host-relative paths like python_coverage."""
    folder = REPO / component
    with shared_tmpdir() as tmp:
        raw = Path(tmp) / "coverage.xml"
        ok, tail = run_image_tests(component, raw)
        if not raw.is_file():
            return False, f"no coverage report produced. {tail}"
        (folder / "coverage.xml").write_text(rewrite_coverage_xml(raw.read_text(encoding="utf-8"), folder, "src"),
                                             encoding="utf-8")
    return ok, tail


# The host node_modules holds Windows binaries (esbuild, rollup), so the container copies the sources
# without it, installs from package-lock.json and runs Vitest with V8 coverage. The copy lives at
# /usr/src, the scanner's base directory, so the absolute paths in lcov.info resolve for the scanner.
NODE_COVERAGE_SCRIPT = (
    "set -e; mkdir -p /usr/src; "
    "tar -C /mnt/src --exclude=node_modules --exclude=dist --exclude=coverage -cf - . | tar -C /usr/src -xf -; "
    "cd /usr/src; npm ci --no-audit --no-fund --loglevel=error; "
    "npx vitest run --coverage.enabled --coverage.provider=v8 --coverage.include=src/** "
    "--coverage.reporter=lcovonly --coverage.reportsDirectory=/tmp/coverage; "
    # Vitest empties its reports directory first, which fails on a bind mount, so copy the report out.
    "cp /tmp/coverage/lcov.info /out/lcov.info"
)


def node_coverage(component: str) -> tuple[bool, str]:
    """Run the Vitest suite with lcov coverage in a throwaway Node container.

    loom-console ships as static files on nginx, which has no Node runtime, so its tests run in
    NODE_TEST_IMAGES[component] with the component folder mounted read-only. The report goes to a host
    temp folder outside the repository and is then copied to coverage/lcov.info, where the scanner reads it.
    """
    with shared_tmpdir() as tmp:
        test = run(["docker", "run", "--rm", "-v", f"{REPO / component}:/mnt/src:ro", "-v", f"{tmp}:/out",
                    NODE_TEST_IMAGES[component], "sh", "-c", NODE_COVERAGE_SCRIPT])
        raw = Path(tmp) / "lcov.info"
        if not raw.is_file():
            return False, f"no coverage report produced. {(test.stdout or test.stderr or '').strip()[-300:]}"
        out = REPO / component / "coverage"
        out.mkdir(exist_ok=True)
        (out / "lcov.info").write_text(raw.read_text(encoding="utf-8"), encoding="utf-8")
    return test.returncode == 0, "\n".join((test.stdout or test.stderr or "").strip().splitlines()[-8:])


def collect_coverage(component: str) -> tuple[bool, str]:
    if component in PYTHON_CONTAINERS or component in HOSTED_PYTHON_COMPONENTS:
        return python_coverage(component)
    if component in NODE_TEST_IMAGES:
        return node_coverage(component)
    if component in IMAGE_TEST_COMPONENTS:
        return image_coverage(component)
    return False, "no container with a test runner for this component"


def run_scanner(component: str, token: str, has_tests: bool, has_coverage: bool) -> subprocess.CompletedProcess:
    folder = REPO / component
    properties = build_properties((folder / "sonar-project.properties").read_text(encoding="utf-8"),
                                  has_tests, has_coverage)
    with shared_tmpdir() as tmp:
        settings = Path(tmp) / "sonar-project.properties"
        settings.write_text(properties, encoding="utf-8")
        cmd = ["docker", "run", "--rm", "--network", SONAR_NETWORK,
               "-e", "SONAR_TOKEN", "-e", f"SONAR_HOST_URL={SONAR_HOST_URL}",
               "-v", f"{folder}:/usr/src", "-v", f"{settings}:/tmp/sonar-settings/sonar-project.properties:ro",
               SCANNER_IMAGE, "sonar-scanner", "-Dproject.settings=/tmp/sonar-settings/sonar-project.properties",
               "-Dsonar.projectBaseDir=/usr/src", "-Dsonar.working.directory=/tmp/scannerwork"]
        return run(cmd, env={**os.environ, "SONAR_TOKEN": token})


def wait_for_analysis(api: SonarApi, component: str, task_id: str, attempts: int = 60) -> str:
    state: dict[str, str] = {}

    def finished() -> bool:
        task = api.call("api/ce/task", {"id": task_id}).get("task", {})
        state.update(status=task.get("status", ""), analysis=task.get("analysisId", ""))
        return state["status"] in ("SUCCESS", "FAILED", "CANCELED")
    if not wait_for(finished, attempts, lambda: time.sleep(3)) or state["status"] != "SUCCESS":
        raise RuntimeError(f"{component}: analysis task did not succeed ({state.get('status', 'timeout')})")
    return state["analysis"]


def issue_counts(api: SonarApi, component: str) -> dict[str, int]:
    issues = api.call("api/issues/search", {"componentKeys": component, "resolved": "false",
                                           "facets": "types", "ps": 1})
    hotspots = api.call("api/hotspots/search", {"project": component, "status": "TO_REVIEW", "ps": 1})
    return summarize_issues(issues, int(hotspots.get("paging", {}).get("total", 0)))


def issue_details(api: SonarApi, component: str) -> list[str]:
    """One line per open issue (rule, file, line, message) so a scan report names what to fix."""
    found = api.call("api/issues/search", {"componentKeys": component, "resolved": "false", "ps": 500})
    return [f"  {i['rule']} {i['component'].partition(':')[2]}:{i.get('line', '-')} {i['message'][:120]}"
            for i in found.get("issues", [])]


def coverage_gaps(api: SonarApi, component: str) -> list[str]:
    """Files with uncovered lines in new code, so a failing coverage condition names where to add tests."""
    tree = api.call("api/measures/component_tree", {"component": component, "qualifiers": "FIL", "ps": 500,
                                                    "metricKeys": "new_uncovered_lines,new_lines_to_cover"})
    gaps = []
    for item in tree.get("components", []):
        values = {m["metric"]: m.get("period", {}).get("value", m.get("value", "0")) for m in item.get("measures", [])}
        if int(float(values.get("new_uncovered_lines", "0"))):
            gaps.append(f"  uncovered new lines {values['new_uncovered_lines']} of "
                        f"{values.get('new_lines_to_cover', '?')} in {item.get('path', item.get('key'))}")
    return gaps


def remove_coverage_artifacts(folder: Path) -> None:
    """Coverage reports are scan inputs only; the flat component layout must not keep them."""
    (folder / "coverage.xml").unlink(missing_ok=True)
    lcov_dir = folder / "coverage"
    if lcov_dir.is_dir():
        (lcov_dir / "lcov.info").unlink(missing_ok=True)
        if not any(lcov_dir.iterdir()):
            lcov_dir.rmdir()


def scan_component(api: SonarApi, component: str, token: str, with_coverage: bool) -> dict:
    folder = REPO / component
    has_tests = (folder / "tests").is_dir()
    note, tests_ok = "", True
    remove_coverage_artifacts(folder)
    try:
        if has_tests and with_coverage:
            tests_ok, note = collect_coverage(component)
        has_coverage = (folder / "coverage.xml").is_file() or (folder / "coverage" / "lcov.info").is_file()
        scan = run_scanner(component, token, has_tests, has_coverage)
    finally:
        remove_coverage_artifacts(folder)
    if scan.returncode != 0:
        tail = "\n".join((scan.stdout + scan.stderr).strip().splitlines()[-8:])
        raise RuntimeError(f"{component}: scanner failed\n{tail}")
    task_id = parse_task_id(scan.stdout)
    if not task_id:
        raise RuntimeError(f"{component}: scanner output names no background task")
    analysis = wait_for_analysis(api, component, task_id)
    gate = parse_gate_status(api.call("api/qualitygates/project_status", {"analysisId": analysis}))
    details = issue_details(api, component)
    if any(item.metric == "new_coverage" for item in gate.failed):
        details += coverage_gaps(api, component)
    return {"component": component, "gate": gate, "issues": issue_counts(api, component), "details": details,
            "tests_ok": tests_ok, "has_tests": has_tests, "note": note}


def report(results: list[dict]) -> int:
    failures = 0
    for item in results:
        counts = item["issues"]
        print(f"{item['component']}: gate {item['gate'].status}, issues {counts['total']} "
              f"(bugs {counts['bug']}, vulnerabilities {counts['vulnerability']}, "
              f"code smells {counts['code_smell']}), hotspots to review {counts['hotspots']}")
        if item.get("details"):
            print("\n".join(item["details"]))
        if not item["gate"].passed:
            failures += 1
            print(format_failure(item["component"], item["gate"]), file=sys.stderr)
        if item["has_tests"] and not item["tests_ok"]:
            failures += 1
            print(f"{item['component']}: tests did not pass or produced no coverage. {item['note']}", file=sys.stderr)
    return failures


def bootstrap(host_url: str) -> int:
    """Admin-only one-time setup. The admin password is used here and nowhere else."""
    admin_secret = read_setting("LOOM_SONAR_ADMIN_PASSWORD")
    if not admin_secret:
        print("LOOM_SONAR_ADMIN_PASSWORD is not set in the environment or .env", file=sys.stderr)
        return 2
    try:
        start_sonar()
        wait_until_up(host_url)
        api = ensure_admin_secret(lambda user, secret: SonarApi(host_url, user, secret), admin_secret)
        provision_gate(api, list(COMPONENTS))
        bootstrap_ci_user(api, list(COMPONENTS), REPO / ".env")
    except RuntimeError as err:
        print(f"sonar bootstrap aborted: {err}", file=sys.stderr)
        return 2
    print("loom-ci user ready; LOOM_SONAR_TOKEN stored in .env")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--components", nargs="+", default=list(COMPONENTS), choices=COMPONENTS)
    parser.add_argument("--skip-coverage", action="store_true", help="scan without running the test suites")
    parser.add_argument("--bootstrap-ci-user", action="store_true",
                        help="one-time setup with the admin password: provision the gate, create the "
                             "least-privilege loom-ci user and store its token as LOOM_SONAR_TOKEN in .env")
    parser.add_argument("--image-tests", choices=sorted(IMAGE_TEST_COMPONENTS),
                        help="only build and run that component's tests in a throwaway container, no Sonar")
    args = parser.parse_args(argv)
    if args.image_tests:
        ok, tail = run_image_tests(args.image_tests)
        print(tail)
        return 0 if ok else 1
    host_url = f"http://127.0.0.1:{read_setting('LOOM_SONAR_PORT', '9100')}"
    if args.bootstrap_ci_user:
        return bootstrap(host_url)
    token = read_setting("LOOM_SONAR_TOKEN")
    if not token:
        print("LOOM_SONAR_TOKEN is not set in the environment or .env. "
              "Run once with --bootstrap-ci-user to create it.", file=sys.stderr)
        return 2
    try:
        start_sonar()
        wait_until_up(host_url)
        api = SonarApi(host_url, token)
        provision_gate(api, list(COMPONENTS))
        results = [scan_component(api, name, token, not args.skip_coverage) for name in args.components]
    except RuntimeError as err:
        print(f"sonar scan aborted: {err}", file=sys.stderr)
        return 2
    return 1 if report(results) else 0


if __name__ == "__main__":
    sys.exit(main())
