"""Alembic environment bound to Conductor's settings and metadata."""
from alembic import context
from sqlalchemy import engine_from_config, pool

import conductor.models  # noqa: F401  registers tables
from conductor.config import settings
from conductor.lib.db import Base

config = context.config
config.set_main_option("sqlalchemy.url", settings.database_url.replace("%", "%%"))
target_metadata = Base.metadata


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section) or {},
        prefix="sqlalchemy.", poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


run_migrations_online()
