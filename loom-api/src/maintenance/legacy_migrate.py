"""Copy data from a restored legacy dump into the Loom baseline schema (revision 0001).

The legacy system is never touched. The operator restores the verified dump into a temporary
database on loom-db and passes its URL as the source:

    docker exec loom-db psql -U loom -d postgres -c "CREATE DATABASE loom_legacy_import"
    docker cp backups/<dump> loom-db:/tmp/legacy.dump
    docker exec loom-db pg_restore -U loom -d loom_legacy_import --no-owner --no-privileges /tmp/legacy.dump
    docker exec -w /app loom-api python -m maintenance.legacy_migrate \\
        --source-url postgresql+psycopg://USER:PASSWORD@loom-db:5432/loom_legacy_import --dry-run

Rules enforced here:
  * scripts/require_verified_backup.py is called first; without a verified backup nothing runs.
    The marker must be newer than LOOM_BACKUP_MAX_AGE_HOURS (24 by default). Refresh the backup
    or raise that variable. For tests only, --allow-stale-backup skips the age check (the
    checksum is still verified) and logs a warning.
  * The source session is read-only and its database must differ from the target database.
  * Rows are added only when their key is absent, so re-runs change nothing and nothing is deleted.
  * Row counts of projects, tasks and users are compared before and after. A mismatch aborts
    and rolls the whole transaction back.
  * Dry run does the full work inside one transaction and rolls it back.
"""
import argparse
import importlib.util
import logging
import sys
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any

from sqlalchemy import Connection, Engine, MetaData, Table, create_engine, func, insert, select
from sqlalchemy.exc import NoSuchTableError

from config import settings
from lib.timeutil import utcnow

logger = logging.getLogger("loom.legacy_migrate")

GATE_FILE = "require_verified_backup.py"
STALE_OK_HOURS = 1_000_000.0
EVENTS = "events"
LEGACY_ID_KEY = "legacy_event_id"
# Parents before children so foreign keys hold at every insert.
MIGRATED = ("projects", "agents", "project_agents", "missions", "tasks", "events")
COUNTED = ("projects", "tasks", "users")
KEYS = {
    "projects": ("id",), "agents": ("id",), "missions": ("id",), "tasks": ("id",),
    "project_agents": ("project_id", "agent_id"),
}
# Columns that exist only in the Loom schema and need a value when the legacy row lacks them.
LOOM_DEFAULTS: dict[str, dict[str, Any]] = {
    "projects": {"repo_url": "", "autonomy_mode": "supervised", "archived_at": None, "deleted_at": None},
}
# Legacy task statuses that the registry status set renamed.
LEGACY_TASK_STATUS = {"assigned": "claimed", "review": "in_review"}
ROLLBACK_INSTRUCTION = (
    "Rollback: the legacy source is untouched. To undo, stop loom-api and loom-api-scheduler, "
    "then restore the loom database from the verified backup taken before this run: "
    "pg_restore --clean --if-exists --no-owner -d loom <verified dump>. "
    "Drop the temporary database afterwards: DROP DATABASE loom_legacy_import."
)


class MigrationError(Exception):
    """Raised when the migration must not run or its checks fail."""


@dataclass
class Report:
    dry_run: bool
    backup: str = ""
    source_rows: dict[str, int] = field(default_factory=dict)
    inserted: dict[str, int] = field(default_factory=dict)
    skipped: dict[str, int] = field(default_factory=dict)
    before: dict[str, int] = field(default_factory=dict)
    after: dict[str, int] = field(default_factory=dict)


