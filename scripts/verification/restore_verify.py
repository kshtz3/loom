#!/usr/bin/env python3
"""Verify a Loom PostgreSQL backup by restoring it to a clean target database.

Recovery objectives:
  - RPO (Recovery Point Objective): 24 hours (enforced via verified backup max age)
  - RTO (Recovery Time Objective): 1 hour (automated restore and row-count check)

Safety rules:
  - Files in backups/ are read-only inputs and are never modified.
  - Refuses to restore into the live 'loom' database.

Usage:
    python scripts/verification/restore_verify.py --backups-dir backups --target-url postgresql://...
    python scripts/verification/restore_verify.py --backups-dir backups --docker-container loom-db
"""
from __future__ import annotations

import argparse
import logging
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from require_verified_backup import BackupNotVerified, require_verified_backup  # noqa: E402

RPO_HOURS = 24.0
RTO_MINUTES = 60
LIVE_DB_NAME = "loom"
DEFAULT_RESTORE_DB = "loom_restore_verify"

logger = logging.getLogger(__name__)


class RestoreVerificationError(Exception):
    """Raised when backup restoration or post-restore verification fails."""


@dataclass(frozen=True)
class RestoreCounts:
    """Row counts observed in the restored database."""

    projects: int
    tasks: int
    audit_log: int
    alembic_version: str


def _validate_target_db_name(db_name: str) -> None:
    """Reject empty or live database names to prevent accidental overwrites."""
    cleaned = db_name.strip().lstrip("/")
    if not cleaned:
        raise RestoreVerificationError("Target database name must not be empty.")
    if cleaned == LIVE_DB_NAME:
        raise RestoreVerificationError(
            f"Refusing to restore into live '{LIVE_DB_NAME}' database."
        )


def _normalize_sqlalchemy_url(url: str) -> str:
    """Normalize postgres:// or postgresql:// URLs to use psycopg3."""
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


def restore_dump_to_url(dump_path: Path, target_url: str) -> None:
    """Restore a custom-format pg_dump file into target_url using pg_restore."""
    parsed = urlparse(target_url)
    _validate_target_db_name(parsed.path)
    cmd = [
        "pg_restore",
        "--clean",
        "--if-exists",
        "--no-owner",
        "--dbname",
        target_url,
        str(dump_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        detail = proc.stderr.strip()[:500]
        raise RestoreVerificationError(f"pg_restore failed ({proc.returncode}): {detail}")


def restore_dump_in_container(
    dump_path: Path,
    docker_container: str,
    target_db: str,
) -> None:
    """Stream a custom-format dump into pg_restore inside a running Postgres container."""
    _validate_target_db_name(target_db)
    cmd = [
        "docker",
        "exec",
        "-i",
        docker_container,
        "sh",
        "-c",
        f'pg_restore --clean --if-exists --no-owner -U "$POSTGRES_USER" -d "{target_db}"',
    ]
    with dump_path.open("rb") as handle:
        proc = subprocess.run(cmd, stdin=handle, capture_output=True, check=False)
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", "replace").strip()[:500]
        raise RestoreVerificationError(
            f"Container pg_restore failed ({proc.returncode}): {detail}"
        )


def verify_restored_counts(
    engine: Engine,
    min_projects: int = 0,
    min_tasks: int = 0,
    min_audit: int = 0,
) -> RestoreCounts:
    """Query core tables and Alembic version in the restored database."""
    with engine.connect() as conn:
        projects = int(conn.execute(text("SELECT count(*) FROM projects")).scalar_one())
        tasks = int(conn.execute(text("SELECT count(*) FROM tasks")).scalar_one())
        audit_log = int(conn.execute(text("SELECT count(*) FROM audit_log")).scalar_one())
        version = str(
            conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        )
    if projects < min_projects:
        raise RestoreVerificationError(
            f"projects count {projects} is below minimum {min_projects}"
        )
    if tasks < min_tasks:
        raise RestoreVerificationError(
            f"tasks count {tasks} is below minimum {min_tasks}"
        )
    if audit_log < min_audit:
        raise RestoreVerificationError(
            f"audit_log count {audit_log} is below minimum {min_audit}"
        )
    return RestoreCounts(
        projects=projects,
        tasks=tasks,
        audit_log=audit_log,
        alembic_version=version,
    )


def _build_parser() -> argparse.ArgumentParser:
    """Construct the CLI argument parser."""
    default_backups = Path(__file__).resolve().parents[2] / "backups"
    parser = argparse.ArgumentParser(
        description="Verify a Loom backup by restoring to a clean target database."
    )
    parser.add_argument("--backups-dir", type=Path, default=default_backups)
    parser.add_argument("--max-age-hours", type=float, default=RPO_HOURS)
    parser.add_argument("--target-url", default=None)
    parser.add_argument("--docker-container", default=None)
    parser.add_argument("--target-db", default=DEFAULT_RESTORE_DB)
    parser.add_argument("--min-projects", type=int, default=0)
    parser.add_argument("--min-tasks", type=int, default=0)
    parser.add_argument("--min-audit", type=int, default=0)
    parser.add_argument("--verify-only", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run verified backup check, optional pg_restore, and core table verification."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    args = _build_parser().parse_args(argv)
    try:
        dump = require_verified_backup(args.backups_dir, args.max_age_hours)
        logger.info("Verified backup dump: %s", dump.name)
        if args.verify_only:
            return 0
        if args.docker_container:
            restore_dump_in_container(dump, args.docker_container, args.target_db)
            return 0
        if args.target_url:
            restore_dump_to_url(dump, args.target_url)
            engine = create_engine(_normalize_sqlalchemy_url(args.target_url))
            try:
                counts = verify_restored_counts(
                    engine,
                    min_projects=args.min_projects,
                    min_tasks=args.min_tasks,
                    min_audit=args.min_audit,
                )
            finally:
                engine.dispose()
            logger.info(
                "Restore verified (head=%s, projects=%d, tasks=%d, audit_log=%d)",
                counts.alembic_version,
                counts.projects,
                counts.tasks,
                counts.audit_log,
            )
            return 0
        raise RestoreVerificationError(
            "Provide --target-url, --docker-container, or --verify-only."
        )
    except (BackupNotVerified, RestoreVerificationError, OSError) as exc:
        logger.error("Restore verification failed: %s", exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
