from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL, Engine, create_engine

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


def create_database_engine(
    settings: DatabaseSettings,
    role: Role = "app",
    database: str | None = None,
    **engine_options,
) -> Engine:
    """Connect as one of three roles.

    owner runs migrations and seeds data, app is what the API uses, and readonly
    is the only role the model's SQL tool ever gets.
    """
    username, password = {
        "owner": (settings.user, settings.password),
        "app": (APP_ROLE, settings.app_password),
        "readonly": (READONLY_ROLE, settings.readonly_password),
    }[role]
    url = URL.create(
        "postgresql+psycopg",
        username=username,
        password=password.get_secret_value(),
        host=settings.host,
        port=settings.port,
        database=database or settings.db,
    )
    return create_engine(url, **engine_options)
