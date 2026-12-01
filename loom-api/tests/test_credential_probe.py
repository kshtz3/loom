"""Credential connection probe: checks, masking and rejection of unauthenticated callers."""
from services import gateway_client
from tests.m8_support import make_bed

SECRET = "sk-m8-fake-secret-0001"


def _create(bed) -> str:
    reply = bed.client.post("/api/credentials", headers=bed.admin, json={"provider": "m8-prov", "secret": SECRET})
    assert reply.status_code == 201, reply.text
    return reply.json()["id"]


def test_probe_passes_when_the_gateway_lists_the_provider(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(gateway_client, "health", lambda: {"reachable": True, "status": "ok"})
    monkeypatch.setattr(gateway_client, "list_models",
                        lambda: [{"provider": "m8-prov", "model": "m8-model"}, {"provider": "other", "model": "x"}])
    with make_bed(tmp_path) as bed:
        credential_id = _create(bed)
        reply = bed.client.post(f"/api/credentials/{credential_id}/test", headers=bed.admin)
        body = reply.json()
        assert reply.status_code == 200 and body["ok"] is True and body["models"] == ["m8-model"]
        assert set(body["checks"]) == {"secret_decrypts", "gateway_reachable", "provider_listed", "headroom"}
        assert body["masked"].startswith("****") and SECRET not in reply.text


def test_probe_reports_an_unreachable_gateway(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(gateway_client, "health", lambda: {"reachable": False, "status": "unreachable"})
    with make_bed(tmp_path) as bed:
        body = bed.client.post(f"/api/credentials/{_create(bed)}/test", headers=bed.admin).json()
        assert body["ok"] is False and body["checks"]["gateway_reachable"]["ok"] is False
        assert body["checks"]["secret_decrypts"]["ok"] is True and body["models"] == []


def test_probe_errors_and_authentication(tmp_path) -> None:
    with make_bed(tmp_path) as bed:
        assert bed.client.post("/api/credentials/cred-missing/test", headers=bed.admin).status_code == 404
        assert bed.client.post("/api/credentials/cred-missing/test").status_code == 401
