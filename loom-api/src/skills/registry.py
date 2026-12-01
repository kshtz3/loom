"""Skill_Registry: import Skill directories as immutable versions and gate enablement by license.

A Skill_Version is never updated or deleted here. Re-importing changed content appends the next
version (BR-SKILL-001.6); re-importing identical content returns the latest version unchanged.
"""
import hmac
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from lib.exceptions import ConflictError, NotFoundError, ValidationFailed
from lib.timeutil import iso, new_id
from models.skill import Skill, SkillResource, SkillVersion
from services import audit
from skills import licenses
from skills.embedding import EMBEDDING_MODEL, embed_metadata
from skills.loader import LoadedSkill, load_skill_directory, normalize_sha256
from skills.validator import SkillValidationError

Embedder = Callable[[str, str], list[float]]


@dataclass(frozen=True)
class ImportResult:
    skill: Skill
    version: SkillVersion
    created: bool


def skill_view(row: Skill, latest: SkillVersion | None) -> dict:
    return {
        "id": row.id, "name": row.name, "description": (latest.frontmatter_json.get("description", "")
                                                       if latest else ""),
        "license": row.license, "in_house": row.in_house, "source_url": row.source_url,
        "enabled": row.enabled, "latest_version": latest.version if latest else None,
        "created_at": iso(row.created_at),
    }


def version_view(row: SkillVersion) -> dict:
    return {
        "id": row.id, "skill_id": row.skill_id, "version": row.version, "checksum": row.checksum,
        "body_tokens_estimate": row.body_tokens_estimate, "frontmatter": row.frontmatter_json,
        "imported_at": iso(row.imported_at),
    }


def get_skill(db: Session, skill_id: str) -> Skill:
    row = db.get(Skill, skill_id)
    if row is None:
        raise NotFoundError(f"skill {skill_id} not found")
    return row


def latest_version(db: Session, skill_id: str) -> SkillVersion | None:
    return db.scalars(select(SkillVersion).where(SkillVersion.skill_id == skill_id)
                      .order_by(SkillVersion.version.desc()).limit(1)).first()


def _check_same_origin(row: Skill, source_url: str | None, in_house: bool) -> None:
    if row.in_house != in_house or (row.source_url or None) != (source_url or None):
        raise ConflictError(f"skill {row.name} was imported from a different source or trust level",
                            field="source_url")


def _store_version(db: Session, row: Skill, loaded: LoadedSkill, number: int, embedder: Embedder,
                   status: str = "active") -> SkillVersion:
    skill = loaded.skill
    version = SkillVersion(
        id=new_id("skv"), skill_id=row.id, version=number, frontmatter_json=skill.frontmatter(),
        body_text=loaded.body, body_tokens_estimate=loaded.body_tokens_estimate,
        checksum=loaded.checksum, embedding=embedder(skill.name, skill.description),
        embedding_model=EMBEDDING_MODEL, status=status)
    db.add(version)
    db.flush()
    for item in loaded.resources:
        db.add(SkillResource(id=new_id("skr"), skill_version_id=version.id, relative_path=item.relative_path,
                             kind=item.kind, size_bytes=len(item.content),
                             storage_ref=f"sha256:{item.sha256}", content=item.content))
    return version


def _apply_license_gate(row: Skill, approved: frozenset[str]) -> None:
    """Disable a Skill whose declared license no longer passes the gate."""
    if row.enabled and not licenses.is_enableable(row.in_house, row.license, approved):
        row.enabled = False


def import_skill(db: Session, directory: Path, *, source_url: str | None = None, in_house: bool = False,
                 actor: str | None = None, embedder: Embedder = embed_metadata,
                 approved: frozenset[str] | None = None, status: str = "active",
                 expected_checksum: str | None = None) -> ImportResult:
    """Import one Skill directory. Raises SkillValidationError (a ValueError) on invalid frontmatter or pin."""
    loaded = load_skill_directory(directory, expected_checksum=expected_checksum)
    name = loaded.skill.name
    row = db.scalar(select(Skill).where(Skill.name == name))
    latest = None
    if row is not None:
        _check_same_origin(row, source_url, in_house)
        latest = latest_version(db, row.id)
        if latest is not None and latest.checksum == loaded.checksum:
            return ImportResult(row, latest, False)
    try:
        if row is None:
            row = Skill(id=new_id("skl"), name=name, in_house=in_house, source_url=source_url,
                        license=loaded.skill.license, enabled=False)
            db.add(row)
            db.flush()
        version = _store_version(db, row, loaded, (latest.version if latest else 0) + 1, embedder,
                                 status=status)
        row.license = loaded.skill.license
        _apply_license_gate(row, approved if approved is not None else licenses.load_approved())
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError(f"skill {name} was imported concurrently; retry", retryable=True) from exc
    audit.record("skill.import", actor_user_id=actor, target=f"skill:{row.id} {name} v{version.version}")
    return ImportResult(row, version, True)


