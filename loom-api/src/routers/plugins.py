"""Plugin marketplace routes: install a signed bundle, list, enable, disable, pin and remove."""
from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from lib.db import get_db
from plugins import hook_guard, registry
router = APIRouter(tags=["plugins"])
class PluginOut(BaseModel):
    id: str
    name: str
    version: str
    license: str
    checksum_sha256: str
    signer_fingerprint: str
    signature_verified: bool
    enabled: bool
    pinned: bool
    skills: list[str]
    roles: list[str]
    installed_at: str | None
class PluginInstallIn(BaseModel):
    name: str = Field(max_length=128)
    version: str = Field(max_length=64)
    license: str = Field(max_length=128)
    skills: list[str] = Field(default_factory=list, max_length=200)
    roles: list[str] = Field(default_factory=list, max_length=200)
    checksum_sha256: str = Field(max_length=64)
    signature: str = Field(max_length=512)
class FlagIn(BaseModel):
    value: bool
class PluginSyncIn(BaseModel):
    manifests: list[PluginInstallIn] = Field(default_factory=list, max_length=50)
class PluginSyncOut(BaseModel):
    installed: list[PluginOut]
    skipped: list[str]
    rejected: list[dict[str, str]]
class PluginCapabilitiesOut(BaseModel):
    plugins: list[dict[str, str]]
    skills: list[str]
    roles: list[str]
    mcp_servers: list[dict]
    ui_panels: list[dict]
class HookAuditItemIn(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    event: str = Field(min_length=1, max_length=64)
    entrypoint: str = Field(min_length=1, max_length=256)
    content: str = Field(default="", max_length=100_000)
    timeout_seconds: int = Field(default=30, ge=1, le=300)
    network_allowed: bool = False
class HookVerdictOut(BaseModel):
    name: str
    allowed: bool
    reasons: list[str]
class HookAuditOut(BaseModel):
    all_allowed: bool
    verdicts: list[HookVerdictOut]
def _actor(request: Request) -> str | None:
    return getattr(request.state, "user_id", None)
@router.post("/api/plugins/validate-hooks", response_model=HookAuditOut,
             summary="Validate plugin hooks against AST05/AST10 static safety rules")
def validate_plugin_hooks(body: list[HookAuditItemIn]) -> dict:
    specs = [hook_guard.HookSpec(**item.model_dump()) for item in body]
    verdicts, all_allowed = hook_guard.validate_hooks(specs)
    return {
        "all_allowed": all_allowed,
        "verdicts": [{"name": v.name, "allowed": v.allowed, "reasons": list(v.reasons)} for v in verdicts],
    }
@router.get("/api/plugins", response_model=list[PluginOut], summary="List installed plugin versions")
def list_plugins(db: Session = Depends(get_db)) -> list[dict]:
    return registry.list_plugins(db)
@router.get("/api/plugins/capabilities", response_model=PluginCapabilitiesOut,
            summary="List skills, roles, MCP definitions and UI panels from enabled plugins")
def plugin_capabilities(db: Session = Depends(get_db)) -> dict:
    return registry.active_capabilities(db)
@router.post("/api/plugins/sync", response_model=PluginSyncOut,
             summary="Sync a batch of signed plugin manifests fail-closed")
def sync_plugin_catalog(body: PluginSyncIn, request: Request, db: Session = Depends(get_db)) -> dict:
    return registry.sync_catalog(db, [m.model_dump() for m in body.manifests], _actor(request))
@router.post("/api/plugins", response_model=PluginOut, status_code=201,
             summary="Install a signed plugin bundle")
def install_plugin(body: PluginInstallIn, request: Request, db: Session = Depends(get_db)) -> dict:
    return registry.install(db, body.model_dump(), _actor(request))
@router.put("/api/plugins/{plugin_id}/enabled", response_model=PluginOut,
            summary="Enable or disable a plugin version")
def enable_plugin(plugin_id: str, body: FlagIn, request: Request, db: Session = Depends(get_db)) -> dict:
    return registry.set_enabled(db, plugin_id, body.value, _actor(request))
@router.put("/api/plugins/{plugin_id}/pinned", response_model=PluginOut,
            summary="Pin or unpin a plugin version")
def pin_plugin(plugin_id: str, body: FlagIn, request: Request, db: Session = Depends(get_db)) -> dict:
    return registry.set_pinned(db, plugin_id, body.value, _actor(request))
@router.delete("/api/plugins/{plugin_id}", status_code=204, summary="Remove a disabled plugin version")
def remove_plugin(plugin_id: str, request: Request, db: Session = Depends(get_db)) -> Response:
    registry.remove(db, plugin_id, _actor(request))
    return Response(status_code=204)
