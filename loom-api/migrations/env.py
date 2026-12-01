"""Alembic environment bound to Loom's settings and metadata.

A caller may pass an open connection through `config.attributes["connection"]` (the Hygiene_CI
model/migration diff check does this with a throwaway SQLite database); otherwise the engine is
built from `LOOM_DATABASE_URL`.
"""
from alembic import context
from sqlalchemy import engine_from_config, pool

import models
from config import settings
from lib.db import Base, _normalize_url

models.register_all_tables()
config = context.config
target_metadata = Base.metadata


def _migrate(connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    supplied = config.attributes.get("connection")
    if supplied is not None:
        _migrate(supplied)
        return
    config.set_main_option("sqlalchemy.url", _normalize_url(settings.database_url).replace("%", "%%"))
    connectable = engine_from_config(
        config.get_section(config.config_ini_section) or {},
        prefix="sqlalchemy.", poolclass=pool.NullPool)
    with connectable.connect() as connection:
        _migrate(connection)


run_migrations_online()
