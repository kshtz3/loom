"""Plugin registry: install signed bundles, then enable, disable and pin versions.
A bundle is accepted only when its manifest is well formed, its license is on the approved list and its
Ed25519 signature verifies against one of the configured trust keys. With no trust key configured nothing
installs, so an unsigned or unlicensed bundle can never reach the table.
"""
import hashlib
from typing import Any
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from sqlalchemy import select
from sqlalchemy.orm import Session
from config import settings
from lib.exceptions import ConflictError, NotFoundError, ValidationFailed
from lib.timeutil import iso, new_id
from models.plugin import Plugin
from services import audit
from skills.plugins import (PluginManifest, PluginValidationError, load_public_key, validate_plugin_manifest,
                            verify_plugin_signature)
def trusted_keys() -> list[Ed25519PublicKey]:
    """Public keys from LOOM_PLUGIN_TRUST_KEYS. Entries that do not parse are skipped."""
    keys = []
    for entry in settings.plugin_trust_keys.split(","):
        entry = entry.strip()
        key = load_public_key(entry) if entry else None
        if key is not None:
            keys.append(key)
    return keys
def fingerprint(key: Ed25519PublicKey) -> str:
    """SHA-256 of the raw public key bytes, hex encoded."""
    return hashlib.sha256(key.public_bytes(Encoding.Raw, PublicFormat.Raw)).hexdigest()
def _signer(manifest: PluginManifest, keys: list[Ed25519PublicKey]) -> str | None:
    """Fingerprint of the first trusted key that verifies the manifest, or None."""
    for key in keys:
        if verify_plugin_signature(manifest, public_key=key):
            return fingerprint(key)
    return None
def plugin_view(row: Plugin) -> dict:
    """API shape of a plugin. The signature is shown shortened; verification happened at install."""
    return {
        "id": row.id, "name": row.name, "version": row.version, "license": row.license,
        "checksum_sha256": row.checksum_sha256, "signer_fingerprint": row.signer_fingerprint,
        "signature_verified": True, "enabled": row.enabled, "pinned": row.pinned,
        "skills": list(row.manifest_json.get("skills", [])), "roles": list(row.manifest_json.get("roles", [])),
        "installed_at": iso(row.installed_at),
    }
def get_plugin(db: Session, plugin_id: str) -> Plugin:
    row = db.get(Plugin, plugin_id)
    if row is None:
        raise NotFoundError(f"plugin {plugin_id} not found")
    return row
def list_plugins(db: Session) -> list[dict]:
    rows = db.scalars(select(Plugin).order_by(Plugin.name, Plugin.installed_at.desc())).all()
    return [plugin_view(row) for row in rows]
def install(db: Session, manifest_dict: dict[str, Any], actor: str | None = None) -> dict:
    """Validate and store a plugin version. Rejects unsigned, badly signed and unlicensed bundles."""
    keys = trusted_keys()
    if not keys:
        _deny("plugin.install", str(manifest_dict.get("name", "")), actor)
        raise ValidationFailed("no plugin trust key is configured, so no plugin can be installed", "signature")
    try:
        manifest = validate_plugin_manifest(manifest_dict)
    except PluginValidationError as exc:
        _deny("plugin.install", str(manifest_dict.get("name", "")), actor)
        raise ValidationFailed(exc.message, exc.field) from exc
    signer = _signer(manifest, keys)
    if signer is None:
        _deny("plugin.install", manifest.name, actor)
        raise ValidationFailed("signature does not verify against any trusted key", "signature")
    duplicate = db.scalar(select(Plugin).where(Plugin.name == manifest.name, Plugin.version == manifest.version))
    if duplicate is not None:
        raise ConflictError(f"plugin {manifest.name} {manifest.version} is already installed", "version")
    row = Plugin(id=new_id("plg"), name=manifest.name, version=manifest.version, license=manifest.license,
                 checksum_sha256=manifest.checksum_sha256, signature=manifest.signature[:512],
                 signer_fingerprint=signer, manifest_json=manifest.model_dump(), enabled=False, pinned=False)
    db.add(row)
    db.commit()
    audit.record("plugin.install", actor_user_id=actor, target=f"plugin:{row.name}@{row.version}")
    return plugin_view(row)
