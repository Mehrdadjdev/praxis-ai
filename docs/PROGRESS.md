# Praxis AI progress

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
- **Praxis AI is a working title.** Rename the directory and remote before the first push if a different name is chosen.

### Open questions

- Which local model handles tool calls and schema-constrained output reliably enough on the development Mac. Decide in Phase 2 with a small measured comparison.
- Whether the review screen in Phase 6 reuses the React and TypeScript setup from Atlas AI or stays a single server-rendered page.

### Next step

Approve the roadmap and the name. Then start Phase 1 with one step: `uv init` the project, add FastAPI with `GET /health`, and pass one test plus Ruff.
