"""Legacy migration tool tests against a small generated legacy database.

The source is a throwaway `loom_legacy_test` database built from legacy-shaped DDL on the
same server; the target is the isolated `loom_test` database.

**Validates: Requirements 1.4, 43.3, 43.4**
"""
import hashlib
import json
import logging
from datetime import datetime, timedelta, timezone

import psycopg
import pytest
from sqlalchemy import create_engine, delete, func, select, text

from lib.db import engine as target_engine
from lib.db import session_scope
from maintenance import legacy_migrate as lm
from models.audit_log import AuditLog
from models.comms import Event
from models.project import Project, ProjectAgent
from models.work import Mission, Task
from models.agent import Agent

SOURCE_DB = "loom_legacy_test"
NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)
LEGACY_DDL = """
CREATE TABLE projects (id varchar(64) PRIMARY KEY, name varchar(160) NOT NULL, description text NOT NULL,
  root_path varchar(500) NOT NULL, mount_path varchar(500) NOT NULL, status varchar(20) NOT NULL,
  autonomous boolean NOT NULL, quality_rules json NOT NULL, context_files json NOT NULL,
  created_at timestamptz NOT NULL, updated_at timestamptz NOT NULL);
CREATE TABLE agents (id varchar(64) PRIMARY KEY, display_name varchar(120) NOT NULL, runtime varchar(20) NOT NULL,
  ide varchar(40) NOT NULL, model varchar(120) NOT NULL, capabilities json NOT NULL, home_project_id varchar(64),
  max_concurrency integer NOT NULL, accepting_work boolean NOT NULL, state varchar(20) NOT NULL,
  state_reason varchar(240) NOT NULL, last_heartbeat timestamptz, last_activity timestamptz,
  created_at timestamptz NOT NULL);
CREATE TABLE project_agents (project_id varchar(64) NOT NULL, agent_id varchar(64) NOT NULL,
  PRIMARY KEY (project_id, agent_id));
CREATE TABLE missions (id varchar(32) PRIMARY KEY, project_id varchar(64) NOT NULL, goal text NOT NULL,
  status varchar(20) NOT NULL, plan json NOT NULL, summary text NOT NULL, error text NOT NULL,
  replans integer NOT NULL, created_at timestamptz NOT NULL, updated_at timestamptz NOT NULL);
CREATE TABLE tasks (id varchar(32) PRIMARY KEY, project_id varchar(64) NOT NULL, mission_id varchar(32),
  parent_id varchar(32), title varchar(240) NOT NULL, description text NOT NULL, acceptance json NOT NULL,
  component varchar(120) NOT NULL, touches json NOT NULL, depends_on json NOT NULL, priority integer NOT NULL,
  status varchar(24) NOT NULL, assigned_agent_id varchar(64), assigned_agent_name varchar(120) NOT NULL,
  attempts integer NOT NULL, max_attempts integer NOT NULL, result text NOT NULL,
  review_verdict varchar(20) NOT NULL, review_notes text NOT NULL, created_by varchar(120) NOT NULL,
  created_at timestamptz NOT NULL, updated_at timestamptz NOT NULL);
CREATE TABLE events (id serial PRIMARY KEY, ts timestamptz NOT NULL, kind varchar(60) NOT NULL,
  actor varchar(120) NOT NULL, project_id varchar(64), summary varchar(500) NOT NULL, data json NOT NULL);
"""
TARGET_TABLES = (Event, Task, Mission, ProjectAgent, Agent, Project)


def _source_url():
    return target_engine.url.set(database=SOURCE_DB)


def _admin_dsn() -> str:
    return target_engine.url.set(drivername="postgresql", database="postgres").render_as_string(hide_password=False)


def _seed_source(conn: psycopg.Connection) -> None:
    conn.execute(LEGACY_DDL)
    conn.execute("INSERT INTO projects VALUES ('p1','One','d','/r','/m','active',false,'[]','[]',%s,%s),"
                 "('p2','Two','d','/r2','/m2','active',true,'[]','[]',%s,%s)", (NOW, NOW, NOW, NOW))
    conn.execute("INSERT INTO agents VALUES ('a1','Agent','cline','vscode','m','[]',NULL,1,true,'idle','',NULL,NULL,%s)",
                 (NOW,))
    conn.execute("INSERT INTO project_agents VALUES ('p1','a1')")
    conn.execute("INSERT INTO missions VALUES ('m1','p1','goal','done','{}','','',0,%s,%s)", (NOW, NOW))
    for number in (1, 2, 3):
        conn.execute("INSERT INTO tasks VALUES (%s,'p1','m1',NULL,'t','d','[]','c','[]','[]',1,'done','a1','Agent',"
                     "1,3,'','','', 'seed',%s,%s)", (f"t{number}", NOW, NOW))
    conn.execute("INSERT INTO events (ts, kind, actor, project_id, summary, data) VALUES "
                 "(%s,'k','x','p1','one','{\"a\":1}'),(%s,'k','x','p1','two','[1]')", (NOW, NOW))


@pytest.fixture
def legacy_source():
    with psycopg.connect(_admin_dsn(), autocommit=True) as admin:
        admin.execute(f"DROP DATABASE IF EXISTS {SOURCE_DB}")
        admin.execute(f"CREATE DATABASE {SOURCE_DB}")
    dsn = _source_url().set(drivername="postgresql").render_as_string(hide_password=False)
    with psycopg.connect(dsn, autocommit=True) as conn:
        _seed_source(conn)
    source = create_engine(_source_url())
    _clean_target()
    yield source
    source.dispose()
    _clean_target()
    with psycopg.connect(_admin_dsn(), autocommit=True) as admin:
        admin.execute(f"DROP DATABASE IF EXISTS {SOURCE_DB}")


