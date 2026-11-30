#!/usr/bin/env python3
"""Gate for destructive or migrating scripts.

Exits 0 only when a `*.verified` marker exists in the backups directory that
is newer than the allowed age AND the dump it describes still matches the
SHA-256 recorded in the marker. Otherwise exits non-zero.

Usage:
    python scripts/require_verified_backup.py [--backups-dir DIR] [--max-age-hours N]

Other scripts can import `require_verified_backup()` and call it first.
Environment: LOOM_BACKUP_MAX_AGE_HOURS sets the default age (24 if unset).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

DEFAULT_MAX_AGE_HOURS = 24.0
MARKER_SUFFIX = ".verified"
CHUNK = 1024 * 1024


class BackupNotVerified(Exception):
    """Raised when no acceptable verified backup exists."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _parse_time(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def check_marker(marker: Path, max_age: timedelta, now: datetime) -> Path:
    """Validate one marker. Returns the dump path or raises BackupNotVerified."""
    try:
        info = json.loads(marker.read_text(encoding="utf-8"))
        dump_name = info["dump"]
        expected = info["sha256"]
        verified_at = _parse_time(info["verified_at"])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise BackupNotVerified(f"{marker.name}: unreadable marker ({type(exc).__name__})")
    if now - verified_at > max_age:
        raise BackupNotVerified(f"{marker.name}: marker is older than the allowed age")
    if verified_at - now > timedelta(minutes=5):
        raise BackupNotVerified(f"{marker.name}: marker timestamp is in the future")
    dump = marker.parent / Path(dump_name).name
    if not dump.is_file():
        raise BackupNotVerified(f"{marker.name}: dump file {dump.name} is missing")
    if sha256_file(dump) != expected:
        raise BackupNotVerified(f"{marker.name}: dump checksum mismatch")
    return dump


def require_verified_backup(
    backups_dir: Path,
    max_age_hours: float = DEFAULT_MAX_AGE_HOURS,
    now: datetime | None = None,
) -> Path:
    """Return the newest valid dump path, or raise BackupNotVerified."""
    now = now or datetime.now(timezone.utc)
    max_age = timedelta(hours=max_age_hours)
    markers = sorted(backups_dir.glob(f"*{MARKER_SUFFIX}")) if backups_dir.is_dir() else []
    if not markers:
        raise BackupNotVerified(f"no {MARKER_SUFFIX} marker found in {backups_dir}")
    errors: list[str] = []
    for marker in reversed(markers):
        try:
            return check_marker(marker, max_age, now)
        except BackupNotVerified as exc:
            errors.append(str(exc))
    raise BackupNotVerified("; ".join(errors))


def main(argv: list[str] | None = None) -> int:
    default_age = float(os.environ.get("LOOM_BACKUP_MAX_AGE_HOURS", DEFAULT_MAX_AGE_HOURS))
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--backups-dir", type=Path, default=Path(__file__).resolve().parent.parent / "backups")
    parser.add_argument("--max-age-hours", type=float, default=default_age)
    args = parser.parse_args(argv)
    try:
        dump = require_verified_backup(args.backups_dir, args.max_age_hours)
    except BackupNotVerified as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 1
    print(f"OK: verified backup {dump.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
