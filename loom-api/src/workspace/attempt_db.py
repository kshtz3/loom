"""Ephemeral per-attempt databases (task 8.34).

Each Attempt that needs a database for its tests gets `app_attempt_<short_id>`, created before the
Attempt runs and dropped when it ends, so parallel Attempts never share rows or schema changes. The
connection comes from `settings.database_url` only. Names are derived from a hash of the attempt id,
validated against a fixed pattern and quoted, so no caller text reaches the DDL, and nothing outside
the `app_attempt_` prefix is ever dropped.
"""
import hashlib
import logging
import re
from collections.abc import Iterable

from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, Engine, make_url

from config import settings
from lib.exceptions import ConflictError, ValidationFailed

logger = logging.getLogger(__name__)

PREFIX = "app_attempt_"
SHORT_ID_LENGTH = 12
NAME_PATTERN = re.compile(rf"^{PREFIX}[0-9a-f]{{{SHORT_ID_LENGTH}}}$")
MAINTENANCE_DATABASE = "postgres"


def short_id(attempt_id: str) -> str:
    """A stable 12 character hex id for the attempt. Raises ValidationFailed for an empty id."""
    if not isinstance(attempt_id, str) or not attempt_id.strip():
        raise ValidationFailed("attempt id is required", field="attempt_id")
    return hashlib.sha256(attempt_id.encode("utf-8")).hexdigest()[:SHORT_ID_LENGTH]


def database_name(attempt_id: str) -> str:
    """`app_attempt_<short_id>` for the attempt."""
    return f"{PREFIX}{short_id(attempt_id)}"


def is_postgresql_session(db: object) -> bool:
    """True when both configured database_url and active Session bind target PostgreSQL."""
    if not settings.database_url.startswith("postgresql") or db is None:
        return False
    get_bind = getattr(db, "get_bind", None)
    try:
        bind = get_bind() if callable(get_bind) else getattr(db, "bind", None)
    except Exception:  # noqa: BLE001
        return False
    dialect = getattr(bind, "dialect", None)
    return getattr(dialect, "name", "") == "postgresql"


def provision_for_session(db: object, attempt_id: str) -> str:
    """Create the attempt DB when db targets PostgreSQL; returns its DB name or ''."""
    if not is_postgresql_session(db):
        return ""
    try:
        return create_attempt_database(attempt_id)
    except ConflictError:
        return database_name(attempt_id)
    except Exception:  # noqa: BLE001
        logger.warning("ephemeral attempt db provisioning skipped for %s", attempt_id, exc_info=True)
        return ""


def _base_url() -> URL:
    url = make_url(settings.database_url)
    if not url.get_backend_name().startswith("postgresql"):
        raise ConflictError("ephemeral attempt databases need PostgreSQL", field="database_url")
    return url


def attempt_database_url(attempt_id: str) -> str:
    """The connection URL of the attempt's database, with the password kept."""
    return _base_url().set(database=database_name(attempt_id)).render_as_string(hide_password=False)


def _admin_engine() -> Engine:
    return create_engine(_base_url().set(database=MAINTENANCE_DATABASE), isolation_level="AUTOCOMMIT",
                         pool_pre_ping=True)


def _checked(name: str) -> str:
    if not NAME_PATTERN.match(name):
        raise ValidationFailed("not an attempt database name", field="name")
    return name


def create_attempt_database(attempt_id: str, *, engine: Engine | None = None) -> str:
    """Create the attempt's database. Returns its name. An existing one is a conflict."""
    name = _checked(database_name(attempt_id))
    admin = engine or _admin_engine()
    try:
        with admin.connect() as conn:
            exists = conn.execute(text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": name}).first()
            if exists:
                raise ConflictError(f"database {name} already exists", field="attempt_id")
            conn.execute(text(f'CREATE DATABASE "{name}"'))
    finally:
        if engine is None:
            admin.dispose()
    logger.info("created attempt database %s", name)
    return name


def drop_attempt_database(attempt_id: str, *, engine: Engine | None = None) -> bool:
    """Drop the attempt's database, ending its sessions. True when it existed."""
    name = _checked(database_name(attempt_id))
    return _drop(name, engine)


def _drop(name: str, engine: Engine | None) -> bool:
    admin = engine or _admin_engine()
    try:
        with admin.connect() as conn:
            exists = conn.execute(text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": name}).first()
            if not exists:
                return False
            conn.execute(text(f'DROP DATABASE "{_checked(name)}" WITH (FORCE)'))
    finally:
        if engine is None:
            admin.dispose()
    logger.info("dropped attempt database %s", name)
    return True


def list_attempt_databases(*, engine: Engine | None = None) -> list[str]:
    """Names of every database under the attempt prefix."""
    admin = engine or _admin_engine()
    try:
        with admin.connect() as conn:
            rows = conn.execute(text("SELECT datname FROM pg_database WHERE datname LIKE :p ORDER BY datname"),
                                {"p": PREFIX.replace("_", r"\_") + "%"}).scalars().all()
    finally:
        if engine is None:
            admin.dispose()
    return [name for name in rows if NAME_PATTERN.match(name)]


def reap_orphans(active_attempt_ids: Iterable[str], *, engine: Engine | None = None) -> list[str]:
    """Drop attempt databases whose attempt is not in `active_attempt_ids`. Returns the dropped names."""
    keep = {database_name(a) for a in active_attempt_ids}
    dropped = []
    for name in list_attempt_databases(engine=engine):
        if name not in keep and _drop(name, engine):
            dropped.append(name)
    return dropped