def _clean_target() -> None:
    with session_scope() as db:
        for model in TARGET_TABLES:
            db.execute(delete(model))


def _count(model) -> int:
    with session_scope() as db:
        return db.execute(select(func.count()).select_from(model)).scalar_one()


def _source_counts(source) -> dict[str, int]:
    with source.connect() as conn:
        return {name: conn.execute(text(f"SELECT count(*) FROM {name}")).scalar_one()
                for name in lm.MIGRATED}


def test_dry_run_writes_nothing(legacy_source):
    report = lm.migrate(legacy_source, target_engine, dry_run=True)
    assert report.inserted["projects"] == 2 and report.inserted["tasks"] == 3
    assert (_count(Project), _count(Task), _count(Event)) == (0, 0, 0)


def test_migrate_maps_rows_and_is_idempotent(legacy_source):
    before_audit = _count(AuditLog)
    first = lm.migrate(legacy_source, target_engine, dry_run=False)
    assert first.inserted == {"projects": 2, "agents": 1, "project_agents": 1, "missions": 1,
                              "tasks": 3, "events": 2}
    assert (_count(Project), _count(Task), _count(Mission), _count(Event)) == (2, 3, 1, 2)
    with session_scope() as db:
        project = db.get(Project, "p1")
        assert (project.repo_url, project.autonomy_mode, project.deleted_at) == ("", "supervised", None)
        data = [e.data for e in db.scalars(select(Event).order_by(Event.id))]
        assert data[0] == {"a": 1, "legacy_event_id": 1}
        assert data[1] == {"legacy_data": [1], "legacy_event_id": 2}
    second = lm.migrate(legacy_source, target_engine, dry_run=False)
    assert sum(second.inserted.values()) == 0
    assert (_count(Project), _count(Task), _count(Event)) == (2, 3, 2)
    assert _count(AuditLog) == before_audit + 2


def test_source_is_not_modified(legacy_source):
    before = _source_counts(legacy_source)
    lm.migrate(legacy_source, target_engine, dry_run=False)
    assert _source_counts(legacy_source) == before


def test_existing_target_rows_are_kept(legacy_source):
    with session_scope() as db:
        db.add(Project(id="p1", name="Kept", root_path="/keep"))
    report = lm.migrate(legacy_source, target_engine, dry_run=False)
    assert report.skipped["projects"] == 1
    with session_scope() as db:
        assert db.get(Project, "p1").name == "Kept"


def test_count_mismatch_aborts_and_rolls_back(legacy_source, monkeypatch):
    monkeypatch.setattr(lm, "_verify_counts", _failing_verify)
    with pytest.raises(lm.MigrationError):
        lm.migrate(legacy_source, target_engine, dry_run=False)
    assert _count(Project) == 0


def _failing_verify(report, src, dst):
    raise lm.MigrationError("row count check failed")


def test_real_count_check_detects_loss(legacy_source):
    report = lm.Report(dry_run=False, before={"projects": 0, "tasks": 0, "users": 0},
                       inserted={"projects": 5}, source_rows={"projects": 2, "tasks": 3})
    with legacy_source.connect() as src, target_engine.connect() as dst:
        with pytest.raises(lm.MigrationError, match="row count check failed"):
            lm._verify_counts(report, src, dst)


def test_same_database_is_refused():
    with pytest.raises(lm.MigrationError):
        lm.migrate(target_engine, target_engine, dry_run=True)


def _write_backup(folder, verified_at: datetime, checksum: str | None = None) -> None:
    dump = folder / "db.dump"
    dump.write_bytes(b"dump")
    marker = {"dump": dump.name, "sha256": checksum or hashlib.sha256(b"dump").hexdigest(),
              "verified_at": verified_at.isoformat()}
    (folder / "db.verified").write_text(json.dumps(marker), encoding="utf-8")


def test_gate_refuses_without_backup(tmp_path):
    with pytest.raises(lm.MigrationError, match="no verified backup"):
        lm.require_backup(tmp_path, 24.0)


def test_gate_refuses_bad_checksum(tmp_path):
    _write_backup(tmp_path, datetime.now(timezone.utc), checksum="0" * 64)
    with pytest.raises(lm.MigrationError):
        lm.require_backup(tmp_path, 24.0)


def test_gate_accepts_fresh_backup(tmp_path):
    _write_backup(tmp_path, datetime.now(timezone.utc))
    assert lm.require_backup(tmp_path, 24.0).name == "db.dump"


def test_stale_backup_needs_logged_override(tmp_path, caplog):
    _write_backup(tmp_path, datetime.now(timezone.utc) - timedelta(hours=48))
    with pytest.raises(lm.MigrationError, match="LOOM_BACKUP_MAX_AGE_HOURS"):
        lm.require_backup(tmp_path, 24.0)
    with caplog.at_level(logging.WARNING, logger="loom.legacy_migrate"):
        assert lm.require_backup(tmp_path, 24.0, allow_stale=True).name == "db.dump"
    assert "allow-stale-backup" in caplog.text


def test_main_refuses_without_backup(tmp_path):
    code = lm.main(["--source-url", str(_source_url()), "--backups-dir", str(tmp_path), "--dry-run"])
    assert code == 1
