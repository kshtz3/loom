"""Task detail payload and the PATCH transition alias, with project scope and structured error codes."""
from lib.db import SessionLocal
from models.comms import Message
from models.coordination import Evidence
from models.work import Task
from models.worktree import Worktree
from tests.m8_support import PROJECT_A, PROJECT_B, make_bed


def _task(bed, project_id: str, **extra) -> dict:
    body = {"project_id": project_id, "title": "Detail task", **extra}
    reply = bed.client.post("/api/tasks", headers=bed.admin, json=body)
    assert reply.status_code == 200, reply.text
    return reply.json()


def test_detail_carries_relations_evidence_gates_git_and_trail(tmp_path) -> None:
    with make_bed(tmp_path) as bed:
        parent = _task(bed, PROJECT_A, title="Parent")
        dep = _task(bed, PROJECT_A, title="Dependency")
        child = _task(bed, PROJECT_A, parent_id=parent["id"], depends_on=[dep["id"]], acceptance=["one", "two"])
        bed.client.post(f"/api/tasks/{child['id']}/evidence", headers=bed.admin,
                        json={"acceptance_criterion_id": "ac-1", "content": "ok"})
        with SessionLocal() as db:
            db.add(Evidence(id="m8ev-gate", task_id=child["id"], acceptance_criterion_id="gate:unit",
                            checksum="x", evidence_type="gate_pass", storage_ref="all green", creator="gate"))
            db.add(Worktree(id="m8wt-1", project_id=PROJECT_A, task_id=child["id"], branch=f"task/{child['id']}",
                            path="/w", base_commit="abc123"))
            db.add(Message(project_id=PROJECT_A, task_id=child["id"], sender="operator", recipient="m8-x", body="hello"))
            db.commit()
        body = bed.client.get(f"/api/tasks/{child['id']}", headers=bed.admin).json()
        assert [d["id"] for d in body["dependencies"]] == [dep["id"]]
        assert body["parent"]["id"] == parent["id"]
        assert [e["acceptance_criterion_id"] for e in body["evidence"]] == ["ac-1"]
        assert body["gates"][0]["stage"] == "unit" and body["gates"][0]["passed"] is True
        assert body["missing_criteria"] == ["ac-2"]
        assert body["git"]["branch"] == f"task/{child['id']}" and body["git"]["base_commit"] == "abc123"
        assert [m["body"] for m in body["messages"]] == ["hello"]
        subs = bed.client.get(f"/api/tasks/{parent['id']}", headers=bed.admin).json()["subtasks"]
        assert [s["id"] for s in subs] == [child["id"]]


def test_detail_is_project_scoped(tmp_path) -> None:
    with make_bed(tmp_path) as bed:
        mine, theirs = _task(bed, PROJECT_A), _task(bed, PROJECT_B)
        assert bed.client.get(f"/api/tasks/{mine['id']}", headers=bed.member).status_code == 200
        assert bed.client.get(f"/api/tasks/{theirs['id']}", headers=bed.member).status_code == 403
        assert bed.client.get(f"/api/tasks/{theirs['id']}").status_code == 401


def test_patch_transition_returns_structured_codes(tmp_path) -> None:
    with make_bed(tmp_path) as bed:
        task = _task(bed, PROJECT_A, acceptance=["only"])
        url = f"/api/tasks/{task['id']}/transition"
        illegal = bed.client.patch(url, headers=bed.admin, json={"status": "done"})
        assert illegal.status_code == 409 and illegal.json()["error"]["code"] == "illegal_transition"
        with SessionLocal() as db:
            db.get(Task, task["id"]).status = "verifying"
            db.commit()
        missing = bed.client.patch(url, headers=bed.admin, json={"status": "done"})
        assert missing.status_code == 409 and missing.json()["error"]["code"] == "missing_evidence"
        assert bed.client.patch(url, headers=bed.member, json={"status": "cancelled"}).status_code == 200
        assert bed.client.patch(url, json={"status": "cancelled"}).status_code == 401
