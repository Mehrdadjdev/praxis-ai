from alembic import context

from praxis_ai.db import DatabaseSettings, create_database_engine
from praxis_ai.models import Base

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        dialect_name="postgresql", literal_binds=True, target_metadata=target_metadata
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    # Tests pass the name of a throwaway database through config.attributes.
    engine = create_database_engine(
        DatabaseSettings(),
        role="owner",
        database=context.config.attributes.get("database"),
    )
    try:
        with engine.connect() as connection:
            context.configure(connection=connection, target_metadata=target_metadata)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
