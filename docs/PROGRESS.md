# Praxis AI progress

## 2026-12-19 · Phase 2 complete

### Completed and verified

- `src/praxis_ai/documents.py` renders seeded invoices as text and PDF in two layouts with different labels and column order. `uv run python -m praxis_ai.documents` writes the versioned set `evaluation/invoices/v1`: 12 invoices, each as `.txt` and `.pdf`, and `expected.json` with the correct value of every field.
- `src/praxis_ai/llm.py` defines one `Model` interface with two implementations. `OllamaModel` calls a local Ollama server with a JSON Schema for the reply. `ScriptedModel` replays fixed replies for tests.
- `src/praxis_ai/extraction.py` extracts an invoice in three checks. The Pydantic schema checks shape and arithmetic. Grounding checks that every value appears in the document and records the line it was found on. The reference check confirms the vendor and purchase order in the database through the read-only role.
- Output that fails the schema or grounding goes back to the model with the reason, three attempts at most. Only an extraction that passes every check is stored, in `invoice_extractions`.
- `src/praxis_ai/extraction_eval.py` reports field accuracy on the versioned set.

### Extraction benchmark

Dataset `evaluation/invoices/v1`, 24 documents, 456 fields. Ollama 0.40.19 on the development Mac, temperature 0, seed 42, thinking off. Results are in `evaluation/results/`.

| Model | Field accuracy | Valid output | Valid on first attempt | Seconds per document |
| --- | --- | --- | --- | --- |
| `qwen3:4b` | 100% | 100% | 95.8% | 9.6 |
| `llama3.2:3b` | 100% | 100% | 100% | 6.0 |

Limits: the documents are clean, machine-written text in two layouts with ISO dates. The set shows that the pipeline works and that both models read such invoices. It does not separate the two models, and it says nothing about scanned or irregular invoices.

### Decisions

- **Grounding is done by code.** The model returns values only. Code finds each value in the document and records its line. A value that is not in the document is treated as invented and rejected. This asks less of a small model than returning positions, and it cannot be faked.
- **An extraction is a staging record.** `invoice_extractions` holds what a document says. It becomes a row in `invoices` only through an approved action, which Phase 5 adds.
- **Amounts are stored with two decimal places.** A model reply of `1439.1` is accepted and stored as `1439.10`.
- **The model choice stays open.** Both candidates extract perfectly, so extraction does not decide it. Tool calling on the real tools decides it in Phases 3 and 4. `qwen3:4b` stays the default until then.

### Verification results

| Command | Result |
| --- | --- |
| `uv run pytest -q -W error` | 29 passed with warnings treated as errors. |
| `uv run ruff check .` and `uv run ruff format --check .` | Passed. |
| `uv run python -m praxis_ai.extraction_eval --model qwen3:4b` | Field accuracy 1.0 on 456 fields. |
| `uv run python -m praxis_ai.extraction_eval --model llama3.2:3b` | Field accuracy 1.0 on 456 fields. |

Phase 2 acceptance check:

- **Field accuracy on a versioned set.** The table above, reproducible with the two commands.
- **Invalid output does not reach the database.** `test_output_failing_validation_never_reaches_the_database` and `test_unknown_purchase_order_never_reaches_the_database` end with zero rows in `invoice_extractions`.

### Next step

Start Phase 3: the guarded SQL tool, the lookup and three-way match tools, and an MCP server that serves them.

## 2026-12-19 · Phase 1 complete

### Completed and verified

- The name Praxis AI, the accounts-payable domain and the roadmap are approved.
- `src/praxis_ai/main.py` defines the FastAPI application and `GET /health`, which returns HTTP 200 with `{"status":"ok","service":"praxis-ai"}`.
- `compose.yaml` runs PostgreSQL 18.7 on `127.0.0.1:5433` under the Compose project `praxis-ai` with its own volume, so it runs beside other local databases on 5432.
- `src/praxis_ai/models.py` defines vendors, purchase orders, order lines, invoices, invoice lines and payments. One Alembic migration creates them.
- Three database roles exist. `praxis` owns the schema and runs migrations and the seed. `praxis_app` can read and write rows and cannot change the schema. `praxis_readonly` can only SELECT.
- `src/praxis_ai/seed.py` generates the dataset from a seed and loads it into empty tables. `uv run python -m praxis_ai.seed` loads seed 7.