def _deny(action: str, target: str, actor: str | None) -> None:
    audit.record(action, actor_user_id=actor, target=f"plugin:{target}"[:240], outcome="denied")
def set_enabled(db: Session, plugin_id: str, enabled: bool, actor: str | None = None) -> dict:
    """Enable a version (disabling the other versions of the same name) or disable it."""
    row = get_plugin(db, plugin_id)
    if enabled:
        for other in db.scalars(select(Plugin).where(Plugin.name == row.name, Plugin.id != row.id)):
            other.enabled = False
    row.enabled = enabled
    db.commit()
    audit.record("plugin.enable" if enabled else "plugin.disable", actor_user_id=actor,
                 target=f"plugin:{row.name}@{row.version}")
    return plugin_view(row)
def set_pinned(db: Session, plugin_id: str, pinned: bool, actor: str | None = None) -> dict:
    """Pin one version of a plugin name; pinning clears the pin on its other versions."""
    row = get_plugin(db, plugin_id)
    if pinned:
        for other in db.scalars(select(Plugin).where(Plugin.name == row.name, Plugin.id != row.id)):
            other.pinned = False
    row.pinned = pinned
    db.commit()
    audit.record("plugin.pin" if pinned else "plugin.unpin", actor_user_id=actor,
                 target=f"plugin:{row.name}@{row.version}")
    return plugin_view(row)
def remove(db: Session, plugin_id: str, actor: str | None = None) -> None:
    """Delete an installed version. An enabled version must be disabled first."""
    row = get_plugin(db, plugin_id)
    if row.enabled:
        raise ConflictError("disable the plugin before removing it", "enabled")
    target = f"plugin:{row.name}@{row.version}"
    db.delete(row)
    db.commit()
    audit.record("plugin.remove", actor_user_id=actor, target=target)


def active_capabilities(db: Session) -> dict[str, Any]:
    """Aggregate skills, roles, MCP definitions, and UI panels from all enabled plugins."""
    rows = db.scalars(select(Plugin).where(Plugin.enabled.is_(True)).order_by(Plugin.name)).all()
    skills: set[str] = set()
    roles: set[str] = set()
    mcp_servers: list[dict[str, Any]] = []
    ui_panels: list[dict[str, Any]] = []
    active_plugins: list[dict[str, str]] = []
    for row in rows:
        manifest = row.manifest_json or {}
        skills.update(str(s) for s in manifest.get("skills", []) if s)
        roles.update(str(r) for r in manifest.get("roles", []) if r)
        for item in manifest.get("mcp_servers", []) if isinstance(manifest.get("mcp_servers"), list) else []:
            if isinstance(item, dict):
                mcp_servers.append({"plugin": row.name, **item})
        for panel in manifest.get("ui_panels", []) if isinstance(manifest.get("ui_panels"), list) else []:
            if isinstance(panel, dict):
                ui_panels.append({"plugin": row.name, **panel})
        active_plugins.append({"id": row.id, "name": row.name, "version": row.version})
    return {
        "plugins": active_plugins,
        "skills": sorted(skills),
        "roles": sorted(roles),
        "mcp_servers": mcp_servers,
        "ui_panels": ui_panels,
    }


def sync_catalog(db: Session, manifests: list[dict[str, Any]], actor: str | None = None) -> dict[str, Any]:
    """Sync a batch of signed manifests fail-closed: install valid new ones, skip duplicates, reject invalid."""
    installed: list[dict[str, Any]] = []
    skipped: list[str] = []
    rejected: list[dict[str, str]] = []
    for item in manifests:
        ref = f"{item.get('name', '?')}@{item.get('version', '?')}"
        try:
            installed.append(install(db, item, actor=actor))
        except ConflictError:
            skipped.append(ref)
        except ValidationFailed as exc:
            rejected.append({"plugin": ref, "field": exc.field or "manifest", "reason": exc.message})
    audit.record(
        "plugin.catalog_sync",
        actor_user_id=actor,
        target=f"installed={len(installed)},skipped={len(skipped)},rejected={len(rejected)}",
    )
    return {"installed": installed, "skipped": skipped, "rejected": rejected}
