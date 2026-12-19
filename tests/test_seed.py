from alembic import command
from sqlalchemy import Connection, text

from praxis_ai.seed import AS_OF, DEFAULT_SEED, PLANTED, TABLES, generate, load
from tests.conftest import alembic_config

EXPECTED_ROW_COUNTS = {
    "vendors": 12,
    "purchase_orders": 40,
    "purchase_order_lines": 102,
    "invoices": 39,
    "invoice_lines": 100,
    "payments": 20,
}

# Each query finds one kind of planted exception from the data alone.
DETECTION_QUERIES = {
    "overdue": """
        SELECT i.id FROM invoices i
        WHERE i.due_date < :as_of
          AND NOT EXISTS (SELECT 1 FROM payments p WHERE p.invoice_id = i.id)
    """,
    "price_mismatch": """
        SELECT DISTINCT il.invoice_id FROM invoice_lines il
        JOIN purchase_order_lines pol ON pol.id = il.purchase_order_line_id
        WHERE il.unit_price <> pol.unit_price
    """,
    "quantity_mismatch": """
        SELECT DISTINCT il.invoice_id FROM invoice_lines il
        JOIN purchase_order_lines pol ON pol.id = il.purchase_order_line_id
        WHERE il.quantity > pol.quantity_received
    """,
    "duplicate_invoice": """
        SELECT max(id) FROM invoices
        GROUP BY vendor_id, invoice_number HAVING count(*) > 1
    """,
}


def snapshot(connection: Connection) -> dict[str, list[tuple]]:
    return {
        model.__tablename__: [
            tuple(row)
            for row in connection.execute(
                text(f"SELECT * FROM {model.__tablename__} ORDER BY id")
            )
        ]
        for model in TABLES
    }


def test_same_seed_generates_the_same_dataset():
    assert generate(DEFAULT_SEED) == generate(DEFAULT_SEED)
    assert generate(DEFAULT_SEED) != generate(DEFAULT_SEED + 1)


def test_each_seed_plants_every_exception_on_its_own_invoice():
    for seed in range(20):
        exceptions = generate(seed).exceptions
        counts = {kind: 0 for kind in PLANTED}
        for item in exceptions:
            counts[item.kind] += 1

        assert counts == PLANTED
        assert len({item.invoice_id for item in exceptions}) == len(exceptions)


def test_rebuild_on_an_empty_database_gives_the_same_rows(engines, database):
    dataset = generate(DEFAULT_SEED)

    with engines["owner"].begin() as connection:
        load(connection, dataset)
        first = snapshot(connection)

    command.downgrade(alembic_config(database), "base")
    command.upgrade(alembic_config(database), "head")

    with engines["owner"].begin() as connection:
        load(connection, generate(DEFAULT_SEED))
        second = snapshot(connection)

    assert first == second
    counts = {table: len(rows) for table, rows in first.items()}
    assert counts == dataset.row_counts() == EXPECTED_ROW_COUNTS


def test_planted_exceptions_are_exactly_what_the_data_shows(engines):
    dataset = generate(DEFAULT_SEED)

    with engines["owner"].begin() as connection:
        load(connection, dataset)

    with engines["readonly"].connect() as connection:
        for kind, query in DETECTION_QUERIES.items():
            params = {"as_of": AS_OF} if ":as_of" in query else {}
            found = set(connection.scalars(text(query), params))
            planted = {
                item.invoice_id for item in dataset.exceptions if item.kind == kind
            }
            assert found == planted, kind


def test_new_rows_get_ids_after_the_seeded_ones(engines):
    with engines["owner"].begin() as connection:
        load(connection, generate(DEFAULT_SEED))

    with engines["app"].begin() as connection:
        new_id = connection.scalar(
            text(
                "INSERT INTO vendors (name, payment_terms_days, status) "
                "VALUES ('Marlow Stationery', 30, 'active') RETURNING id"
            )
        )

    assert new_id == 13
