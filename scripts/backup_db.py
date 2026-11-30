#!/usr/bin/env python3
"""Create a verified Postgres backup.

Steps: pg_dump (custom format) to a NEW file in backups/, write a SHA-256
manifest, re-read the dump and compare the checksum, then write a `.verified`
marker. Existing files in backups/ are never overwritten (files are opened
with exclusive creation).

Connection (credentials are never printed and never put on a command line):
  * Local pg_dump:  set LOOM_BACKUP_DATABASE_URL, or PGHOST/PGPORT/PGUSER/
    PGPASSWORD/PGDATABASE in the environment.
  * Via a running container:  --docker-container NAME  (runs pg_dump inside it
    with the container's own POSTGRES_USER and POSTGRES_DB; nothing is stopped
    or removed).

Usage:
    python scripts/backup_db.py [--backups-dir DIR] [--docker-container NAME]
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
from require_verified_backup import sha256_file  # noqa: E402

CHUNK = 1024 * 1024


class BackupError(Exception):
    """Raised when a backup cannot be produced or verified."""


def _env_from_url(url: str) -> tuple[dict[str, str], str]:
    """Split a database URL into PG* environment values and the database name."""
    parsed = urlparse(url.replace("postgresql+psycopg://", "postgresql://"))
    env: dict[str, str] = {}
    if parsed.hostname:
        env["PGHOST"] = parsed.hostname
    if parsed.port:
        env["PGPORT"] = str(parsed.port)
    if parsed.username:
        env["PGUSER"] = unquote(parsed.username)
    if parsed.password:
        env["PGPASSWORD"] = unquote(parsed.password)
    database = parsed.path.lstrip("/")
    if database:
        env["PGDATABASE"] = database
    return env, database


def _stream_to_file(cmd: list[str], env: dict[str, str], target: Path) -> None:
    with target.open("xb") as out:
        proc = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        assert proc.stdout is not None and proc.stderr is not None
        for chunk in iter(lambda: proc.stdout.read(CHUNK), b""):
            out.write(chunk)
        err = proc.stderr.read().decode("utf-8", "replace").strip()
        code = proc.wait()
    if code != 0:
        raise BackupError(f"pg_dump failed with exit code {code}: {err[:500]}")


def run_dump(target: Path, docker_container: str | None) -> str:
    """Write the dump to `target`. Returns the database name (no credentials)."""
    env = dict(os.environ)
    if docker_container:
        cmd = [
            "docker", "exec", docker_container, "sh", "-c",
            'pg_dump -Fc -U "$POSTGRES_USER" -d "$POSTGRES_DB"',
        ]
        database = "container:" + docker_container
    else:
        url = os.environ.get("LOOM_BACKUP_DATABASE_URL")
        database = os.environ.get("PGDATABASE", "")
        if url:
            extra, database = _env_from_url(url)
            env.update(extra)
        cmd = ["pg_dump", "-Fc"]
    _stream_to_file(cmd, env, target)
    return database


def write_new(path: Path, text: str) -> None:
    with path.open("x", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def create_verified_backup(backups_dir: Path, docker_container: str | None = None, now: datetime | None = None) -> Path:
    """Run the full backup and verification flow. Returns the marker path."""
    backups_dir.mkdir(parents=True, exist_ok=True)
    started = now or datetime.now(timezone.utc)
    stem = "loom-db-" + started.strftime("%Y%m%d-%H%M%S")
    dump = backups_dir / f"{stem}.dump"
    manifest = backups_dir / f"{stem}.manifest.json"
    marker = backups_dir / f"{stem}.verified"
    for path in (dump, manifest, marker):
        if path.exists():
            raise BackupError(f"refusing to overwrite existing file {path.name}")

    try:
        database = run_dump(dump, docker_container)
    except (BackupError, OSError):
        if dump.exists():
            dump.unlink()  # only the partial file this run just created
        raise
    size = dump.stat().st_size
    if size == 0:
        raise BackupError("dump is empty")
    digest = sha256_file(dump)
    write_new(manifest, json.dumps({
        "dump": dump.name,
        "sha256": digest,
        "size_bytes": size,
        "database": database,
        "created_at": started.isoformat(),
    }, indent=2) + "\n")

    # Re-read from disk and compare against the manifest value.
    recorded = json.loads(manifest.read_text(encoding="utf-8"))["sha256"]
    if sha256_file(dump) != recorded:
        raise BackupError("checksum verification failed after write; no marker written")

    write_new(marker, json.dumps({
        "dump": dump.name,
        "manifest": manifest.name,
        "sha256": digest,
        "verified_at": datetime.now(timezone.utc).isoformat(),
    }, indent=2) + "\n")
    return marker


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--backups-dir", type=Path, default=Path(__file__).resolve().parent.parent / "backups")
    parser.add_argument("--docker-container", default=None, help="run pg_dump inside this running container")
    args = parser.parse_args(argv)
    try:
        marker = create_verified_backup(args.backups_dir, args.docker_container)
    except (BackupError, OSError) as exc:
        print(f"BACKUP FAILED: {exc}", file=sys.stderr)
        return 1
    print(f"Verified backup written: {marker.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
