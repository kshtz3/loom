"""Registry schema, transition table and seeded risk classes."""
from hypothesis import given, strategies as st
from sqlalchemy import inspect, select

from lib.db import SessionLocal, engine
from models.coordination import RiskClass
from registry import risk, transitions

TABLES = {"claims", "attempts", "evidence", "workflow_checkpoints", "kill_switch_state", "approvals", "risk_classes"}


def test_registry_tables_exist() -> None:
    assert TABLES <= set(inspect(engine).get_table_names())


def test_attempts_has_retry_counted() -> None:
    assert "retry_counted" in {c["name"] for c in inspect(engine).get_columns("attempts")}


def test_default_risk_classes_are_seeded() -> None:
    with SessionLocal() as db:
        rows = {r.operation: r.risk_class for r in db.scalars(select(RiskClass))}
    assert rows == {k: v[0] for k, v in risk.DEFAULT_RISK_CLASSES.items()}
    assert {"low", "medium", "high"} == set(rows.values())


def test_design_edges_are_legal() -> None:
    edges = [("backlog", "ready"), ("ready", "claimed"), ("claimed", "running"), ("running", "in_review"),
             ("running", "failed"), ("running", "blocked"), ("blocked", "ready"), ("in_review", "verifying"),
             ("verifying", "done"), ("verifying", "in_review"), ("claimed", "ready"), ("running", "ready"),
             ("failed", "ready"), ("ready", "cancelled"), ("claimed", "cancelled"), ("running", "cancelled"),
             ("backlog", "cancelled"), ("blocked", "cancelled"), ("in_review", "ready"), ("in_review", "failed"),
             ("in_review", "blocked"), ("in_review", "cancelled"), ("verifying", "cancelled")]
    assert all(transitions.is_legal(a, b) for a, b in edges)
    assert sum(len(v) for v in transitions.TRANSITIONS.values()) == len(edges)


def test_terminal_and_skipping_transitions_are_illegal() -> None:
    assert transitions.allowed_targets("done") == ()
    assert transitions.allowed_targets("cancelled") == ()
    assert not transitions.is_legal("running", "done")
    assert not transitions.is_legal("nowhere", "ready")


@given(st.sampled_from(transitions.STATUSES))
def test_terminal_statuses_have_no_exits(status: str) -> None:
    assert (status in transitions.TERMINAL_STATUSES) == (not transitions.TRANSITIONS[status])
