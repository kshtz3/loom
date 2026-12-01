"""Connection probe for a stored credential.

The probe never sends the secret anywhere. It checks that the stored ciphertext opens with the configured
key, that the gateway answers, that the gateway lists a model of the credential's provider and that the
credential still has headroom. A live call to the provider stays with loom-gateway.
"""
from typing import Any

from sqlalchemy.orm import Session

from credentials import crypto, service
from loom_common.errors import LoomError
from services import audit, gateway_client

PROBE_ACTION = "credential.probe"


def _decrypts(ciphertext: str) -> tuple[bool, str]:
    try:
        crypto.decrypt(ciphertext)
    except LoomError as exc:
        return False, exc.code
    return True, ""


def _provider_models(provider: str) -> list[str]:
    models = gateway_client.list_models()
    return sorted({str(m["model"]) for m in models if m.get("provider") == provider and m.get("model")})


def _exhausted(usage: dict[str, Any]) -> bool:
    return any(value is not None and value <= 0 for value in usage["headroom"].values())


def probe(db: Session, credential_id: str, actor: str | None = None) -> dict[str, Any]:
    """Run the checks and report each one. `ok` is true only when every check passes."""
    row = service.get_credential(db, credential_id)
    opens, reason = _decrypts(row.encrypted_secret)
    gateway = gateway_client.health()
    models = _provider_models(row.provider) if gateway["reachable"] else []
    usage = service.usage_view(db, credential_id)
    checks = {
        "secret_decrypts": {"ok": opens, "detail": reason},
        "gateway_reachable": {"ok": bool(gateway["reachable"]), "detail": str(gateway.get("status", ""))},
        "provider_listed": {"ok": bool(models), "detail": f"{len(models)} model(s) for {row.provider}"},
        "headroom": {"ok": not _exhausted(usage), "detail": ""},
    }
    ok = all(item["ok"] for item in checks.values())
    audit.record(PROBE_ACTION, actor_user_id=actor, target=f"credential:{row.id} {row.masked_display}",
                 outcome="success" if ok else "failure")
    return {"credential_id": row.id, "provider": row.provider, "masked": row.masked_display, "ok": ok,
            "checks": checks, "models": models, "headroom": dict(usage["headroom"])}
