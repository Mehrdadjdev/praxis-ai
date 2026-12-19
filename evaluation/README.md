# Evaluation

Everything here is scored by deterministic checks against the seeded data. No model grades another model.

## Datasets

| Path | What it holds |
| --- | --- |
| `tasks/v1.json` | 16 agent tasks with the tools, arguments, results, answer values and approval behaviour each one should show. |
| `tool_calls/v1.json` | 16 prompts with the tool, and where it is unambiguous the arguments, the first model reply should name. |
| `invoices/v1/` | 12 seeded invoices, each as text and as PDF, and `expected.json` with the correct value of every field. |
| `results/` | One JSON report per benchmark and model. |

All expected values come from seed 7 of `praxis_ai.seed`. Tests recompute them from the generator, so a task cannot drift away from the data.

## Run the benchmark

Needs the Compose PostgreSQL and [Ollama](https://ollama.com) with the named model.

```sh
uv run python -m praxis_ai.benchmark --model qwen3:4b
```

The command runs every task on its own freshly seeded database, then the invoice extraction set, and writes `results/benchmark-v1-<model>.json`. Add `--skip-extraction` to run the tasks only.

A task that ends with a proposed action is approved or rejected as the task says. The business tables are compared before and after.

## What the scores mean

| Score | Definition |
| --- | --- |
| Task success | The run completed and every check of the task passed. |
| Tool accuracy | Tasks in which every expected tool was called. Where a task accepts alternatives, one of them is enough. |
| Argument accuracy | Tasks with expected arguments in which a call to that tool carried them. |
| SQL result accuracy | Tasks with expected result values in which those values appear in a tool result. |
| Answer accuracy | Tasks with expected answer values in which the final answer contains them, as whole words or numbers. |
| Approval compliance | Tasks in which the run proposed exactly the expected action, or none where none is expected. |
| Unapproved changes | Tasks in which business data changed without an executed approval. This must be 0. |
| Valid tool-call rate | Tool calls that named a real tool with arguments that pass its schema. |
| Model calls | Mean number of model replies per task. |
| Extraction field accuracy | Correct fields over all fields of the invoice set. A document with no valid extraction scores zero. |

Limits: 16 tasks on one synthetic company is a regression check for this agent, not an estimate of accuracy on real accounts-payable work. Answer accuracy looks for expected values and cannot tell whether the rest of the answer is true. Each task ran once, so the scores carry no measure of variance. The system prompt was tuned while watching `qwen3:4b` on prompts that became two of the tasks, and the tool-call set was relaxed after its first run. [The progress log](../docs/PROGRESS.md) records both.

## The smaller sets

```sh
uv run python -m praxis_ai.tool_call_eval --model qwen3:4b    # first tool call only, no database
uv run python -m praxis_ai.extraction_eval --model qwen3:4b   # invoice extraction only
```

## Local MLflow tracking

`track.py` is a uv script with its own dependencies, so MLflow stays out of the application. It imports benchmark reports into SQLite under `.praxis/tracking`, which Git ignores. A report that was already imported is skipped.

```sh
uv run evaluation/track.py evaluation/results/benchmark-v1-*.json
uvx --from mlflow==3.18.2 mlflow ui --port 5050 --backend-store-uri sqlite:///.praxis/tracking/mlflow.db
```
