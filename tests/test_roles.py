import pytest
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError

from praxis_ai.seed import generate, load

INSERT_VENDOR = text(
    "INSERT INTO vendors (name, payment_terms_days, status) "
    "VALUES ('Marlow Stationery', 30, 'active')"
)
DENIED = "permission denied|must be owner"
WRITES = [
    INSERT_VENDOR,
    text("UPDATE invoices SET status = 'paid'"),
    text("DELETE FROM payments"),
    text("TRUNCATE vendors CASCADE"),
    text("DROP TABLE payments"),
    text("CREATE TABLE notes (id integer)"),
]


@pytest.mark.parametrize("statement", WRITES, ids=lambda s: str(s).split()[0])
def test_readonly_role_cannot_change_anything(engines, statement):
    with engines["owner"].begin() as connection:
        load(connection, generate())

    with (
        engines["readonly"].connect() as connection,
        pytest.raises(ProgrammingError, match=DENIED),
    ):
        connection.execute(statement)


def test_readonly_role_can_read(engines):
    with engines["owner"].begin() as connection:
        load(connection, generate())

    with engines["readonly"].connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM vendors")) == 12


def test_app_role_can_write_rows_but_not_change_the_schema(engines):
    with engines["app"].begin() as connection:
        connection.execute(INSERT_VENDOR)
        assert connection.scalar(text("SELECT count(*) FROM vendors")) == 1

    with (
        engines["app"].connect() as connection,
        pytest.raises(ProgrammingError, match=DENIED),
    ):
        connection.execute(text("DROP TABLE payments"))
