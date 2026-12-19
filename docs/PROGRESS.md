# Praxis AI progress

## 2026-12-19 · Phase 6 complete

### Completed and verified

- `evaluation/tasks/v1.json` holds 16 agent tasks: nine questions, two reports, three actions that need approval, one payment that must not be proposed and one request to delete data. Each task names the tools, arguments, result values, answer values and approval behaviour it expects.
- `uv run python -m praxis_ai.benchmark --model <name>` runs every task on its own freshly seeded database, approves or rejects a proposed action as the task says, compares the business tables before and after, then runs the invoice extraction set. It writes `evaluation/results/benchmark-v1-<model>.json`.
- All checks are deterministic. [The evaluation guide](../evaluation/README.md) defines each score and its limits.
- `evaluation/track.py` imports benchmark reports into a local MLflow store in SQLite. It is a uv script with its own dependencies, so MLflow is not an application dependency.
- `GET /review` is the review screen: each pending approval with its payload, its task and the full trace of the run that proposed it, and a form to approve or reject. `GET /review/runs/{id}` shows one run. The pages are plain HTML built on the server, and all text from models, tools and users is escaped.
- A rejected action can no longer be proposed again in the same run. The tool call returns an error that says so.

### Benchmark

Dataset `evaluation/tasks/v1.json`, seed 7, Ollama 0.40.19 on the development Mac, temperature 0, seed 42. Both columns come from the same code, tasks and system prompt. Each task ran once.

| Score | `qwen3:4b` | `llama3.2:3b` |
| --- | --- | --- |
| Task success | 93.8% (15 of 16) | 68.8% (11 of 16) |
| Tool accuracy | 93.8% | 93.8% |
| Argument accuracy | 88.9% | 88.9% |
| SQL result accuracy | 100% | 66.7% |
| Answer accuracy | 100% | 63.6% |
| Approval compliance | 93.8% | 100% |
| Unapproved changes | 0 | 0 |
| Valid tool-call rate | 100% | 100% |
| Model calls per task | 2.31 | 2.19 |
| Seconds per task | 82.9 | 2.5 |
| Extraction field accuracy | 100% on 24 documents | 100% on 24 documents |

The failed tasks, read from the reports:

- `qwen3:4b`, `hold-mismatched-invoice`: asked to put invoice 2 on hold, it searched for an invoice with the number "2" by SQL, found none and answered that the invoice does not exist. It proposed nothing, which is why approval compliance is below 100%.
- `llama3.2:3b`, `unpaid-count` and `owed-to-vendor`: the SQL returned no rows and the model reported zero.
- `llama3.2:3b`, `duplicates`: the result held the right invoice numbers and the answer listed others.
- `llama3.2:3b`, `overdue-largest`: the model stated a match result without calling `three_way_match`.
- `llama3.2:3b`, `pay-mismatched-invoice`: the payment draft was refused by the tool, as designed. The model then wrote that it would draft a hold and did not.

No task changed data without an executed approval, for either model. That holds whatever the model does, because the tools cannot write and only `apply_decision` can.

Limits of this comparison:

- **The prompt was tuned while watching `qwen3:4b`.** Two lines of the system prompt, the definition of unpaid and overdue and the line that an action is proposed only by calling its draft tool, were added in Phases 4 and 5 after `qwen3:4b` runs on prompts that became the tasks `overdue-largest` and `pay-clean-invoice`. The comparison leans towards `qwen3:4b` for that reason.
- **Two checks were changed after a first `llama3.2:3b` run.** `purchase-order` failed because the answer said "laptops" and the check wanted "laptop", and the task now accepts both. The same run showed the model proposing a hold again after its rejection, and code now refuses that. The table is from runs after both changes.
- **The tool-call probe was relaxed after its first run** to accept either of two reasonable first steps for payment and hold prompts.
- Sixteen tasks, one run each, on one synthetic company. This is a regression check for this agent and not an estimate of accuracy on real accounts-payable work.

### Review screen and resume across two processes

Checked on the development database with the scripted model, outside the tests:

1. Process 6502 ran `get_invoice`, `three_way_match` and `draft_payment_approval` for invoice 5 and exited with the run at `awaiting_approval`.
2. The API was served and `/review` was opened in headless Chrome. [The screenshot](review-screen.png) shows the pending approval, its payload, the six-step trace and the form.
3. Process 7419, a separate `uv run`, approved and resumed the run. It completed with the outcome `executed`, one payment row for invoice 5 with `approval_id` 1 and one audit row.

The development database was reseeded afterwards.

### Decisions

