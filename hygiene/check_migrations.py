"""Fail when the SQLAlchemy model metadata and the Alembic migration head disagree (BR-DATA-001.2).

The migrations are applied to a throwaway SQLite database, then the resulting schema is compared
with the model metadata. A single linear head is required. The check also fails on any
`create_all` call in service code, since the schema is owned by migrations only.
"""
from __future__ import annotations

import logging
import tempfile
from pathlib import Path

from hygiene.common import Finding, iter_files, read_text, rel, run_main
from hygiene.target_loader import TargetMissing, load_target

CHECK = "migrations"
FORBIDDEN_CALL = "create_all("


def _create_all_findings(root: Path, limits: dict, cfg: dict) -> list[Finding]:
    findings: list[Finding] = []
    for directory in cfg["create_all_scan_dirs"]:
        base = root / directory
        if not base.is_dir():
            continue
        for path in iter_files(base, limits, limits["general"]["python_suffixes"]):
            text = read_text(path, limits) or ""
            for number, line in enumerate(text.splitlines(), start=1):
                if FORBIDDEN_CALL in line and not line.lstrip().startswith("#"):
                    findings.append(Finding(CHECK, rel(root, path), number,
                                            "create_all is not allowed; schema changes go through Alembic"))
    return findings


def _diff_findings(root: Path, cfg: dict) -> list[Finding]:
    logging.getLogger("alembic").setLevel(logging.WARNING)
    from alembic import command
    from alembic.config import Config
    from alembic.migration import MigrationContext
    from alembic.autogenerate import compare_metadata
    from alembic.script import ScriptDirectory
    from sqlalchemy import create_engine

    base = load_target(root, cfg["base_target"], cfg["source_dirs"])
    models = load_target(root, "models", cfg["source_dirs"])
    models.register_all_tables()
    script_location = str(root / cfg["script_location"])
    alembic_cfg = Config()
    alembic_cfg.set_main_option("script_location", script_location)
    heads = ScriptDirectory.from_config(alembic_cfg).get_heads()
    if len(heads) != 1:
        return [Finding(CHECK, cfg["script_location"], 1, f"expected one migration head, found {len(heads)}")]
    with tempfile.TemporaryDirectory() as tmp:
        engine = create_engine(f"sqlite+pysqlite:///{Path(tmp, 'migration-check.db').as_posix()}")
        try:
            with engine.begin() as connection:
                alembic_cfg.attributes["connection"] = connection
                command.upgrade(alembic_cfg, "head")
                diffs = compare_metadata(MigrationContext.configure(connection), base.metadata)
        finally:
            engine.dispose()
    return [Finding(CHECK, cfg["script_location"], 1, f"model and migration head differ: {diff!r}")
            for diff in diffs]


def check(root: Path, limits: dict) -> list[Finding]:
    cfg = limits["migrations"]
    findings = _create_all_findings(root, limits, cfg)
    try:
        findings.extend(_diff_findings(root, cfg))
    except TargetMissing:
        pass
    except Exception as exc:  # models and migrations must import and run cleanly
        findings.append(Finding(CHECK, cfg["script_location"], 1, f"cannot compare models to migrations: {exc!r}"))
    return findings


if __name__ == "__main__":
    raise SystemExit(run_main(CHECK, check))
