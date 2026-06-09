from __future__ import annotations

import os
from logging.config import fileConfig
from urllib.parse import quote_plus

from alembic import context
from sqlalchemy import engine_from_config, pool


config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = None


def database_url() -> str:
    explicit = os.environ.get("RETAILMIND_DATABASE_URL", "").strip()
    if explicit:
        return explicit
    user = quote_plus(os.environ.get("RETAILMIND_MYSQL_USER", "retailmind"))
    password = quote_plus(os.environ.get("RETAILMIND_MYSQL_PASSWORD", "retailmind123"))
    host = os.environ.get("RETAILMIND_MYSQL_HOST", "127.0.0.1")
    port = os.environ.get("RETAILMIND_MYSQL_PORT", "3306")
    database = os.environ.get("RETAILMIND_MYSQL_DATABASE", "retailmind")
    return f"mysql+pymysql://{user}:{password}@{host}:{port}/{database}?charset=utf8mb4"


def run_migrations_offline() -> None:
    context.configure(
        url=database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    configuration = config.get_section(config.config_ini_section, {})
    configuration["sqlalchemy.url"] = database_url()
    connectable = engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
