"""Zero-downtime secret rotation for one credential.
The credential id, pool bindings and usage window stay the same and the gateway resolves the secret on
every call, so running agents pick up the new value on their next model call and none is stopped.
"""
from sqlalchemy.orm import Session
from credentials import crypto, service
from lib.exceptions import ConflictError, ValidationFailed
from lib.timeutil import iso, utcnow
def rotate(db: Session, credential_id: str, new_secret: str, actor: str | None = None) -> dict:
    """Replace the secret and return the credential view plus the rotation time."""
    row = service.get_credential(db, credential_id)
    if len(new_secret) < crypto.MIN_SECRET_LENGTH:
        raise ValidationFailed("secret is too short", "secret")
    if crypto.decrypt(row.encrypted_secret) == new_secret:
        raise ConflictError("the new secret equals the current secret", "secret")
    view = service.replace_secret(db, credential_id, new_secret, actor)
    return {"credential": view, "rotated_at": iso(utcnow())}
