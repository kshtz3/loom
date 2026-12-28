"""Unit tests for sanctioned multi-provider auth hub metadata."""
from orchestrator import auth_hub


class _DummyCatalog:
    def __call__(self, _db, _project_id=None):
        return [
            {"id": "nvidia", "label": "NVIDIA Nemotron", "configured": True, "credential_count": 1},
            {"id": "kiro", "label": "Kiro", "configured": False, "credential_count": 0},
            {"id": "github_copilot", "label": "GitHub Copilot", "configured": False, "credential_count": 0},
            {"id": "google", "label": "Google Gemini", "configured": False, "credential_count": 0},
        ]


def test_auth_hub_never_scrapes_external_tokens(monkeypatch):
    monkeypatch.setattr(auth_hub.llm_fallback, "provider_catalog", _DummyCatalog())
    monkeypatch.setattr(auth_hub.shutil, "which", lambda name: "/usr/bin/kiro" if name == "kiro" else None)

    result = auth_hub.auth_hub_status(None, "loom")
    assert result["policy"] == "sanctioned_auth_only"
    by_id = {item["id"]: item for item in result["providers"]}
    assert by_id["kiro"]["cli_detected"] is True
    assert by_id["github_copilot"]["auth_method"] == "oauth_device_flow"
    assert by_id["google"]["auth_method"] == "api_key_or_mcp"
    for item in result["providers"]:
        assert item["external_token_scraping"] is False


class _FakeHttpResponse:
    def __init__(self, payload: dict):
        self._payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return self._payload


def test_github_device_flow_fails_closed_without_client_id(monkeypatch):
    monkeypatch.setattr(auth_hub.settings, "github_oauth_client_id", "")
    res = auth_hub.start_github_device_flow()
    assert res["ok"] is False
    assert res["error"] == "missing_client_id"


def test_github_device_flow_start_and_poll_never_echo_raw_token(monkeypatch):
    monkeypatch.setattr(auth_hub.settings, "github_oauth_client_id", "Iv1.demo123456")

    def _fake_post(url, data=None, headers=None, timeout=None):
        if "device/code" in url:
            return _FakeHttpResponse({
                "device_code": "dev_abc",
                "user_code": "ABCD-1234",
                "verification_uri": "https://github.com/login/device",
                "expires_in": 900,
                "interval": 5,
            })
        return _FakeHttpResponse({"access_token": "gho_super_secret", "token_type": "bearer", "scope": "read:user"})

    monkeypatch.setattr(auth_hub.httpx, "post", _fake_post)
    started = auth_hub.start_github_device_flow()
    assert started["ok"] is True
    assert started["user_code"] == "ABCD-1234"

    polled = auth_hub.poll_github_device_token("dev_abc")
    assert polled["ok"] is True
    assert polled["status"] == "authorized"
    assert "gho_super_secret" not in str(polled)
