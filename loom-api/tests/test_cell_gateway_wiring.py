"""Tests for CellAcl and CellLedger wiring in gateway credential resolution."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import pytest
import redis
from fastapi.testclient import TestClient

from config import settings
from containers.cell_quota import (
    CellLedger,
    CellLimits,
    cell_key,
    limits_from_credential,
    sanitize_cell_id,
)
from credentials import resolve
from credentials.selection import Candidate
from lib.auth import GATEWAY_HEADER
from lib.exceptions import ValidationFailed
from main import app

GATEWAY_TOKEN = "gateway-token-cell-wiring-0123456789"
PATH = "/api/internal/gateway/credential"
PROJECT = "cell-gw-proj"
FIXED_TIME = 1_700_000_000
DAY = 86400


class _MemRedis:
    """In-memory Redis script stub implementing RESERVE_LUA atomically."""

    def __init__(self) -> None:
        self.counts: dict[str, int] = {}

    def register_script(self, _lua: str):
        def _run(keys: list[str], args: list[int]) -> list[object]:
            tokens, cost_micro, rpm_cap, tpm_cap, cost_cap = [int(a) for a in args]
            checks = (
                (keys[0], 1, rpm_cap, "rpm"),
                (keys[1], tokens, tpm_cap, "tpm"),
                (keys[2], cost_micro, cost_cap, "cost"),
            )
            for key, add, cap, dim in checks:
                if cap > 0 and self.counts.get(key, 0) + add > cap:
                    return [0, dim]
            self.counts[keys[0]] = self.counts.get(keys[0], 0) + 1
            self.counts[keys[1]] = self.counts.get(keys[1], 0) + tokens
            self.counts[keys[2]] = self.counts.get(keys[2], 0) + cost_micro
            return [1]

        return _run

    def get(self, key: str) -> int | None:
        return self.counts.get(key)


class _BrokenRedis:
    def register_script(self, _lua: str):
        def _run(keys: list[str], args: list[int]) -> list[object]:
            raise redis.ConnectionError("valkey unavailable")

        return _run

    def get(self, _key: str) -> int | None:
        raise redis.ConnectionError("valkey unavailable")


class _StubDb:
    def __init__(self, rows: dict[str, Any]) -> None:
        self._rows = rows
        self.commits = 0

    def get(self, _model: Any, row_id: str) -> Any:
        return self._rows.get(row_id)

    def commit(self) -> None:
        self.commits += 1


@dataclass
class _StubCredential:
    id: str
    provider: str
    encrypted_secret: str = "enc-placeholder"
    request_limit: int | None = None
    token_limit: int | None = None
    budget_cents: int | None = None
    rpm_limit: int | None = None
    tpm_limit: int | None = None
    daily_cost_micro: int | None = None
    allowed_roles: Any = None


class _LegacyCredential:
    """Simulates a Credential row before migration 0027 adds cell columns."""

    def __init__(self, cred_id: str, provider: str) -> None:
        self.id = cred_id
        self.provider = provider
        self.encrypted_secret = "enc-legacy"


@pytest.fixture()
def recorder(monkeypatch: pytest.MonkeyPatch) -> dict[str, list[dict[str, Any]]]:
    calls: dict[str, list[dict[str, Any]]] = {"audit": [], "events": [], "decrypt": []}

    def _audit(action: str, **kwargs: Any) -> None:
        calls["audit"].append({"action": action, **kwargs})

    def _event(_db: Any, kind: str, message: str, **kwargs: Any) -> None:
        calls["events"].append({"kind": kind, "message": message, **kwargs})

    def _decrypt(raw: str) -> str:
        calls["decrypt"].append({"raw": raw})
        return f"plain-{raw}"

    monkeypatch.setattr(resolve.audit, "record", _audit)
    monkeypatch.setattr(resolve.events, "record", _event)
    monkeypatch.setattr(resolve.crypto, "decrypt", _decrypt)
    return calls


def _stub_pool(monkeypatch: pytest.MonkeyPatch, candidates: list[Candidate]) -> None:
    monkeypatch.setattr(resolve.service, "project_candidates", lambda _db, _pid, _now=None: candidates)


def test_limits_from_credential_supports_new_and_legacy_keys() -> None:
    assert limits_from_credential(None) == CellLimits()
    assert limits_from_credential(
        {"rpm_limit": 12, "tpm_limit": 4000, "daily_cost_micro": 250_000}
    ) == CellLimits(rpm=12, tpm=4000, daily_cost_micro=250_000)
    assert limits_from_credential(
        {"rpm": 5, "tpm": 900, "budget_cents": 30}
    ) == CellLimits(rpm=5, tpm=900, daily_cost_micro=300_000)
    assert limits_from_credential(
        {"request_limit": 8, "token_limit": 1500, "daily_cost_micro": 0, "budget_cents": 2}
    ) == CellLimits(rpm=8, tpm=1500, daily_cost_micro=20_000)
    assert limits_from_credential(
        {"rpm_limit": 3, "rpm": 9, "tpm_limit": 100, "tpm": 500}
    ) == CellLimits(rpm=3, tpm=100, daily_cost_micro=0)
    assert limits_from_credential(
        {"rpm_limit": -4, "tpm_limit": -2, "daily_cost_micro": -10}
    ) == CellLimits(rpm=0, tpm=0, daily_cost_micro=0)


def test_cell_acl_denies_disallowed_role_without_fallback_or_quota_burn(
    monkeypatch: pytest.MonkeyPatch, recorder: dict[str, list[dict[str, Any]]]
) -> None:
    candidates = [
        Candidate(id="cred-arch", provider="google", budget_cents=5000),
        Candidate(id="cred-open", provider="gemini", budget_cents=5000),
    ]
    _stub_pool(monkeypatch, candidates)
    rows = {
        "cred-arch": _StubCredential(
            id="cred-arch",
            provider="google",
            rpm_limit=1,
            allowed_roles=["architect"],
        ),
        "cred-open": _StubCredential(id="cred-open", provider="gemini", allowed_roles=None),
    }
    db = _StubDb(rows)
    mem = _MemRedis()
    ledger = CellLedger(mem, clock=lambda: FIXED_TIME)

    denied = resolve.resolve(db, PROJECT, "google", role="reviewer", ledger=ledger)
    assert denied is None
    assert recorder["decrypt"] == []
    assert ledger.usage(sanitize_cell_id(PROJECT, "cred-arch")) == {"rpm": 0, "tpm": 0, "cost": 0}
    assert recorder["audit"][0]["action"] == resolve.ACL_DENIED_ACTION
    assert recorder["audit"][0]["outcome"] == "failure"
    assert recorder["events"][0]["kind"] == resolve.ACL_DENIED_ACTION
    assert recorder["events"][0]["data"]["role"] == "reviewer"
    assert db.commits == 1

    allowed = resolve.resolve(db, PROJECT, "google", role="architect", ledger=ledger)
    assert allowed == {"id": "cred-arch", "provider": "google", "secret": "plain-enc-placeholder"}


@pytest.mark.parametrize("roles_value", [("dev",), {"dev"}, frozenset({"dev"}), ["  "]])
def test_cell_acl_handles_sequence_and_set_types_fail_closed(
    monkeypatch: pytest.MonkeyPatch,
    recorder: dict[str, list[dict[str, Any]]],
    roles_value: Any,
) -> None:
    _stub_pool(monkeypatch, [Candidate(id="cred-r", provider="nvidia")])
    db = _StubDb({"cred-r": _StubCredential(id="cred-r", provider="nvidia", allowed_roles=roles_value)})
    denied = resolve.resolve(db, PROJECT, "nvidia", role="qa")
    assert denied is None
    assert recorder["decrypt"] == []
    assert recorder["events"][0]["kind"] == resolve.ACL_DENIED_ACTION


def test_cell_acl_empty_role_denied_and_empty_allowed_roles_passes(
    monkeypatch: pytest.MonkeyPatch, recorder: dict[str, list[dict[str, Any]]]
) -> None:
    _stub_pool(monkeypatch, [Candidate(id="cred-e", provider="nvidia")])
    restricted = _StubDb({"cred-e": _StubCredential(id="cred-e", provider="nvidia", allowed_roles=["developer"])})
    assert resolve.resolve(restricted, PROJECT, "nvidia", role="") is None
    assert recorder["decrypt"] == []

    unrestricted = _StubDb({"cred-e": _StubCredential(id="cred-e", provider="nvidia", allowed_roles=[])})
    found = resolve.resolve(unrestricted, PROJECT, "nvidia", role="reviewer")
    assert found is not None and found["id"] == "cred-e"


def test_cell_ledger_denies_rpm_tpm_and_daily_cost_exhaustion(
    monkeypatch: pytest.MonkeyPatch, recorder: dict[str, list[dict[str, Any]]]
) -> None:
    _stub_pool(monkeypatch, [Candidate(id="cred-q", provider="nvidia")])
    mem = _MemRedis()
    ledger = CellLedger(mem, clock=lambda: FIXED_TIME)
    cell = sanitize_cell_id(PROJECT, "cred-q")

    rpm_db = _StubDb({"cred-q": _StubCredential(id="cred-q", provider="nvidia", rpm_limit=1)})
    assert resolve.resolve(rpm_db, PROJECT, "nvidia", ledger=ledger) is not None
    assert resolve.resolve(rpm_db, PROJECT, "nvidia", ledger=ledger) is None
    assert recorder["events"][-1]["kind"] == resolve.EXHAUSTED_EVENT
    assert recorder["events"][-1]["data"]["exceeded"] == "rpm"
    assert recorder["events"][-1]["data"]["cell_id"] == cell
    assert rpm_db.commits == 1

    tpm_db = _StubDb({"cred-q": _StubCredential(id="cred-q", provider="nvidia", tpm_limit=100)})
    assert resolve.resolve(tpm_db, PROJECT, "nvidia", estimated_tokens=60, ledger=ledger) is not None
    assert resolve.resolve(tpm_db, PROJECT, "nvidia", estimated_tokens=50, ledger=ledger) is None
    assert recorder["events"][-1]["data"]["exceeded"] == "tpm"
    assert ledger.usage(cell)["tpm"] == 60

    cost_db = _StubDb({"cred-q": _StubCredential(id="cred-q", provider="nvidia", daily_cost_micro=500)})
    assert ledger.reserve(cell, CellLimits(daily_cost_micro=500), cost_micro=501) == (False, "cost")
    mem.counts[cell_key(cell, "cost", FIXED_TIME // DAY)] = 501
    assert resolve.resolve(cost_db, PROJECT, "nvidia", ledger=ledger) is None
    assert recorder["events"][-1]["kind"] == resolve.EXHAUSTED_EVENT
    assert recorder["events"][-1]["data"]["exceeded"] == "cost"


def test_cell_ledger_legacy_limits_and_unavailable_store_fail_closed(
    monkeypatch: pytest.MonkeyPatch, recorder: dict[str, list[dict[str, Any]]]
) -> None:
    _stub_pool(monkeypatch, [Candidate(id="cred-leg", provider="openai")])
    ledger = CellLedger(_MemRedis(), clock=lambda: FIXED_TIME)
    db = _StubDb({"cred-leg": _StubCredential(id="cred-leg", provider="openai", request_limit=1)})
    assert resolve.resolve(db, PROJECT, "openai", ledger=ledger) is not None
    assert resolve.resolve(db, PROJECT, "openai", ledger=ledger) is None
    assert recorder["events"][-1]["data"]["exceeded"] == "rpm"

    broken = CellLedger(_BrokenRedis(), clock=lambda: FIXED_TIME)
    db_broken = _StubDb({"cred-leg": _StubCredential(id="cred-leg", provider="openai", rpm_limit=5)})
    assert resolve.resolve(db_broken, PROJECT, "openai", ledger=broken) is None
    assert recorder["events"][-1]["data"]["exceeded"] == "quota_store_unavailable"

    db_neg = _StubDb({"cred-leg": _StubCredential(id="cred-leg", provider="openai", tpm_limit=50)})
    with pytest.raises(ValidationFailed):
        resolve.resolve(db_neg, PROJECT, "openai", estimated_tokens=-1, ledger=ledger)


def test_gateway_route_forwards_role_and_estimated_tokens(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "gateway_token", GATEWAY_TOKEN)
    captured: list[dict[str, Any]] = []

    def _fake_resolve(
        _db: Any,
        project_id: str,
        provider: str,
        exclude: frozenset[str] = frozenset(),
        now: Any = None,
        role: str | None = None,
        estimated_tokens: int = 0,
        ledger: Any = None,
    ) -> dict[str, str] | None:
        captured.append(
            {
                "project_id": project_id,
                "provider": provider,
                "exclude": exclude,
                "role": role,
                "estimated_tokens": estimated_tokens,
            }
        )
        if role == "blocked":
            return None
        return {"id": "cred-1", "provider": provider, "secret": "fake-secret-value"}

    monkeypatch.setattr(resolve, "resolve", _fake_resolve)
    client = TestClient(app)
    headers = {GATEWAY_HEADER: GATEWAY_TOKEN}

    ok = client.post(
        PATH,
        json={"project_id": PROJECT, "provider": "nvidia", "role": "coder", "estimated_tokens": 250},
        headers=headers,
    )
    assert ok.status_code == 200
    assert ok.headers["cache-control"] == "no-store"
    assert ok.json() == {
        "credential": {"credential_id": "cred-1", "provider": "nvidia", "secret": "fake-secret-value"}
    }
    assert captured[-1] == {
        "project_id": PROJECT,
        "provider": "nvidia",
        "exclude": frozenset(),
        "role": "coder",
        "estimated_tokens": 250,
    }

    denied = client.post(
        PATH,
        json={"project_id": PROJECT, "provider": "nvidia", "role": "blocked", "estimated_tokens": 900},
        headers=headers,
    )
    assert denied.status_code == 200 and denied.json() == {"credential": None}

    defaults = client.post(PATH, json={"project_id": PROJECT, "provider": "nvidia"}, headers=headers)
    assert defaults.status_code == 200
    assert captured[-1]["role"] is None and captured[-1]["estimated_tokens"] == 0

    bad_tokens = client.post(
        PATH,
        json={"project_id": PROJECT, "provider": "nvidia", "estimated_tokens": -5},
        headers=headers,
    )
    assert bad_tokens.status_code == 422

    bad_role = client.post(
        PATH,
        json={"project_id": PROJECT, "provider": "nvidia", "role": "x" * 65},
        headers=headers,
    )
    assert bad_role.status_code == 422


@pytest.mark.parametrize(
    ("requested", "stored"),
    [
        ("gemini", "google"),
        ("google", "gemini"),
        ("copilot", "github_copilot"),
        ("github-copilot", "github_copilot"),
    ],
)
def test_resolve_backward_compatible_signature_and_aliases(
    monkeypatch: pytest.MonkeyPatch,
    recorder: dict[str, list[dict[str, Any]]],
    requested: str,
    stored: str,
) -> None:
    _stub_pool(monkeypatch, [Candidate(id="cred-a", provider=stored)])
    db = _StubDb({"cred-a": _LegacyCredential("cred-a", stored)})
    monkeypatch.setattr(
        resolve,
        "reserve_for_cell",
        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("should not reserve without active limits")),
    )
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    found = resolve.resolve(db, PROJECT, requested, frozenset(), now)
    assert found == {"id": "cred-a", "provider": stored, "secret": "plain-enc-legacy"}
    assert len(recorder["decrypt"]) == 1
