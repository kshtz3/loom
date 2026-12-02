"""Settings of the acceptance and chaos suites: the only module here that reads the environment."""
from __future__ import annotations

import os

LIVE_CHAOS = os.environ.get("LOOM_LIVE_CHAOS") == "1"
CHAOS_API_URL = os.environ.get("LOOM_CHAOS_API_URL", "http://127.0.0.1:7060")
ACCEPTANCE_URL = os.environ.get("LOOM_ACCEPTANCE_URL")
ACCEPTANCE_TOKEN = os.environ.get("LOOM_ACCEPTANCE_TOKEN", "")
EVIDENCE_DIR = os.environ.get("LOOM_ACCEPTANCE_EVIDENCE_DIR")