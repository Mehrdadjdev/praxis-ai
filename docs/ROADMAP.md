# Praxis AI roadmap

Build an accounts-payable operations agent that reads business documents, queries a database, calls tools, writes reports and asks a person to approve every consequential action. Build and verify each phase in small steps using local tooling and free services.

The business is synthetic: vendors, purchase orders, invoices and payments for one invented company. The agent's work is the kind an accounts-payable clerk does: record an incoming invoice, match it against its purchase order, answer questions about spend and overdue items, and propose payments or holds.

## Design rules

These hold in every phase and each one has a test.

- The model proposes and code decides. The model has no write access to the database. Its SQL tool connects with a read-only PostgreSQL role.
- Every change to business data goes through a named action with a typed payload. An action runs only when an approval record exists for that exact payload.
- Model output is parsed into a Pydantic schema before anything uses it. Output that fails validation is retried or rejected and is never stored.
- Every run records its steps, tool calls, arguments and results, so a reviewer can replay why the agent did what it did.
- Tests and CI run against a scripted model. A local Ollama model produces the recorded benchmark results.

## Phases

| Phase | Objective | Planned work |
| --- | --- | --- |
| 1. Foundation and business data | Establish a reproducible backend and a realistic database to act on | Python 3.12, uv, FastAPI, Pydantic, PostgreSQL, SQLAlchemy, Alembic, Docker Compose, Pytest, Ruff and GitHub Actions. Model vendors, purchase orders, order lines, invoices and payments. Write a seeded generator for synthetic data with planted exceptions such as duplicate invoices, price mismatches and overdue items. Create separate read-only and application database roles. |
| 2. Document analysis | Turn invoice documents into validated records | Generate synthetic invoices as PDF and text. Extract vendor, dates, line items and totals into Pydantic schemas using schema-constrained output from a local Ollama model behind a configurable provider. Validate arithmetic and references, retry on invalid output and keep the source location of each field. Add the scripted model for tests. |
| 3. Tools and MCP | Give the agent a small, safe set of typed tools | Build a guarded SQL tool that accepts one SELECT statement and applies a row limit and a statement timeout. Add lookups for invoices and purchase orders, a three-way match check and a tool that drafts an action without running it. Serve the tools from an MCP server and call them through an MCP client. The agent itself calls the same toolbox in process. |
| 4. Agent workflow and reports | Complete multi-step tasks with a recorded trajectory | Build a LangGraph workflow that plans, calls tools, reads results and continues until it can answer. Add a step budget, recovery from tool errors and state persisted in PostgreSQL. Generate spend, ageing and exception reports as structured output in which every figure links to the query that produced it. |
| 5. Human approval and audit | Stop before consequential actions and resume on a decision | Pause the workflow with a LangGraph interrupt when it proposes a payment approval, an invoice hold or a vendor status change. Persist the checkpoint, expose approve, reject and edit through the API, then resume. Execute each approved action once and write an audit record with the requester, the decision and the payload. |
| 6. Evaluation and demo | Measure the agent reproducibly and make it reviewable | Version an evaluation dataset of tasks with expected tools, expected results and expected approval behaviour. Report task success, tool and argument accuracy, SQL result accuracy, extraction field accuracy, valid-output rate, approval compliance, step count and latency. Track runs in local MLflow. Add a small review screen for pending approvals and run traces. |

## Acceptance checks

Each phase is complete when its check passes and the result is recorded in the progress log.

| Phase | Acceptance check | Estimate |
| --- | --- | --- |
| 1 | Migrations and the seeded generator rebuild the same row counts and planted exceptions on an empty database. PostgreSQL rejects an INSERT from the read-only role. CI runs tests and Ruff. | 3 h |
| 2 | Field accuracy is reported on a versioned set of synthetic invoices. A test shows that output failing validation does not reach the database. | 3 to 4 h |
| 3 | Tests show the SQL tool refusing writes, multiple statements and unbounded results. An MCP client lists the tools and completes one call to each. | 3 to 4 h |
| 4 | A question that needs at least three tool calls completes with its trajectory stored. A looping run stops at the step budget. Each report figure matches its recorded query. | 4 to 5 h |
| 5 | No change to business data exists without a matching approval record. A rejected action never runs. A run resumes after the process restarts. Approving twice executes once. | 3 to 4 h |
| 6 | One command reproduces the benchmark report from the versioned dataset and a named model. The review screen shows a pending approval and the trace behind it. | 4 to 5 h |

The estimates total 20 to 25 hours.

## How this differs from Atlas AI

[Atlas AI](https://github.com/Mehrdadjdev/atlas-ai) retrieves evidence from documents and answers with citations. Its workflow chooses one lookup or declines, and it only reads. Praxis AI runs multi-step tasks over structured business data, keeps state between steps, changes data through approved actions and is evaluated on what it did as well as what it said.

## Release status

All six phases are complete. Three rounds on speed and accuracy followed, with no change to the phase objectives.

See [the progress log](PROGRESS.md) for verified milestones and the current next step.
