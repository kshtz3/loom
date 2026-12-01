"""Put the gateway source folder on the import path for tests run outside the container."""
import sys
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import pytest

from config import settings

SERVICE_TOKEN = "test-gateway-service-token-0001"
AUTH = {"Authorization": f"Bearer {SERVICE_TOKEN}"}


@pytest.fixture(autouse=True)
def gateway_service_token(monkeypatch: pytest.MonkeyPatch) -> None:
    """Give every test a known inbound service token."""
    monkeypatch.setattr(settings, "gateway_token", SERVICE_TOKEN)
