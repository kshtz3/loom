"""Unit and router tests for pre-dispatch task complexity estimator."""
from types import SimpleNamespace

from orchestrator.task_guard import assess_task_complexity
from routers import tasks as tasks_router


def test_small_focused_task_fits_single_attempt():
    res = assess_task_complexity(
        "Verify local_store secret-key guard",
        "Run cargo test local_store::tests and confirm secret keys are rejected.",
        ["cargo test passes"],
    )
    assert res["fits_single_attempt"] is True
    assert res["recommend_decompose"] is False
    assert res["reasons"] == []


def test_broad_multistep_task_recommends_decomposition():
    desc = " ".join(f"Step {i}: perform major audit and write full subsystem." for i in range(1, 7))
    res = assess_task_complexity(
        "Full Cross-OS Packaging, Adversarial Isolation, Security Audit and End-to-End Verification",
        desc,
        [f"Criterion {i}" for i in range(1, 8)],
    )
    assert res["fits_single_attempt"] is False
    assert res["recommend_decompose"] is True
    assert res["step_markers"] == 6
    assert len(res["reasons"]) >= 3


def test_task_complexity_route_handler(monkeypatch):
    fake = SimpleNamespace(
        id="t_demo1",
        title="Verify health endpoint",
        description="Step 1: call GET /health.",
        acceptance=["returns 200"],
    )
    monkeypatch.setattr(tasks_router.tasks, "get", lambda _db, _tid: fake)
    res = tasks_router.get_task_complexity("t_demo1", db=None)
    assert res["task_id"] == "t_demo1"
    assert res["fits_single_attempt"] is True
    assert res["step_markers"] == 1
