"""Usage ledger, cost arithmetic, budgets (warning and stop), Sub_Agent roll-up and the usage routes."""
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from hypothesis import given, strategies as st
from sqlalchemy import delete, select, text

from config import settings
from lib.db import SessionLocal
from lib.exceptions import ValidationFailed
from lib.leases import default_store
from lib.timeutil import new_id
from metering import budgets, cost, ledger, window
from metering.ledger import CallUsage
from models.comms import Event
from models.coordination import Attempt
from models.credential import Credential, CredentialUsage
from models.model_registry import ModelRegistryEntry
from models.project import Project
from models.work import Mission, Task

PROJECT, OTHER = "meter-proj", "meter-other"
PRICED, UNPRICED = "priced-model", "unpriced-model"


@pytest.fixture
def db():
    session = SessionLocal()
    _clean(session)
    session.add_all([Project(id=PROJECT, name="Meter", root_path="/projects/meter"),
                     Project(id=OTHER, name="Other", root_path="/projects/other"),
                     Mission(id="m1", project_id=PROJECT, goal="g"),
                     Task(id="t1", project_id=PROJECT, mission_id="m1", title="t"),
                     Task(id="t2", project_id=OTHER, title="other task"),
                     Credential(id="c1", provider="test", encrypted_secret="x"),
                     ModelRegistryEntry(id=new_id("mdl"), provider="test", identifier=PRICED, locality="remote",
                                        input_price_per_mtok=Decimal("2"), output_price_per_mtok=Decimal("10")),
                     ModelRegistryEntry(id=new_id("mdl"), provider="test", identifier=UNPRICED,
                                        locality="local")])
    session.flush()
    session.add(Attempt(id="a1", task_id="t1"))
    session.commit()
    yield session
    session.rollback()
    _clean(session)
    session.close()


def _clean(session) -> None:
    session.execute(text("TRUNCATE usage_ledger, budgets, credential_usage"))
    session.execute(delete(Event).where(Event.project_id.in_([PROJECT, OTHER])))
    session.execute(delete(Attempt).where(Attempt.id == "a1"))
    session.execute(delete(Task).where(Task.id.in_(["t1", "t2"])))
    session.execute(delete(Mission).where(Mission.id == "m1"))
    session.execute(delete(Credential).where(Credential.id == "c1"))
    session.execute(delete(ModelRegistryEntry).where(ModelRegistryEntry.provider == "test"))
    session.execute(delete(Project).where(Project.id.in_([PROJECT, OTHER])))
    session.commit()


def _call(db, **values) -> dict:
    base = {"project_id": PROJECT, "provider": "test", "model": PRICED, "output_tokens": 40_000}
    return ledger.record_call(db, CallUsage(**{**base, **values}))


def test_cost_known_price_is_exact() -> None:
    micro = cost.call_cost_microcents(1_000_000, 100_000, Decimal("2"), Decimal("10"))
    assert micro == 300_000_000 and cost.to_cents(micro) == 300


def test_unknown_price_is_unknown_not_zero() -> None:
    assert cost.call_cost_microcents(10, 0, None, Decimal("1")) is None
    assert cost.call_cost_microcents(0, 0, None, None) == 0


@given(st.integers(0, 10**9), st.integers(0, 10**9), st.decimals(0, 1000, places=6),
       st.one_of(st.none(), st.decimals(0, 1000, places=6)))
def test_cost_is_none_only_when_a_needed_price_is_missing(tokens_in, tokens_out, in_price, out_price) -> None:
    result = cost.call_cost_microcents(tokens_in, tokens_out, in_price, out_price)
    assert (result is None) == (out_price is None and tokens_out > 0)
    assert result is None or result >= 0


def test_record_attributes_and_prices_a_call(db) -> None:
    out = _call(db, attempt_id="a1", agent_id="ag1", credential_id="c1", latency_ms=120, input_tokens=500_000)
    assert out["task_id"] == "t1" and out["mission_id"] == "m1"
    assert out["cost_cents"] == 140 and out["cost_known"] and out["latency_ms"] == 120


def test_unknown_price_call_is_recorded_without_cost_or_accrual(db) -> None:
    out = _call(db, model=UNPRICED, input_tokens=1000)
    assert out["cost_microcents"] is None and out["cost_known"] is False
    assert ledger.totals(db, "project", PROJECT)["unknown_cost_calls"] == 1
    assert budgets.scope_status(db, "project", PROJECT)["spent_microcents"] == 0


def test_repeated_call_id_is_recorded_once(db) -> None:
    first = _call(db, call_id="gw-1")
    second = _call(db, call_id="gw-1")
    assert second["duplicate"] and second["id"] == first["id"]
    assert ledger.totals(db, "project", PROJECT)["calls"] == 1


def test_references_outside_the_project_are_rejected(db) -> None:
    with pytest.raises(ValidationFailed):
        _call(db, task_id="t2")
    with pytest.raises(ValidationFailed):
        _call(db, credential_id="missing")


