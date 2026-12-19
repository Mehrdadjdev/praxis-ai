import os
from collections.abc import Iterator
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from pydantic import ValidationError
from sqlalchemy import Engine, text
from sqlalchemy.exc import OperationalError

from praxis_ai.db import DatabaseSettings, create_database_engine

# CI sets this so that a missing database fails the run instead of skipping tests.
POSTGRES_REQUIRED = os.environ.get("PRAXIS_TEST_POSTGRES") == "1"


def alembic_config(database: str) -> Config:
    config = Config(toml_file="pyproject.toml")
    config.attributes["database"] = database
    return config


@pytest.fixture(scope="session")
def settings() -> DatabaseSettings:
    """Settings for the Compose PostgreSQL, or a skip when it is not running."""
    try:
        settings = DatabaseSettings()
        engine = create_database_engine(settings, role="owner")
        try:
            with engine.connect():
                pass
        finally:
            engine.dispose()
    except (ValidationError, OperationalError) as error:
        if POSTGRES_REQUIRED:
            raise
        pytest.skip(f"PostgreSQL is not available: {type(error).__name__}")
    return settings


@pytest.fixture
def database(settings: DatabaseSettings) -> Iterator[str]:
    """A new, empty database with all migrations applied. Dropped after the test."""
    name = f"praxis_test_{uuid4().hex[:12]}"
    admin = create_database_engine(settings, role="owner", isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as connection:
            connection.execute(text(f'CREATE DATABASE "{name}"'))
        command.upgrade(alembic_config(name), "head")
        yield name
    finally:
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


@pytest.fixture
def engines(settings: DatabaseSettings, database: str) -> Iterator[dict[str, Engine]]:
    """One engine per database role, all pointing at the test database."""
    engines = {
        role: create_database_engine(settings, role=role, database=database)
        for role in ("owner", "app", "readonly")
    }
    yield engines
    for engine in engines.values():
        engine.dispose()
