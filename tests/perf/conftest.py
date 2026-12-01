"""Perf suite bootstrap: loom-api imported against the loom_test database and Valkey database 15 only."""
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import pytest

TEST_DB = "loom_test"
TEST_VALKEY_DB = 15
APP_SRC = Path(os.environ.get("LOOM_PERF_APP_SRC", "/app/src"))


def _guard() -> None:
    url = os.environ.get("LOOM_DATABASE_URL", "")
    if not url.rstrip("/").endswith(TEST_DB):
        pytest.exit("perf suite refuses to run: LOOM_DATABASE_URL must end in loom_test (use run_repo_tests.sh)",
                    returncode=2)
    parts = urlsplit(os.environ.get("LOOM_VALKEY_URL", "") or "redis://loom-redis:6379/0")
    os.environ["LOOM_VALKEY_URL"] = urlunsplit(parts._replace(path=f"/{TEST_VALKEY_DB}"))


_guard()
if str(APP_SRC) not in sys.path:
    sys.path.insert(0, str(APP_SRC))
