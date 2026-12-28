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
