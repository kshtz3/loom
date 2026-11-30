"""Operator command that re-encrypts every stored credential under a new encryption key.

Usage: python -m credentials.rotate --new-key-file /path/to/new.key

The current key is the configured LOOM_ENCRYPTION_KEY. The new key is read from a file so it never
appears in a process list or shell history. After the command succeeds, put the new key in .env and
restart loom-api. The command prints a count only, never a key or secret.
"""
import argparse
import sys
from pathlib import Path

from config import settings
from credentials import service
from lib.db import session_scope

MIN_KEY_LENGTH = 16


def read_new_key(path: Path) -> str:
    key = path.read_text(encoding="utf-8").strip()
    if len(key) < MIN_KEY_LENGTH:
        raise SystemExit(f"new key must be at least {MIN_KEY_LENGTH} characters")
    return key


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Re-encrypt stored credentials under a new key")
    parser.add_argument("--new-key-file", type=Path, required=True)
    args = parser.parse_args(argv)
    new_key = read_new_key(args.new_key_file)
    if not settings.encryption_key:
        raise SystemExit("LOOM_ENCRYPTION_KEY is not configured")
    with session_scope() as db:
        count = service.rotate_encryption_key(db, settings.encryption_key, new_key)
    sys.stdout.write(f"re-encrypted {count} credential(s)\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
