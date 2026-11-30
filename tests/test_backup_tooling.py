"""Unit tests for the verified backup tooling (task 1.5).

Covers checksum mismatch detection, missing marker refusal and stale marker
refusal. No database is required: only the verification/gating logic is tested.
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from require_verified_backup import (  # noqa: E402
    BackupNotVerified,
    check_marker,
    require_verified_backup,
    sha256_file,
)

FIXED_NOW = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)


def _write_marker(backups_dir: Path, dump_name: str, digest: str, verified_at: datetime) -> Path:
    marker = backups_dir / f"{dump_name}.verified"
    marker.write_text(
        '{"dump": "%s", "manifest": "%s.manifest.json", "sha256": "%s", '
        '"verified_at": "%s"}\n'
        % (dump_name, dump_name, digest, verified_at.isoformat()),
        encoding="utf-8",
    )
    return marker


def test_missing_marker_refusal(tmp_path: Path) -> None:
    backups_dir = tmp_path / "backups"
    backups_dir.mkdir()
    try:
        require_verified_backup(backups_dir, now=FIXED_NOW)
    except BackupNotVerified as exc:
        assert "no .verified marker found" in str(exc)
    else:
        raise AssertionError("expected BackupNotVerified")


def test_stale_marker_refusal(tmp_path: Path) -> None:
    backups_dir = tmp_path / "backups"
    backups_dir.mkdir()
    dump = backups_dir / "loom-db-20260601-120000.dump"
    dump.write_bytes(b"backup-payload")
    digest = sha256_file(dump)
    old = FIXED_NOW - timedelta(hours=30)
    _write_marker(backups_dir, dump.name, digest, old)
    try:
        require_verified_backup(backups_dir, max_age_hours=24, now=FIXED_NOW)
    except BackupNotVerified as exc:
        assert "older than the allowed age" in str(exc)
    else:
        raise AssertionError("expected BackupNotVerified")


def test_checksum_mismatch_refusal(tmp_path: Path) -> None:
    backups_dir = tmp_path / "backups"
    backups_dir.mkdir()
    dump = backups_dir / "loom-db-20260601-120000.dump"
    dump.write_bytes(b"backup-payload")
    _write_marker(backups_dir, dump.name, "00" * 32, FIXED_NOW)
    try:
        require_verified_backup(backups_dir, now=FIXED_NOW)
    except BackupNotVerified as exc:
        assert "checksum mismatch" in str(exc)
    else:
        raise AssertionError("expected BackupNotVerified")


def test_missing_dump_refusal(tmp_path: Path) -> None:
    backups_dir = tmp_path / "backups"
    backups_dir.mkdir()
    _write_marker(backups_dir, "loom-db-missing.dump", "00" * 32, FIXED_NOW)
    try:
        require_verified_backup(backups_dir, now=FIXED_NOW)
    except BackupNotVerified as exc:
        assert "dump file loom-db-missing.dump is missing" in str(exc)
    else:
        raise AssertionError("expected BackupNotVerified")


def test_valid_marker_is_accepted(tmp_path: Path) -> None:
    backups_dir = tmp_path / "backups"
    backups_dir.mkdir()
    dump = backups_dir / "loom-db-20260601-120000.dump"
    dump.write_bytes(b"backup-payload")
    digest = sha256_file(dump)
    _write_marker(backups_dir, dump.name, digest, FIXED_NOW)
    result = require_verified_backup(backups_dir, now=FIXED_NOW)
    assert result == dump


def test_check_marker_rejects_future_timestamp(tmp_path: Path) -> None:
    backups_dir = tmp_path / "backups"
    backups_dir.mkdir()
    dump = backups_dir / "loom-db-20260601-120000.dump"
    dump.write_bytes(b"backup-payload")
    digest = sha256_file(dump)
    future = FIXED_NOW + timedelta(minutes=10)
    _write_marker(backups_dir, dump.name, digest, future)
    try:
        check_marker(backups_dir / f"{dump.name}.verified", timedelta(hours=24), FIXED_NOW)
    except BackupNotVerified as exc:
        assert "in the future" in str(exc)
    else:
        raise AssertionError("expected BackupNotVerified")
