"""Alembic environment: a sync engine; the URL comes from the caller or the app settings."""

from logging.config import fileConfig
from typing import Any

from sqlalchemy import create_engine, pool

from alembic import context
from app.core.config import DatabaseSettings
from app.models.base import Base

if context.config.config_file_name is not None:
    # Keep the application's loggers alive when migrations run inside the same process.
    fileConfig(context.config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def database_url() -> str:
    return context.config.get_main_option("sqlalchemy.url") or DatabaseSettings().migration_url


def include_object(
    _object: Any, _name: str | None, type_: str, reflected: bool, compare_to: Any
) -> bool:
    # SQL migrations create tables that have no model yet, and own every index (partial and
    # expression indexes do not round-trip). Autogenerate must not drop either.
    return not (type_ in {"table", "index"} and reflected and compare_to is None)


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
    engine = create_engine(
        database_url(), poolclass=pool.NullPool, connect_args={"connect_timeout": 10}
    )
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            include_object=include_object,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
