from collections.abc import Iterator
from contextlib import contextmanager
from typing import Literal
from uuid import uuid4

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL, Engine, create_engine, text

Role = Literal["owner", "app", "readonly"]

APP_ROLE = "praxis_app"
READONLY_ROLE = "praxis_readonly"


class DatabaseSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="POSTGRES_", env_file=".env", extra="ignore"
    )

    host: str = "127.0.0.1"
    port: int = 5433
    db: str = "praxis"
    user: str = "praxis"
    password: SecretStr = Field(min_length=1)
    app_password: SecretStr = Field(min_length=1)
    readonly_password: SecretStr = Field(min_length=1)


def database_url(
    settings: DatabaseSettings, role: Role = "app", database: str | None = None
) -> URL:
    """The address of the database for one of three roles.

    owner runs migrations and seeds data, app is what the API uses, and readonly
    is the only role the model's SQL tool ever gets.
    """
    username, password = {
        "owner": (settings.user, settings.password),
        "app": (APP_ROLE, settings.app_password),
        "readonly": (READONLY_ROLE, settings.readonly_password),
    }[role]
    return URL.create(
        "postgresql+psycopg",
        username=username,
        password=password.get_secret_value(),
        host=settings.host,
        port=settings.port,
        database=database or settings.db,
    )


def create_database_engine(
    settings: DatabaseSettings,
    role: Role = "app",
    database: str | None = None,
    **engine_options,
) -> Engine:
    return create_engine(database_url(settings, role, database), **engine_options)


def connection_string(
    settings: DatabaseSettings, role: Role = "app", database: str | None = None
) -> str:
    """The same address in the form psycopg and LangGraph take."""
    url = database_url(settings, role, database).set(drivername="postgresql")
    return url.render_as_string(hide_password=False)


def create_checkpoint_tables(
    settings: DatabaseSettings, database: str | None = None
) -> None:
    """Create the tables LangGraph keeps workflow state in. Safe to run again.

    Runs as the owner, because the application role cannot create tables.
    """
    from langgraph.checkpoint.postgres import PostgresSaver

    with PostgresSaver.from_conn_string(
        connection_string(settings, "owner", database)
    ) as saver:
        saver.setup()


@contextmanager
def temporary_database(settings: DatabaseSettings, prefix: str) -> Iterator[str]:
    """A new database with all migrations and the checkpoint tables, dropped on
    exit. The benchmark gives each task its own, so tasks cannot affect each other."""
    from alembic import command
    from alembic.config import Config

    name = f"{prefix}_{uuid4().hex[:12]}"
    admin = create_database_engine(settings, "owner", isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as connection:
            connection.execute(text(f'CREATE DATABASE "{name}"'))
        config = Config(toml_file="pyproject.toml")
        config.attributes["database"] = name
        command.upgrade(config, "head")
        create_checkpoint_tables(settings, name)
        yield name
    finally:
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


if __name__ == "__main__":
    create_checkpoint_tables(DatabaseSettings())
    print("Checkpoint tables are ready.")