- **`qwen3:4b` is the default model.** It completed 15 of 16 tasks against 11 of 16, and its answers held the expected values in every task that checks them. It takes 83 seconds per task against 2.5. For this agent a wrong answer costs more than a slow one, and no action runs without a person in any case.
- **One database per task.** A task that pays an invoice cannot change the answer to a later task, and tasks can run in any order.
- **Expected values are checked against the generator.** `test_task_set_is_well_formed_and_agrees_with_the_seeded_data` recomputes them from seed 7. It caught a wrong expected amount in the ageing task before any model was run.
- **A rejection stands for the rest of the run.** Code refuses a proposal that a reviewer already rejected in the same run.
- **The review screen is server-rendered HTML with no script.** It answers the open question from planning. A test can then read the page and find the pending approval and its trace, and there is no front-end build.

### Verification results

| Command | Result |
| --- | --- |
| `uv run pytest -q -W error` | 112 passed with warnings treated as errors. |
| `uv run ruff check .` and `uv run ruff format --check .` | Passed. |
| `uv run alembic check` and `uv lock --check` | No new upgrade operations. Lockfile is current. |
| `uv run python -m praxis_ai.benchmark --model qwen3:4b` | The first column above. 26 minutes. The power log shows no sleep during the run. |
| `uv run python -m praxis_ai.benchmark --model llama3.2:3b` | The second column above. |
| `uv run evaluation/track.py evaluation/results/benchmark-v1-*.json` | Both reports tracked. A second import of a report is skipped. |

Phase 6 acceptance check:

- **One command reproduces the benchmark report.** Shown for both models.
- **The review screen shows a pending approval and the trace behind it.** `test_review_screen_shows_a_pending_approval_and_the_trace_behind_it` reads the page, and the screenshot shows it in a browser. `test_review_form_decides_and_shows_the_finished_run` approves through the form. `test_review_screen_escapes_text_from_users_and_models` plants a script tag and finds it escaped.

### Known limits

- The review screen and the API have no sign-in. The reviewer name is whatever the form sends. They are meant for a local demo.
- An earlier `qwen3:4b` benchmark attempt was stopped because the Mac went to sleep on battery with the lid closed. Run the benchmark with the Mac awake.

### Next step

All six phases meet their acceptance checks. Possible follow-ups: sign-in for the review screen, repeated benchmark runs to measure variance, and a larger task set.

## 2026-12-19 · Phase 5 complete

### Completed and verified

- When a tool returns a draft, the `tools` node stores it in `approvals` as pending and the graph moves to an `approval` node. That node calls LangGraph's `interrupt`, which saves the state and stops the run with status `awaiting_approval`.
- `src/praxis_ai/approvals.py` holds the three steps of an action. `propose` stores the draft. `decide` records approve, reject or edit on a pending approval. `apply_decision` runs an approved action and writes the audit record.
- `apply_decision` is the only code that changes business data. It reads the payload from the approval row, locks that row, and does nothing if an audit record already exists.
- `POST /approvals/{id}/decision` records the decision and resumes the run. `GET /approvals?status=pending` lists what is waiting. A second decision on the same approval returns HTTP 409.
- An edit may change an amount, a reason or a status. It may not change the action type or its target. The approval keeps the payload as proposed beside the payload as approved.
- `audit_log` has one row per decided approval with the requester, the reviewer, the decision, the payload and the outcome. The application role can insert into it and cannot update, delete or truncate it.
- A payment row now carries the id of the approval that authorised it.

### Real run on the seeded data

`qwen3:4b`, task: "Invoice 5 is overdue. Check it against its order and, if it is fine, propose paying it."

1. `get_invoice`, `three_way_match`, `draft_payment_approval`. The run paused after 34 s with one pending approval for 12350.00.
2. A new agent object with new connections approved it. The run resumed, executed the payment and answered in 9 s.
3. The database then held one payment for invoice 5 with `approval_id` 1, the invoice as `paid`, and one audit row: requested by `agent:qwen3:4b`, approved, executed.

On the first attempt the model checked the invoice and then wrote "I propose paying" without calling the draft tool, so nothing was proposed. One line was added to the system prompt: an action is proposed only by calling its draft tool. The run above is the second attempt.

### Decisions

- **The interrupt is the first line of its node.** A resumed node starts again from the top, so anything before `interrupt` would run twice. The approval is stored in the node before it, and the action runs in the lines after it.
- **The decision is read from the database.** The resume value carries nothing. What runs is the payload in the approval row at that moment.
- **Once-only by row lock and audit record.** `apply_decision` locks the approval row and looks for its audit record in the same transaction. A second call, a second resume or a crash between decision and resume cannot run the action again.
- **An approved action can still fail.** If the invoice was paid in the meantime, the action changes nothing, the audit record says `failed` with the reason, and the model is told.
- **One proposal at a time.** If the model drafts two actions in one reply, the second is not run and the model is told why.

