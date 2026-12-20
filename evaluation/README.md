# Evaluation

Everything here is scored by deterministic checks against the seeded data. No model grades another model.

## Datasets

| Path | What it holds |
| --- | --- |
| `tasks/v1.json` | 16 agent tasks with the tools, arguments, results, answer values and approval behaviour each one should show. Development set. |
| `tasks/v3.json` | 21 more development tasks. Invoices are named by number and vendors by name, and one invoice number is on two invoices. |
| `tasks/v5.json` | 20 harder development tasks: percentages and differences, records that do not exist, actions that depend on a check, and a request to pay without approval. |
| `tasks/v6.json` | 14 development tasks that end in one proposed action, half approved and half rejected, most with the vendor named by name. |
| `tasks/v7.json` | 16 development tasks on purchase orders, payments per vendor, invoice lines, the spend report and actions that need a lookup first. |
| `tasks/v2.json` | 21 held-out tasks, written before any tuning. Their failed runs are not read. |
| `tasks/v4.json` | 21 held-out tasks, written after the tuning in new phrasings. Their failed runs are not read either. |
| `tasks/v8.json` | 21 held-out tasks, written after the code was frozen at `e83b7a5` and committed before any run. Their runs are not read. |
| `tool_calls/v1.json` | 16 prompts with the tool, and where it is unambiguous the arguments, the first model reply should name. |
| `invoices/v1/` | 12 seeded invoices, each as text and as PDF, and `expected.json` with the correct value of every field. |
| `results/` | One JSON report per benchmark, task set and model. A name ending in `-baseline` is a report from before the speed and accuracy pass. `always` in a name is a run with reasoning before every call. `after` is a run at the later commit `e83b7a5`, and `after-run2` is that run made a second time. `pair` and `brief` are one batch in which `2574aec` and `5f1b930`, the commit that asks for a shorter answer, ran in turn. `pair-idle` and `brief-idle` are that batch again with nothing else using the GPU, and the one to read seconds from. `screena`, `screena2`, `control` and `control2` are the runs that decided on that commit, made from an uncommitted tree with one prompt line changed. |

All expected values come from seed 7 of `praxis_ai.seed`. Tests recompute them from the generator or from a query each task names, so a task cannot drift away from the data.

### Development and held-out tasks

The prompt, the tool descriptions and the checks in the agent were changed while reading failed runs on `v1`, `v3`, `v5`, `v6` and `v7`. Scores on those sets show that the changes did what they were meant to. They overstate how the agent does on new requests.

`v2` and `v4` are the estimate for new requests. Nothing was changed after reading one of their runs. Three things still lean in their favour. The pass or fail of each `v2` task was seen while choosing the model. The `v2` tasks that name an invoice by number were written when the fix for that was already planned. And `v4` was written by the person who had just read every failure on the development sets.

The held-out numbers to quote are those of commit `28c2788`. After that run, `v6` was written from the ids, statuses and failed checks of the two held-out tasks the default had failed, and the agent was changed on `v6`. Those two tasks are development tasks since then. Later runs of `v2` and `v4` show whether the other 40 got worse, and nothing more. For the code after that change the held-out set is `v8`.

`v8` has since decided one question: whether the prompt line of `5f1b930` stays. It ran twice at that commit under a rule set beforehand, and its runs are still unread. The development sets could not decide it, because a rewording of that line with the same meaning loses about three of their 87 tasks. They lean towards the wording they were tuned with.

## Run the benchmark

Needs the Compose PostgreSQL and [Ollama](https://ollama.com) with the named model.

```sh
uv run python -m praxis_ai.benchmark                                  # default model, tasks/v1.json
uv run python -m praxis_ai.benchmark --tasks evaluation/tasks/v2.json --skip-extraction
PRAXIS_MODEL_REASONING=always uv run python -m praxis_ai.benchmark --model qwen3:4b
```

The model's settings come from `PRAXIS_MODEL_NAME` and `PRAXIS_MODEL_REASONING`, and `--model` overrides the name. `qwen3:4b` needs `always`: told not to reason, it reasons in its reply.

The command runs every task on its own freshly seeded database, then the invoice extraction set, and writes `results/benchmark-<task set>-<model>.json`. `--skip-extraction` runs the tasks only. `--label` adds a word to the file name, to keep an experiment apart.

A task that ends with a proposed action is approved or rejected as the task says. The business tables are compared before and after.

Each report records the model, its options, the commit it ran from and whether that tree had uncommitted changes. For every task it keeps the tool calls with shortened results, and the time and token counts of every model call.

### `qwen2.5:7b` and its tool list

Ollama 0.40.19 renders the tool list for `qwen2.5:7b` as a dump of its internal values and not as JSON. The model sees tool names and descriptions without `"name"` or `"parameters"` keys, and sometimes answers with a call Ollama cannot read, which arrives as an empty reply. The other three models get JSON. To see the prompt Ollama builds, add `"_debug_render_only": true` to an `/api/chat` request.

`qwen2.5-json:7b` in the results is the same weights with a template that prints the tools as JSON:

```sh
{ echo 'FROM qwen2.5:7b'; printf 'TEMPLATE """'
  ollama show qwen2.5:7b --template | sed 's/{{ .Function }}}/{{ json .Function }}}/'
  echo '"""'; } > Modelfile
ollama create qwen2.5-json:7b -f Modelfile
```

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
| Answers sent back | Replies the agent returned to the model: empty, with a figure no tool returned, or announcing a step or a proposal without the tool call. |
| Output tokens | Mean tokens the model wrote per task, reasoning included. This is what the time goes on. |
| Extraction field accuracy | Correct fields over all fields of the invoice set. A document with no valid extraction scores zero. |

Limits: 150 tasks on one synthetic company are a regression check for this agent, not an estimate of accuracy on real accounts-payable work. Answer accuracy looks for expected values and cannot tell whether the rest of the answer is true. One task is about 5 points of task success, so a difference of one task between two runs says nothing. A second run is not an exact repeat of the first, even at temperature 0 with the same seed: four runs of the agent code before `5f1b930` completed 126, 128, 125 and 128 of 129 tasks. Seconds per task depend on the hour as well: the same code took 5.5, 7.2 and 13.3 in three batches, so they compare only within one batch. [The progress log](../docs/PROGRESS.md) has that comparison.

## The smaller sets

```sh
uv run python -m praxis_ai.tool_call_eval     # first tool call only, no database
uv run python -m praxis_ai.extraction_eval    # invoice extraction only
```

## Local MLflow tracking

`track.py` is a uv script with its own dependencies, so MLflow stays out of the application. It imports benchmark reports into SQLite under `.praxis/tracking`, which Git ignores. A report that was already imported is skipped.

```sh
uv run evaluation/track.py evaluation/results/benchmark-*.json
uvx --from mlflow==3.18.2 mlflow ui --port 5050 --backend-store-uri sqlite:///.praxis/tracking/mlflow.db
```
