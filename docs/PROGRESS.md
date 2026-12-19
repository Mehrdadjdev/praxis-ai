# Praxis AI progress

## 2026-12-19 · Phase 1 in progress

### Completed and verified

- The name Praxis AI, the accounts-payable domain and the roadmap are approved.
- `src/praxis_ai/main.py` defines the FastAPI application and `GET /health`, which returns HTTP 200 with `{"status":"ok","service":"praxis-ai"}`.
- `tests/test_health.py` calls the route in process with FastAPI's `TestClient` and checks the status code and the exact JSON body.

### Decisions

- **One installed package under `src/praxis_ai/`.** Tests, Alembic and later the MCP server import `praxis_ai` by name, so nothing depends on the working directory being on the import path. The ASGI entry point is `praxis_ai.main:app`.

### Verification results

| Command | Result |
| --- | --- |
| `uv run pytest -q -W error` | 1 passed with warnings treated as errors. |
| `uv run ruff check .` | All checks passed. |
| `uv run ruff format --check .` | 7 files already formatted. |
| `uv lock --check` | Lockfile is current. |

### Next step

Add PostgreSQL with Docker Compose on its own port, the SQLAlchemy models and the first Alembic migration.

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
