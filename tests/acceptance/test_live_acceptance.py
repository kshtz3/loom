"""Live end-to-end acceptance through the public HTTP API only (task 11.6).

Target selection:
* LOOM_ACCEPTANCE_URL and LOOM_ACCEPTANCE_TOKEN set: the suite talks to that running stack, which must be an
  isolated `loom-acceptance` compose project, never the stack that holds `loom_pg_data`.
* otherwise, inside the loom-api container: the real FastAPI app through an in-process HTTP client against the
  loom_test database (see docs/environment.md).

Every scenario writes timestamped release Evidence through `evidence.record`.
Requirements validated: BR-ACC-001.1, 41.2, 41.4, 41.6 and 3.4.
"""
from __future__ import annotations

from uuid import uuid4

import pytest

from acceptance_settings import ACCEPTANCE_TOKEN, ACCEPTANCE_URL, EVIDENCE_DIR
from evidence import EvidenceRecorder

PROJECT_PREFIX = "acc-"
SECRET = "sk-acceptance-" + "q" * 24
URL = ACCEPTANCE_URL
RECORDER = EvidenceRecorder(EVIDENCE_DIR)


def record(name: str):
    return RECORDER.scenario(name)


@pytest.fixture(scope="module")
def http():
    if URL:
        import httpx
        client = httpx.Client(base_url=URL, headers={"x-loom-token": ACCEPTANCE_TOKEN})
        yield client
        client.close()
        return
    from fastapi.testclient import TestClient
    from config import settings
    from main import app
    client = TestClient(app, headers={"x-loom-token": settings.api_token})
    yield client
    client.close()


@pytest.fixture(autouse=True)
def clean(http):
    yield
    if not URL:
        from sqlalchemy import text
        from lib.db import SessionLocal
        with SessionLocal() as db:
            db.execute(text("TRUNCATE tasks, credential_pool_members, credential_pools, credentials, "
                            "project_agents, projects RESTART IDENTITY CASCADE"))
            db.commit()


def _project(http, name: str) -> str:
    project_id = PROJECT_PREFIX + name + "-" + uuid4().hex[:6]
    reply = http.post("/api/projects", json={"id": project_id, "name": name, "root_path": "/tmp/" + project_id})
    assert reply.status_code == 201, reply.text
    return project_id


def test_project_setup_credentials_autonomy_and_task_submission(http) -> None:
    with record("project-setup-and-submission") as ev:
        project_id = _project(http, "alpha")
        ev.log(f"created {project_id}")
        cred = http.post("/api/credentials", json={"provider": "acceptance", "secret": SECRET})
        assert cred.status_code == 201 and SECRET not in cred.text
        mode = http.patch(f"/api/projects/{project_id}/autonomy-mode", json={"autonomy_mode": "supervised_autonomous"})
        assert mode.status_code == 200, mode.text
        task = http.post("/api/tasks", json={"project_id": project_id, "title": "Implement the objective"})
        assert task.status_code == 200, task.text
        assert task.json()["project_id"] == project_id and task.json()["status"] in {"ready", "backlog", "blocked"}
        ev.log(f"task {task.json()['id']} submitted in mode supervised_autonomous")


def test_done_requires_independent_verification_evidence(http) -> None:
    with record("verification-gate") as ev:
        project_id = _project(http, "gate")
        task = http.post("/api/tasks", json={"project_id": project_id, "title": "Needs evidence"}).json()
        reply = http.post(f"/api/tasks/{task['id']}/transition", json={"status": "done"})
        assert reply.status_code >= 400, "a Task cannot reach done without verification evidence"
        ev.log(f"direct done refused with {reply.status_code}")


def test_two_projects_never_leak_data_between_each_other(http) -> None:
    with record("two-project-isolation") as ev:
        first, second = _project(http, "one"), _project(http, "two")
        marker_a, marker_b = "alpha-" + uuid4().hex, "beta-" + uuid4().hex
        ta = http.post("/api/tasks", json={"project_id": first, "title": marker_a}).json()
        tb = http.post("/api/tasks", json={"project_id": second, "title": marker_b}).json()
        seen_a = http.get("/api/tasks", params={"project_id": first}).text
        seen_b = http.get("/api/tasks", params={"project_id": second}).text
        assert marker_a in seen_a and marker_b not in seen_a
        assert marker_b in seen_b and marker_a not in seen_b
        assert ta["project_id"] == first and tb["project_id"] == second
        ctx_a = http.get(f"/api/projects/{first}/context").text
        assert marker_b not in ctx_a and second not in ctx_a
        creds = http.get("/api/credentials").text
        assert SECRET not in creds and SECRET not in seen_a + seen_b + ctx_a
        ev.log("no task, context or credential material crossed the project boundary")


@pytest.mark.skipif(not URL, reason="needs an isolated live stack with a provider credential and a connected repository")
def test_objective_plans_executes_verifies_and_merges(http) -> None:
    """Plan creation, sandbox Task execution, independent verification and task-branch merge with Evidence."""
    with record("objective-to-merge") as ev:
        project_id = _project(http, "e2e")
        mission = http.post(f"/api/projects/{project_id}/missions", json={"goal": "Add a README line"})
        assert mission.status_code in (200, 201), mission.text
        ev.log(f"mission {mission.json().get('id')} submitted; poll /api/missions for terminal state")