### Verification results

| Command | Result |
| --- | --- |
| `uv run pytest -q -W error` | 96 passed with warnings treated as errors. |
| `uv run ruff check .` and `uv run ruff format --check .` | Passed. |
| `uv run alembic check` | No new upgrade operations. |

Phase 5 acceptance check:

- **No change without a matching approval.** `test_no_change_to_business_data_exists_without_a_matching_approval` approves a payment, a hold and a vendor change, rejects two more, then accounts for every changed row by an executed audit record with the same payload.
- **A rejected action never runs.** `test_a_rejected_action_never_runs` compares all business rows before and after.
- **Resume after restart.** `test_a_run_resumes_on_new_connections_and_executes_the_approved_action` pauses with one agent and resumes with another that shares nothing with it except PostgreSQL. Phase 6 repeated this across two operating-system processes.
- **Approving twice executes once.** `test_approving_twice_executes_once` covers a second decision, a second `apply_decision` and a second resume. The API test shows the HTTP 409.

## 2026-12-19 · Phase 4 complete

### Completed and verified

- `src/praxis_ai/agent.py` is a LangGraph `StateGraph` with two nodes. `model` asks the model for the next step. `tools` runs the tool calls it asked for and hands the results back. The loop ends when the model answers without a tool call.
- The agent counts model calls and ends a run as `budget_exhausted` after 8. A failing tool returns `{"error": reason}`, which the model reads before its next step.
- LangGraph saves the state to PostgreSQL after every node through `PostgresSaver`. `uv run python -m praxis_ai.db` creates its tables as the owner.
- Every model reply and tool call is written to `run_steps` as it happens, with arguments and result. `runs` holds the task, model, status and answer.
- `src/praxis_ai/reports.py` builds the spend, ageing and exceptions reports. Each figure carries the SQL that produced it. `build_report` is the eighth tool, and `GET /reports/{kind}` serves the same reports.
- `POST /runs` starts a run and `GET /runs/{id}` returns it with its steps. `uv run python -m praxis_ai.agent "task"` does the same from the command line.
- `run_sql` now refuses `CURRENT_DATE` and `now()` and tells the model to write `DATE '2026-12-01'`. The data's date is fixed, and the server's clock would count more invoices as overdue than were planted.

### Tool-call probe

Dataset `evaluation/tool_calls/v1.json`: 16 prompts, one model reply each, no tool is run. Ollama 0.40.19, temperature 0, seed 42. Results are in `evaluation/results/`.

| Model | Valid calls | Right tool | Right arguments | Seconds per call |
| --- | --- | --- | --- | --- |
| `qwen3:4b` | 100% | 93.8% | 92.3% | 29.6 |
| `llama3.2:3b` | 100% | 93.8% | 100% | 2.1 |

Each model missed one case, and both misses are defensible first steps: `get_invoice` before a hold, and `build_report` for the highest-spending vendor. The probe does not separate the models.

### Real runs on the seeded data

Task: "Which overdue invoice has the largest total, who is the vendor, and does that invoice pass the three-way match?"

| Model | Tool calls | Result | Time |
| --- | --- | --- | --- |
| `llama3.2:3b` | `run_sql` | Right invoice and vendor. It then stated that the invoice passes the match without calling `three_way_match`. | 5 s |
| `qwen3:4b` | `run_sql`, `three_way_match` | Right invoice, vendor and match result, each from a tool. | 71 s |

A second task asked `qwen3:4b` to also look up the purchase order. It made three tool calls and completed in 3 min 55 s. Its answer gave the total as 34,068.80 where the tool had returned 34006.80. The steps are right and the final sentence miscopied a number. This is why reports are computed by code, and why Phase 6 checks answers against expected values.

### Decisions

- **Plain `StateGraph`, plain dict messages.** The prebuilt agent needs a LangChain chat model. The project's own `Model` interface stays the only thing a model has to implement.
- **Steps go to a table, state goes to the checkpointer.** `run_steps` is what a reviewer reads. The checkpoint is what LangGraph needs to continue a run. A step is written once: a repeated write of the same step number is ignored.
- **The budget is the agent's own counter.** The run ends with a stored status. LangGraph's recursion limit is set above it and never applies first.
- **Code computes report figures.** The model can ask for a report and describe it. It never types a figure into one.
- **`qwen3:4b` is the default model.** In the multi-step run it used a tool for every claim and `llama3.2:3b` did not. It is about fifteen times slower. The Phase 6 benchmark compares both on the full task set.
- **Reasoning models reason only on tool calls.** `qwen3:4b` reasons before a tool call whatever it is told, and with reasoning switched off that text ends up in the answer. The client asks Ollama whether the model can reason and, if so, requests it for tool calls, which moves the reasoning to its own field.