### Dataset, seed 7, as of 2026-12-01

| Table | Rows | Planted exception | Invoices |
| --- | --- | --- | --- |
| vendors | 12 | overdue and unpaid | 4 |
| purchase_orders | 40 | price differs from the order | 3 |
| purchase_order_lines | 102 | billed more than received | 2 |
| invoices | 39 | duplicate invoice | 3 |
| invoice_lines | 100 | | |
| payments | 20 | | |

### Decisions

- **One installed package under `src/praxis_ai/`.** Tests, Alembic and later the MCP server import `praxis_ai` by name. The ASGI entry point is `praxis_ai.main:app`.
- **Roles are created by the container, privileges by the migration.** Roles belong to the whole PostgreSQL server, so `deploy/postgres/roles.sh` creates them once with passwords from the environment. The migration sets default privileges, so every table created by this or a later migration is readable by `praxis_readonly` and writable by `praxis_app` without a grant per table.
- **The list of planted exceptions is returned by the generator and never stored.** Tests and later benchmarks get the expected answers from `generate(seed)`. The agent can only find them by querying the data.
- **The generator has a fixed date, 2026-12-01.** Overdue then means the same thing on every run. An invoice is overdue only when it was planted as overdue.
- **`invoices.invoice_number` is not unique.** Vendors do send the same invoice twice, and finding those is part of the agent's work.
- **Database tests create a new database per test** on the Compose server, apply the migrations and drop it afterwards. They skip when PostgreSQL is not running, unless `PRAXIS_TEST_POSTGRES=1`, which CI sets.

### Verification results

PostgreSQL 18.7 from `compose.yaml`, Python 3.12, seed 7.

| Command | Result |
| --- | --- |
| `uv run pytest -q -W error` | 14 passed with warnings treated as errors. |
| `uv run ruff check .` | All checks passed. |
| `uv run ruff format --check .` | 16 files already formatted. |
| `uv lock --check` | Lockfile is current. |
| `uv run alembic downgrade base`, `upgrade head`, `python -m praxis_ai.seed` | Rebuilt the row counts above on the development database. A second seed run refuses because the tables are not empty. |

Phase 1 acceptance check:

- **Same rows on an empty database.** `test_rebuild_on_an_empty_database_gives_the_same_rows` loads the seed, migrates down and up, loads again and compares every row of every table.
- **Planted exceptions.** `test_planted_exceptions_are_exactly_what_the_data_shows` runs one detection query per kind as `praxis_readonly` and gets exactly the planted invoices.
- **Read-only role.** `test_readonly_role_cannot_change_anything` shows PostgreSQL rejecting INSERT, UPDATE, DELETE, TRUNCATE, DROP TABLE and CREATE TABLE.
- **CI.** `.github/workflows/ci.yml` runs Ruff and the tests against the Compose PostgreSQL.

## 2026-12-19 · Planning

### Completed

- Created the repository with the [roadmap](ROADMAP.md), the [engineering guide](../AGENTS.md), the MIT licence and a Python `.gitignore`.
- No application code exists. Nothing has been run or measured.

### Decisions

- **Domain: accounts payable for one synthetic company.** It gives the agent documents to read (invoices), a database to query (vendors, purchase orders, payments), a deterministic rule to check (three-way match) and actions with real consequences (approving a payment). All data is generated, so there is no licensing or privacy concern.
- **The model never writes.** The SQL tool uses a read-only PostgreSQL role, so the database enforces the limit even if the SQL check has a gap. Changes go through named actions that require an approval record.
- **Local model, scripted model in tests.** Benchmarks use a local Ollama model behind a configurable provider. Tests and CI use a scripted model that returns fixed tool calls, so they run without a model and give the same result every time.
- **Evaluate actions as well as text.** The benchmark scores tool choice, arguments, SQL results and approval behaviour with deterministic checks. Any model-graded score is reported separately with its limits.
- **Same engineering base as Atlas AI.** Python 3.12, uv, FastAPI, PostgreSQL, Alembic, Pytest, Ruff and GitHub Actions, so the effort goes into the agent.

### Open questions

- Which local model handles tool calls and schema-constrained output reliably enough on the development Mac. Decide in Phase 2 with a small measured comparison.
- Whether the review screen in Phase 6 reuses the React and TypeScript setup from Atlas AI or stays a single server-rendered page.
