"""The audit module has no mutation path and the database rejects tampering."""
import inspect
from datetime import timedelta

import pytest
from sqlalchemy import delete, text, update
from sqlalchemy.exc import DBAPIError

from lib.db import SessionLocal, engine
from lib.timeutil import utcnow
from models.audit_log import AuditLog
from services import audit

MUTATING_WORDS = ("update", "delete", "remove", "purge", "truncate", "edit", "modify", "clear")


def _public_functions() -> list[str]:
    return [n for n, f in inspect.getmembers(audit, inspect.isfunction)
            if f.__module__ == audit.__name__ and not n.startswith("_")]


def test_no_public_function_can_mutate_history() -> None:
    names = _public_functions()
    assert {"record", "query", "entry_json"} <= set(names)
    assert not [n for n in names if any(word in n for word in MUTATING_WORDS)]


def test_module_source_has_no_update_or_delete_statement() -> None:
    source = inspect.getsource(audit)
    assert "update(" not in source and "delete(" not in source and ".merge(" not in source


def test_audit_router_exposes_only_get() -> None:
    from routers import audit_log
    methods = {m for route in audit_log.router.routes for m in route.methods}
    assert methods <= {"GET", "POST"}
    assert "GET" in methods
    post_paths = {route.path for route in audit_log.router.routes if "POST" in route.methods}
    assert post_paths <= {"/api/audit/desktop-event"}


def test_record_and_filtered_query() -> None:
    first = audit.record("test.audit.alpha", actor_user_id="u-aud", project_id="p-aud", target="t1",
                         request_id="req-1")
    second = audit.record("test.audit.beta", actor_agent_id="a-aud", project_id="p-aud", outcome="denied")
    assert second > first
    with SessionLocal() as db:
        by_project = audit.query(db, project_id="p-aud")
        assert [r.id for r in by_project][:2] == [second, first]
        assert [r.id for r in audit.query(db, actor="u-aud")] == [first]
        assert [r.id for r in audit.query(db, actor="a-aud")] == [second]
        assert [r.id for r in audit.query(db, action="test.audit.beta")] == [second]
        assert audit.query(db, project_id="p-aud", before_id=first) == []
        future = utcnow() + timedelta(days=1)
        assert audit.query(db, project_id="p-aud", since=future) == []
        assert len(audit.query(db, project_id="p-aud", until=future)) == 2


def test_record_rejects_bad_input() -> None:
    with pytest.raises(ValueError):
        audit.record("")
    with pytest.raises(ValueError):
        audit.record("x", outcome="maybe")


@pytest.mark.skipif(engine.dialect.name != "postgresql", reason="trigger and role exist on PostgreSQL only")
@pytest.mark.parametrize("statement", [
    lambda: update(AuditLog).values(action="tampered"),
    lambda: delete(AuditLog),
    lambda: text("TRUNCATE audit_log"),
])
def test_database_rejects_update_delete_truncate(statement) -> None:
    audit.record("test.audit.immutable")
    with SessionLocal() as db:
        with pytest.raises(DBAPIError):
            db.execute(statement())
        db.rollback()


@pytest.mark.skipif(engine.dialect.name != "postgresql", reason="roles exist on PostgreSQL only")
def test_writer_role_has_no_update_or_delete_privilege() -> None:
    with SessionLocal() as db:
        privileges = {
            p: db.execute(text("SELECT has_table_privilege(:r, 'audit_log', :p)"),
                          {"r": audit.AUDIT_ROLE, "p": p}).scalar()
            for p in ("INSERT", "SELECT", "UPDATE", "DELETE", "TRUNCATE")
        }
    assert privileges == {"INSERT": True, "SELECT": True, "UPDATE": False, "DELETE": False, "TRUNCATE": False}