def test_project_budget_warns_then_stops(db) -> None:
    budgets.set_budget(db, "project", PROJECT, limit_cents=100, warn_percent=80, project_id=PROJECT)
    assert _call(db)["alerts"] == [] and budgets.check_call(db, project_id=PROJECT).allowed
    warned = _call(db)
    assert [a["kind"] for a in warned["alerts"]] == ["warning"]
    assert budgets.check_call(db, project_id=PROJECT).allowed
    stopped = _call(db)
    assert [a["kind"] for a in stopped["alerts"]] == ["exceeded"]
    decision = budgets.check_call(db, project_id=PROJECT)
    assert not decision.allowed and decision.blocked_by == {"scope": "project", "scope_id": PROJECT}
    with pytest.raises(budgets.BudgetExceeded):
        budgets.require_budget(db, project_id=PROJECT)
    kinds = set(db.scalars(select(Event.kind).where(Event.project_id == PROJECT)))
    assert {"budget.warning", "budget.exceeded"} <= kinds
    assert db.get(Project, PROJECT).budget_spent_cents == 120


def test_raising_the_limit_resumes_calls(db) -> None:
    budgets.set_budget(db, "project", PROJECT, limit_cents=40, project_id=PROJECT)
    _call(db)
    assert not budgets.check_call(db, project_id=PROJECT).allowed
    budgets.set_budget(db, "project", PROJECT, limit_cents=1000, project_id=PROJECT)
    assert budgets.check_call(db, project_id=PROJECT).allowed


def test_mission_attempt_and_credential_budgets_stop_their_own_scope(db) -> None:
    budgets.set_budget(db, "mission", "m1", limit_cents=40, project_id=PROJECT)
    budgets.set_budget(db, "attempt", "a1", limit_cents=40, project_id=PROJECT)
    budgets.set_budget(db, "credential", "c1", limit_cents=40)
    _call(db, attempt_id="a1", credential_id="c1")
    blocked = budgets.check_call(db, project_id=PROJECT, mission_id="m1", credential_id="c1", attempt_id="a1")
    assert not blocked.allowed
    assert {s["scope"] for s in blocked.scopes if s["stopped"]} == {"mission", "attempt", "credential"}
    assert budgets.check_call(db, project_id=PROJECT).allowed


def test_zero_budget_blocks_immediately_and_foreign_scope_is_rejected(db) -> None:
    budgets.set_budget(db, "project", PROJECT, limit_cents=0, project_id=PROJECT)
    assert not budgets.check_call(db, project_id=PROJECT).allowed
    with pytest.raises(ValidationFailed):
        budgets.set_budget(db, "mission", "m1", limit_cents=5, project_id=OTHER)


def test_sub_agent_costs_roll_up_through_every_level(db) -> None:
    _call(db, attempt_id="a1", agent_id="root")
    _call(db, attempt_id="a1", agent_id="child", parent_agent_ids=["root"])
    _call(db, attempt_id="a1", agent_id="grand", parent_agent_ids=["root", "child"], output_tokens=10_000)
    root, child = ledger.totals(db, "agent", "root"), ledger.totals(db, "agent", "child")
    own = ledger.totals(db, "agent", "grand")
    assert own["cost_microcents"] == 10_000 * 10 * 100
    assert child["cost_microcents"] == 40_000_000 + own["cost_microcents"]
    parts = [ledger.totals(db, s, i)["cost_microcents"]
             for s, i in (("task", "t1"), ("mission", "m1"), ("project", PROJECT), ("attempt", "a1"))]
    assert parts == [root["cost_microcents"]] * 4
    assert budgets.scope_status(db, "project", PROJECT)["spent_microcents"] == root["cost_microcents"]


def test_summary_groups_by_model(db) -> None:
    _call(db)
    _call(db, model=UNPRICED)
    rows = {r["key"]: r for r in ledger.summary(db, "model", PROJECT)}
    assert rows[PRICED]["calls"] == 1 and rows[UNPRICED]["unknown_cost_calls"] == 1
    with pytest.raises(ValidationFailed):
        ledger.summary(db, "bogus", PROJECT)


def test_credential_counters_mirror_to_credential_usage_and_valkey(db) -> None:
    default_store().client.delete(window.KEY_PREFIX + "c1")
    window.add("c1", "stale", 1, 0, now_ms=1)
    _call(db, credential_id="c1", input_tokens=1000)
    row = db.scalar(select(CredentialUsage).where(CredentialUsage.credential_id == "c1"))
    assert row.requests == 1 and row.tokens == 41_000 and row.cost_cents == 40
    live = window.totals("c1")
    assert live == {"requests": 1, "tokens": 41_000, "microcents": 40_200_000}


def test_usage_routes_require_auth_and_follow_the_gateway_contract(db) -> None:
    from main import app

    client = TestClient(app)
    assert client.post("/api/usage", json={"project_id": PROJECT}).status_code == 401
    authed = TestClient(app, headers={"x-loom-token": settings.api_token})
    put = authed.put(f"/api/budgets/project/{PROJECT}", json={"limit_cents": 30, "project_id": PROJECT})
    assert put.status_code == 200 and put.json()["limit_cents"] == 30
    body = {"project_id": PROJECT, "provider": "test", "model": PRICED, "output_tokens": 40_000,
            "call_id": "r1", "agent_id": "root"}
    assert authed.post("/api/usage/check", json={"project_id": PROJECT}).json()["allowed"] is True
    assert authed.post("/api/usage", json=body).status_code == 201
    checked = authed.post("/api/usage/check", json={"project_id": PROJECT}).json()
    assert checked["allowed"] is False and checked["blocked_by"]["scope"] == "project"
    totals = authed.get("/api/usage/totals", params={"project_id": PROJECT, "scope": "agent", "scope_id": "root"})
    assert totals.json()["cost_cents"] == 40
    assert authed.get("/api/usage/summary", params={"project_id": PROJECT}).status_code == 200