def propose_skill_edit(db: Session, skill_id: str, frontmatter: dict, body: str,
                       actor: str | None = None,
                       embedder: Embedder = embed_metadata) -> SkillVersion:
    """Propose a Skill edit as a new pending Skill_Version.

    The new version is created with status="pending" and is invisible to
    `route_skills` until an operator Approval promotes it to "active".
    """
    row = get_skill(db, skill_id)
    latest = latest_version(db, row.id)
    next_version = (latest.version if latest else 0) + 1

    skill = row
    embedding = embedder(skill.name, frontmatter.get("description", ""))
    content = f"{frontmatter}\n---\n{body}"
    import hashlib
    checksum = hashlib.sha256(content.encode("utf-8")).hexdigest()

    version = SkillVersion(
        id=new_id("skv"),
        skill_id=row.id,
        version=next_version,
        frontmatter_json=frontmatter,
        body_text=body,
        body_tokens_estimate=len(body.split()),
        checksum=checksum,
        embedding=embedding,
        embedding_model=EMBEDDING_MODEL,
        status="pending",
    )
    db.add(version)
    db.commit()
    audit.record("skill.propose", actor_user_id=actor,
                 target=f"skill:{row.id} v{next_version}")
    return version


def list_skills(db: Session) -> list[dict]:
    out = []
    for row in db.scalars(select(Skill).order_by(Skill.name)):
        out.append(skill_view(row, latest_version(db, row.id)))
    return out


def skill_detail(db: Session, skill_id: str) -> dict:
    row = get_skill(db, skill_id)
    return skill_view(row, latest_version(db, row.id))


def version_history(db: Session, skill_id: str) -> list[dict]:
    get_skill(db, skill_id)
    rows = db.scalars(select(SkillVersion).where(SkillVersion.skill_id == skill_id)
                      .order_by(SkillVersion.version.desc()))
    return [version_view(r) for r in rows]


def set_enabled(db: Session, skill_id: str, enabled: bool, actor: str | None = None,
                approved: frozenset[str] | None = None) -> dict:
    """Enable or disable a Skill. Enabling needs a version and an in-house or approved-license Skill."""
    row = get_skill(db, skill_id)
    latest = latest_version(db, row.id)
    if enabled:
        if latest is None:
            raise ValidationFailed(f"skill {row.name} has no imported version", field="enabled")
        allowed = approved if approved is not None else licenses.load_approved()
        if not licenses.is_enableable(row.in_house, row.license, allowed):
            raise ConflictError(
                f"skill {row.name} is not in-house and its license {row.license or '(none declared)'} "
                "is not in the approved list", field="license")
    row.enabled = enabled
    db.commit()
    audit.record("skill.enable" if enabled else "skill.disable", actor_user_id=actor,
                 target=f"skill:{row.id} {row.name}")
    return skill_view(row, latest)


def verify_version_pin(db: Session, version_id: str, expected_checksum: str) -> dict:
    """Verify a stored Skill_Version's checksum against an expected SHA-256 pin."""
    version = db.get(SkillVersion, version_id)
    if version is None:
        raise NotFoundError(f"skill version {version_id} not found")
    expected = normalize_sha256(expected_checksum)
    actual = normalize_sha256(version.checksum)
    if not hmac.compare_digest(actual, expected):
        raise ConflictError(
            f"SHA-256 pin mismatch for skill version {version_id}",
            field="checksum",
        )
    return {"version_id": version.id, "skill_id": version.skill_id, "checksum": actual, "verified": True}


def raise_for_invalid(exc: SkillValidationError) -> None:
    """Translate a validation failure into the API error carrying the failing field."""
    raise ValidationFailed(exc.message, field=exc.field) from exc
