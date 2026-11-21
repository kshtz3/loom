"""Report en-dash (U+2013) and em-dash (U+2014) characters in repository files.

Standard library only. Walks the repository root (two levels above this file),
skips excluded directories and binary files, prints one ``path:line`` per hit
and exits 1 when any hit exists, 0 otherwise.

Usage: python scripts/verification/check_dashes.py [root]
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Iterator

DASHES = ("\u2013", "\u2014")

SKIP_DIRS = frozenset(
    {
        "backups",
        "runner-logs",
        "__pycache__",
        ".hypothesis",
        ".git",
        ".pytest_cache",
        "node_modules",
        ".venv",
        "venv",
    }
)

BINARY_EXTENSIONS = frozenset(
    {
        ".zip", ".dump", ".gz", ".tar", ".7z",
        ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".ico", ".webp", ".svgz",
        ".pdf", ".woff", ".woff2", ".ttf", ".otf", ".eot",
        ".pyc", ".pyo", ".exe", ".dll", ".so", ".db", ".sqlite",
    }
)


def iter_files(root: Path) -> Iterator[Path]:
    """Yield candidate text files under root, pruning skipped directories."""
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for name in sorted(filenames):
            path = Path(dirpath) / name
            if path.suffix.lower() not in BINARY_EXTENSIONS:
                yield path


def read_text(path: Path) -> str | None:
    """Return file text, or None when the file is binary or unreadable."""
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if b"\x00" in data[:8192]:
        return None
    return data.decode("utf-8", errors="replace")


def find_hits(path: Path) -> list[int]:
    """Return the 1-based line numbers in path that contain a dash."""
    text = read_text(path)
    if text is None:
        return []
    return [
        number
        for number, line in enumerate(text.splitlines(), start=1)
        if any(dash in line for dash in DASHES)
    ]


def main(argv: list[str]) -> int:
    """Scan the repository and print path:line for every hit."""
    default_root = Path(__file__).resolve().parents[2]
    root = Path(argv[1]).resolve() if len(argv) > 1 else default_root
    hits = 0
    for path in iter_files(root):
        rel = path.relative_to(root).as_posix()
        for number in find_hits(path):
            sys.stdout.write(f"{rel}:{number}\n")
            hits += 1
    if hits:
        sys.stdout.write(f"check_dashes: {hits} hit(s) found\n")
        return 1
    sys.stdout.write("check_dashes: no en-dash or em-dash characters found\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
