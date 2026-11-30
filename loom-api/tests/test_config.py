"""Startup validation of the config module."""
import logging

import pytest

import config

GOOD = {
    "LOOM_DATABASE_URL": "postgresql+psycopg://u:p@host/db",
    "LOOM_API_TOKEN": "operator-token-0123456789",
    "LOOM_RUNNER_TOKEN": "runner-token-0123456789",
}
CLEARED = (*GOOD, "LOOM_SIGNING_KEY", "LOOM_ENCRYPTION_KEY", "LOOM_OLLAMA_URL", "CONDUCTOR_OLLAMA_URL")


def _set_env(monkeypatch: pytest.MonkeyPatch, **overrides: str | None) -> None:
    for name in CLEARED:
        monkeypatch.delenv(name, raising=False)
    for name, value in {**GOOD, **overrides}.items():
        if value is not None:
            monkeypatch.setenv(name, value)


def test_valid_configuration_loads(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_env(monkeypatch)
    assert config.load_settings().api_token == GOOD["LOOM_API_TOKEN"]


@pytest.mark.parametrize("name", sorted(GOOD))
def test_missing_required_variable_is_named(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    _set_env(monkeypatch, **{name: None})
    with pytest.raises(config.ConfigError) as caught:
        config.load_settings()
    assert caught.value.variables == [name]


@pytest.mark.parametrize("name,value", [
    ("LOOM_API_TOKEN", "dev-operator-token-change-me"),
    ("LOOM_RUNNER_TOKEN", "change-me-runner-token-min-16-chars"),
    ("LOOM_API_TOKEN", "short"),
    ("LOOM_SIGNING_KEY", "change-me-signing-key-0123456"),
    ("LOOM_ENCRYPTION_KEY", "tiny"),
])
def test_insecure_default_is_rejected(monkeypatch: pytest.MonkeyPatch, name: str, value: str) -> None:
    _set_env(monkeypatch, **{name: value})
    with pytest.raises(config.ConfigError) as caught:
        config.load_settings()
    assert caught.value.variables == [name]


def test_strong_signing_and_encryption_keys_are_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_env(monkeypatch, LOOM_SIGNING_KEY="k" * 32, LOOM_ENCRYPTION_KEY="e" * 32)
    assert config.load_settings().signing_key == "k" * 32


def test_legacy_variable_logs_warning_and_continues(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _set_env(monkeypatch, CONDUCTOR_OLLAMA_URL="http://legacy:11434")
    with caplog.at_level(logging.WARNING, logger="config"):
        loaded = config.load_settings()
    assert "CONDUCTOR_OLLAMA_URL" in caplog.text and "LOOM_OLLAMA_URL" in caplog.text
    assert loaded.ollama_url != "http://legacy:11434"


def test_exit_is_non_zero_and_prints_variable_name(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _set_env(monkeypatch, LOOM_API_TOKEN=None)
    with pytest.raises(SystemExit) as caught:
        config._load_or_exit()
    assert caught.value.code not in (0, None)
    assert "LOOM_API_TOKEN" in capsys.readouterr().err