def _load_gate() -> ModuleType:
    candidates = [Path(settings.scripts_dir), Path(__file__).resolve().parents[3] / "scripts"]
    for folder in candidates:
        path = folder / GATE_FILE
        if path.is_file():
            spec = importlib.util.spec_from_file_location("require_verified_backup", path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module
    raise MigrationError(f"{GATE_FILE} not found in {candidates[0]}; refusing to run")


def require_backup(backups_dir: Path, max_age_hours: float, allow_stale: bool = False) -> Path:
    """Return the verified dump path or raise MigrationError."""
    gate = _load_gate()
    if allow_stale:
        logger.warning("age check for the verified backup is disabled by --allow-stale-backup")
        max_age_hours = STALE_OK_HOURS
    try:
        return gate.require_verified_backup(backups_dir, max_age_hours)
    except gate.BackupNotVerified as exc:
        raise MigrationError(
            f"no verified backup: {exc}. Refresh the backup with scripts/backup_db.py or raise "
            "LOOM_BACKUP_MAX_AGE_HOURS."
        ) from exc


def _reflect(engine_or_conn: Engine | Connection, name: str) -> Table | None:
    try:
        return Table(name, MetaData(), autoload_with=engine_or_conn)
    except NoSuchTableError:
        return None


def _count(conn: Connection, table: Table | None) -> int:
    if table is None:
        return 0
    return conn.execute(select(func.count()).select_from(table)).scalar_one()


def _existing_keys(conn: Connection, table: Table, key: tuple[str, ...]) -> set[tuple]:
    rows = conn.execute(select(*[table.c[k] for k in key]))
    return {tuple(row) for row in rows}


def _existing_legacy_event_ids(conn: Connection, table: Table) -> set[int]:
    marker = table.c.data[LEGACY_ID_KEY].as_string()
    rows = conn.execute(select(marker).where(marker.is_not(None)))
    return {int(value) for (value,) in rows}


def _shape_row(name: str, source_row: dict[str, Any], target: Table) -> dict[str, Any]:
    row = {col.name: source_row[col.name] for col in target.columns if col.name in source_row}
    for column, value in LOOM_DEFAULTS.get(name, {}).items():
        row.setdefault(column, value)
    if name == "tasks" and "status" in row:
        row["status"] = LEGACY_TASK_STATUS.get(row["status"], row["status"])
    missing = [c.name for c in target.columns
               if c.name not in row and not c.nullable and c.server_default is None and not c.autoincrement]
    if missing:
        raise MigrationError(f"{name}: no value for required Loom columns {missing}")
    return row


def _event_row(source_row: dict[str, Any], target: Table) -> dict[str, Any]:
    row = _shape_row(EVENTS, {k: v for k, v in source_row.items() if k != "id"}, target)
    data = row.get("data")
    wrapped = dict(data) if isinstance(data, dict) else {"legacy_data": data}
    wrapped[LEGACY_ID_KEY] = source_row["id"]
    row["data"] = wrapped
    return row


def _copy_table(name: str, src: Connection, dst: Connection, report: Report) -> None:
    source = _reflect(src, name)
    target = _reflect(dst, name)
    if source is None:
        report.source_rows[name] = 0
        return
    if target is None:
        raise MigrationError(f"target table {name} is missing; run alembic upgrade head first")
    rows = [dict(r._mapping) for r in src.execute(select(source))]
    report.source_rows[name] = len(rows)
    if name == EVENTS:
        known = _existing_legacy_event_ids(dst, target)
        todo = [_event_row(r, target) for r in rows if r["id"] not in known]
    else:
        key = KEYS[name]
        known = _existing_keys(dst, target, key)
        todo = [_shape_row(name, r, target) for r in rows if tuple(r[k] for k in key) not in known]
    if todo:
        dst.execute(insert(target), todo)
    report.inserted[name] = len(todo)
    report.skipped[name] = len(rows) - len(todo)


def _snapshot(dst: Connection) -> dict[str, int]:
    return {name: _count(dst, _reflect(dst, name)) for name in COUNTED}


def _verify_counts(report: Report, src: Connection, dst: Connection) -> None:
    """Counts after must equal counts before plus inserts; every legacy project and task must exist."""
    report.after = _snapshot(dst)
    problems = []
    for name in COUNTED:
        expected = report.before[name] + report.inserted.get(name, 0)
        if report.after[name] != expected:
            problems.append(f"{name}: expected {expected} after, found {report.after[name]}")
    for name in ("projects", "tasks"):
        source = _reflect(src, name)
        if source is None:
            continue
        target = _reflect(dst, name)
        present = len(_existing_keys(dst, target, ("id",)) & _existing_keys(src, source, ("id",)))
        if present != report.source_rows.get(name, 0):
            problems.append(f"{name}: only {present} of {report.source_rows[name]} legacy rows present")
    if problems:
        raise MigrationError("row count check failed: " + "; ".join(problems))


def _write_audit(dst: Connection, report: Report) -> None:
    audit = _reflect(dst, "audit_log")
    total = sum(report.inserted.values())
    dst.execute(insert(audit).values(
        action="legacy_migration.run", target=f"legacy import: {total} rows added"[:240],
        outcome="success", request_id=f"legacy-migrate-{uuid.uuid4().hex[:12]}",
        created_at=utcnow(),
    ))


def migrate(source: Engine, target: Engine, dry_run: bool, backup: str = "") -> Report:
    """Copy missing legacy rows into the target. Raises MigrationError and rolls back on failure."""
    if source.url.render_as_string(hide_password=True) == target.url.render_as_string(hide_password=True):
        raise MigrationError("source and target are the same database")
    if source.url.database == target.url.database:
        raise MigrationError("source database name equals the target database name")
    report = Report(dry_run=dry_run, backup=backup)
    with source.connect() as src, target.connect() as dst:
        if src.dialect.name == "postgresql":
            src.exec_driver_sql("SET TRANSACTION READ ONLY")
        report.before = _snapshot(dst)
        for name in MIGRATED:
            _copy_table(name, src, dst, report)
        _verify_counts(report, src, dst)
        if dry_run:
            dst.rollback()
        else:
            _write_audit(dst, report)
            dst.commit()
        src.rollback()
    return report


def format_report(report: Report) -> str:
    mode = "DRY RUN (nothing written)" if report.dry_run else "APPLIED"
    lines = [f"legacy migration {mode}; backup {report.backup}"]
    for name in MIGRATED:
        lines.append(f"  {name}: legacy={report.source_rows.get(name, 0)} "
                     f"inserted={report.inserted.get(name, 0)} skipped={report.skipped.get(name, 0)}")
    for name in COUNTED:
        lines.append(f"  count {name}: before={report.before.get(name)} after={report.after.get(name)}")
    lines.append(ROLLBACK_INSTRUCTION)
    return "\n".join(lines)


def _parse(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Migrate a restored legacy dump into Loom.")
    parser.add_argument("--source-url", required=True, help="restored legacy database (read only)")
    parser.add_argument("--target-url", default=settings.database_url)
    parser.add_argument("--backups-dir", type=Path, default=Path(settings.backups_dir))
    parser.add_argument("--max-age-hours", type=float, default=settings.backup_max_age_hours)
    parser.add_argument("--allow-stale-backup", action="store_true",
                        help="testing only: skip the backup age check (logged)")
    parser.add_argument("--dry-run", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    args = _parse(argv)
    try:
        dump = require_backup(args.backups_dir, args.max_age_hours, args.allow_stale_backup)
        report = migrate(create_engine(args.source_url), create_engine(args.target_url),
                         args.dry_run, backup=dump.name)
    except MigrationError as exc:
        logger.error("refused: %s", exc)
        return 1
    print(format_report(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