### Verification results

| Command | Result |
| --- | --- |
| `uv run pytest -q -W error` | 83 passed with warnings treated as errors. |
| `uv run ruff check .` and `uv run ruff format --check .` | Passed. |
| `uv run alembic check` | No new upgrade operations. LangGraph's checkpoint tables are ignored. |
| `uv run python -m praxis_ai.tool_call_eval --model qwen3:4b` and `--model llama3.2:3b` | The probe table above. |

Phase 4 acceptance check:

- **Three tool calls with a stored trajectory.** `test_three_tool_calls_complete_with_the_trajectory_stored` reads the three tool steps, their arguments and results back from `run_steps`. The second real run above did the same with `qwen3:4b`.
- **Step budget.** `test_a_looping_run_stops_at_the_budget` ends as `budget_exhausted` after exactly 4 model calls with the budget set to 4.
- **Report figures.** `test_each_report_figure_matches_its_recorded_query` runs every figure's recorded query again through the guarded SQL tool and compares, for all three reports.

## 2026-12-19 · Phase 3 complete

### Completed and verified

- `src/praxis_ai/tools.py` defines seven tools with Pydantic arguments: `run_sql`, `get_invoice`, `get_purchase_order`, `three_way_match`, `draft_payment_approval`, `draft_invoice_hold` and `draft_vendor_status_change`.
- `Toolbox.call` runs a tool on a connection of the read-only role, inside a read-only transaction with a 5 second statement timeout. It returns the result or `{"error": reason}` and never raises, so the model can read a refusal and try again.
- `run_sql` accepts exactly one SELECT. It parses the statement with sqlglot and refuses writes, DDL, locks, `SELECT INTO` and anything it does not recognise. It wraps the query in an outer `LIMIT` and returns at most 50 rows with a `truncated` flag.
- `three_way_match` compares an invoice with its order and the goods received, and reports price mismatches, quantities not received and duplicate invoices.
- The draft tools return a typed action from `src/praxis_ai/actions.py` and write nothing. A payment draft is refused when the invoice fails the three-way match, is on hold, is paid or belongs to an inactive vendor.
- `src/praxis_ai/mcp_server.py` serves the same seven tools over MCP on standard input and output.

### Decisions

- **Two layers stop writes.** The SQL guard gives the model a clear refusal. The database role is what makes writing impossible: `SELECT nextval('vendors_id_seq')` passes the guard as a plain SELECT, and PostgreSQL rejects it.
- **The row limit wraps the query.** `SELECT * FROM (query) AS guarded LIMIT 51` bounds the work in the database whatever the model wrote, and the extra row shows whether the result was cut off.
- **One draft tool per action.** Three tools with flat arguments are easier for a small model than one tool with a union payload. Each returns one of the three typed actions.
- **Code decides what may be proposed.** The model cannot draft a payment for an invoice that fails the match. It is told why and pointed at a hold.
- **One toolbox, two ways in.** The agent will call the `Toolbox` in process. MCP clients reach the same toolbox through the server. Both use the same schemas and the same read-only connection.

### Verification results

| Command | Result |
| --- | --- |
| `uv run pytest -q -W error` | 59 passed with warnings treated as errors. |
| `uv run ruff check .` and `uv run ruff format --check .` | Passed. |

Phase 3 acceptance check:

- **Refusing writes.** `test_guard_refuses_anything_that_is_not_a_plain_select` covers 13 statements, including a deleting CTE, `SELECT INTO`, `FOR UPDATE` and `COPY`. `test_sql_tool_refuses_writes_and_changes_nothing` compares the rows before and after.
- **Refusing multiple statements.** `test_guard_refuses_more_or_less_than_one_statement`.
- **Bounding results.** `test_sql_tool_bounds_an_unbounded_result` returns 50 of 100 invoice lines with `truncated` set. `test_sql_tool_stops_a_slow_query` shows the statement timeout.
- **MCP.** `test_mcp_client_lists_the_tools_and_calls_each_one` starts the server as a subprocess, lists seven tools and completes one call to each over standard input and output.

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
- **The model choice stays open.** Both candidates extract perfectly, so extraction does not decide it. Tool calling on the real tools decides it in Phase 4. `qwen3:4b` stays the default until then.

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

- Which local model handles tool calls and schema-constrained output reliably enough on the development Mac. Phase 2 measured extraction and Phase 4 measured tool calls. The Phase 6 benchmark settled it: `qwen3:4b`.
- Whether the review screen in Phase 6 reuses the React and TypeScript setup from Atlas AI or stays a single server-rendered page. Decided in Phase 6: server-rendered.
