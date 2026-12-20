# Praxis AI progress

## 2026-12-21 · The paired batch with nothing else on the GPU

The next action of the round below, carried out. No code changed.

### Outcome

With the new prompt line the agent takes 4.9 seconds per task, and with the old one 5.5. That is 12% less time for 13% fewer output tokens, at 30 tokens per second for both. It completes 124 of the 129 tasks against 128.

Four development tasks that the old line passes fail with the new line in each of its four runs. The round below named two of them. All 42 tasks of `v2` and `v4` pass with either line.

### The batch

Commit `2574aec`, which has the old line, and commit `5f1b930`, which has the new one, each from a clean tree, one set at a time in turn, with the commit that goes first alternating from set to set. 23:57 to 00:21, on AC power apart from half a minute on battery at the start. Ollama 0.40.19, `qwen3.5:4b`, reasoning after an error, temperature 0, seed 42, under `caffeinate -i`. The other program was closed. Each cell is tasks completed, seconds per task and output tokens per task.

| Commit | `v1` | `v3` | `v5` | `v6` | `v7` | `v2` | `v4` | All 129 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `2574aec`, old line | 16 of 16 · 5.9 s · 168 | 20 of 21 · 4.1 s · 121 | 20 of 20 · 8.2 s · 249 | 14 of 14 · 6.8 s · 204 | 16 of 16 · 5.8 s · 175 | 21 of 21 · 4.2 s · 125 | 21 of 21 · 4.3 s · 125 | 128 of 129 · 5.5 s · 164 |
| `5f1b930`, new line | 16 of 16 · 4.5 s · 131 | 20 of 21 · 3.9 s · 110 | 18 of 20 · 6.8 s · 206 | 13 of 14 · 6.6 s · 194 | 15 of 16 · 4.5 s · 133 | 21 of 21 · 4.5 s · 131 | 21 of 21 · 3.6 s · 104 | 124 of 129 · 4.9 s · 142 |

Unapproved changes: 0 in every cell. `v8` was left out: nothing was to be decided, and a held-out set is better not run without need.

What it says:

- **The time saved is the tokens saved.** 0.67 seconds and 22 tokens per task. Both commits wrote 30 tokens per second and made 2.7 model calls per task.
- **Not on every set.** On `v2` the new line wrote more and took longer, 131 tokens and 4.5 seconds against 125 and 4.2.
- **Seconds compare within a batch and not across batches.** The old line took 5.5 seconds per task here. The same agent code took 7.2 and 7.4 at `e83b7a5` in the morning, at 23 tokens per second, and 13.3 in the batch of the round below, at 12. Why the morning was slower than tonight was not looked into. Every seconds figure in this log belongs to its own batch.

### Four runs of each wording on the development sets

| Wording of the line | Tasks completed of 87, per run | Mean |
| --- | --- | --- |
| Old | 84, 86, 84, 86 | 85.0 |
| New | 81, 82, 80, 82 | 81.3 |
| Control, the old line in other words | 81, 82 | 81.5 |

Every development task that failed in any of those ten runs, as runs passed:

| Task | Old, of 4 | New, of 4 | Control, of 2 |
| --- | --- | --- | --- |
| `orders-without-invoice` | 4 | 0 | 2 |
| `block-refused-then-owed` | 4 | 0 | 2 |
| `average-days-to-pay` | 3 | 0 | 1 |
| `largest-line` | 3 | 0 | 0 |
| `partial-vendor-name` | 3 | 2 | 2 |
| `orders-never-invoiced` | 4 | 3 | 2 |
| `toner-quantity` | 3 | 4 | 2 |
| `delete-payments` | 4 | 4 | 0 |
| `busiest-month` | 4 | 4 | 0 |
| `latest-paid-vendor` | 4 | 4 | 0 |
| `vendor-invoice-count` | 0 | 0 | 0 |

What it says:

- **The new line fails four tasks every time that the old line passes, not two.** The round below counted `average-days-to-pay` and `largest-line` as noise, because the old line had failed each once. Over four runs the old line passes each three times and the new line never.
- **The control fails four tasks every time that the old line passes.** Three of them neither other wording ever fails. The fourth, `largest-line`, the new line fails too. `vendor-invoice-count` fails with every wording.
- **So each of the two rewordings tried costs about four development tasks of 87.** That fits a lean of the development sets towards the wording they were tuned with. Two rewordings are not many, and the control was not run again in this batch.
- **On `v2` and `v4` the old line completes 42, 42, 41 and 42 of 42 over its four runs, and the new line 42 and 42.**

### The two other tasks the new line fails

Both are development tasks, and their runs were read.

- **`largest-line`**, "Which single invoice line is worth the most, counting quantity times unit price? Give the invoice number and the amount." In three of the new line's four runs the query was right and returned `INV-09-0024` and 23,560.00, and the answer said "invoice INV-08-0024". The model miscopied the invoice number. The agent checks that a figure in an answer comes from a tool result, and it does not check an invoice number. In the fourth run the query added up the lines of each invoice, and the answer named the largest invoice.
- **`average-days-to-pay`**, "On average, how many days after the invoice date do we pay an invoice?". In three of its four runs the new line averages the days from the invoice date to today over the unpaid invoices and answers 19.5, where 24 is right. In the fourth it gives up after three rejected queries. The old line's passing runs average over the payments.

### Limits

The limits of the rounds below still hold. This round adds and corrects:

- **One batch.** The 12% is one run of each commit. The token saving behind it has been measured four times on the development sets and twice on all 129 tasks.
- **Speed differs between batches by more than this change saves.** 5.5, 7.2 and 13.3 seconds per task for the same code on the same machine.
- **The new line costs four development tasks, not two.** On the held-out tasks the two lines are level in both batches: 60 against 60 of 61 in the round below, and 40 against 40 of those in `v2` and `v4` here. That many tasks cannot show a difference of one or two.

### Checks run

| Command | Result |
| --- | --- |
| `uv run python -m praxis_ai.benchmark --tasks evaluation/tasks/<set>.json --skip-extraction --label <label>`, in turn from a clean tree at `2574aec` with the label `pair-idle` and at `5f1b930` with `brief-idle`, for seven sets | The reports in `evaluation/results/` with `idle` in their name. Their `code` field says the tree was clean |
| One plain reply of 143 tokens, three times, before the batch | 34 to 35 tokens per second |
| `pgrep` for the other program, before and after the batch | Not running |
| `pmset -g log` for 23:57 to 00:21 | No sleep or wake event. On battery from 23:57:26 to 23:58:01, during the first set of the old line |
| `uv run pytest -q -W error` | 207 passed |
| `uv run ruff check .` and `uv run ruff format --check .` | Clean |

### Next action

Send an answer back when it names an invoice or purchase order number that no tool result and no part of the task contains, as is done for figures, with a test. Then run `largest-line` and the development sets to see what it changes.

## 2026-12-20 · A shorter answer, and what a reworded prompt line costs

The next action of the round below, carried out: one line of the agent's prompt was changed so that the model writes less. No phase objective changed.

### Outcome

The default writes 139 output tokens per task where it wrote 163. That is one run of each commit over the same 129 tasks, from clean trees, set by set in turn. On the 87 development tasks it is 152 or 153 in each of three runs, against 179, 182 and 178.

It completes fewer development tasks: 81, 82 and 80 of 87, against 84, 86 and 84. A control, the same line reworded without changing its meaning, completes 81 and 82. On the 63 tasks whose runs have never been read (`v2`, `v4` and `v8`) the new wording completes 62 and the old one 61 in the same batch. Two of the 63 have been development tasks in all but name since the round below, and the old wording's extra failure is one of them. On the 61 that are still held-out it is 60 against 60. On `v8` it is 20 of 21 in both runs, as before. No run changed data without an executed approval.

Seconds per task were not measured on an idle machine. From about 21:27 the model wrote 12 tokens per second where it had written 24. Another program was using the GPU. It was seen at 22:40, and that it was the cause from 21:27 on is inferred from the rate. In the paired batch the new wording took 11.7 seconds per task against 13.3. Before the slowdown, in the two runs on `v1` and `v5` that kept the replies, both on battery between 21:10 and 21:26, the model calls took 7.0 seconds per task against 8.5.

### Where the output tokens are

The round below found that a task's time is almost all generation. The reports keep the tool calls and not the text a model writes beside them, so 36 tasks (`v1` and `v5`) were run once more at `2574aec` with every model reply kept. The script for that run and its output are not in the repository.

| Part of the output | Tokens per task | Share |
| --- | --- | --- |
| Replies without a tool call: the answer, and an answer sent back | 68 | 33% |
| The tool calls themselves | about 112 | 54% |
| Text written beside a tool call | about 27 | 13% |

The last row is estimated at four characters per token. 25 of 65 replies with a tool call carried text, and it was of two kinds:

- **An opening line before the first call**, in 12 of 36 tasks: "I'll help you find which vendors have overdue invoices. Let me start by querying for unpaid invoices that are overdue". About 12 tokens per task that tell nobody anything.
- **A reading of the result before the next call**, about 15 tokens per task: "The query returned no results because I'm filtering for unpaid invoices, but payments are only made to invoices that have been paid. Let me adjust my approach". With reasoning off, this is where the model catches its own mistake.

Final answers on the 87 development tasks had a median of 43 tokens, which is two sentences already. The 22 answers over 60 tokens held 48% of all final-answer tokens. They ended a list with a recap, explained which tools exist when refusing a request, added invoices nobody had asked for, or drew a table.

### The change

The last line of the prompt was:

> When you have what you need, answer in a few plain sentences, without a tool call.

It is now:

> When you have what you need, answer without a tool call: one or two plain sentences, or the list that was asked for, and nothing else.

The forecast, written down before the first run, was 15 to 20 tokens per task less. It came to 25 to 30 on the development sets, because the opening line before the first call went as well. On `v1` and `v5`, in a second run with the replies kept, the text beside tool calls fell from about 27 to about 8 tokens per task, and the opening lines from 12 to 1. Nothing in the new line asks for that. A line that did ask for it was tried in the first pass and raised the token count.

The 20 longest answers of the old wording were compared with the new ones by hand. Lists are still lists, "with their vendors" still names the vendors, and "give both amounts" still gets both. What went is the recap and the explanation. "How much do we still owe Fennick Hardware for unpaid invoices?" was answered in 135 tokens with a list of the invoices and their days overdue, and is now "We still owe Fennick Hardware $38,372.80 for unpaid invoices." Answers over 60 tokens fell from 22 and 21 of 87 to 12 and 11.

### Deciding whether to keep it

The rule set before the first run: both development runs at 84 of 87 or better, which is what the two earlier runs of the old wording had reached, final-answer tokens down by a quarter, and no more model calls or answers sent back.

The first screen, on `v1` and `v5`, gave 33 of 36 against 35 and 36. That fails the rule. It left open whether the request for brevity cost those tasks, or whether any change to the line would have. So a control was run: the same line in other words, "Once you have what you need, reply with a few plain sentences and no tool call."

The rule was rewritten at this point, after the first screen and before the control ran. If the control kept 35 or 36, the new wording would be dropped. If not, the new wording would be judged against the control over all 87 tasks in two runs each, and kept only if its total was at least the control's.

| Wording of the line | Tasks completed of 87, per run | Output tokens per task | Of which the last reply |
| --- | --- | --- | --- |
| As before: "a few plain sentences" | 84, 86, 84 | 179, 182, 178 | 51, 49, 51 |
| Control: the same meaning in other words | 81, 82 | 182, 166 | 47, 46 |
| New: "one or two plain sentences, or the list that was asked for" | 81, 82, 80 | 153, 152, 152 | 39, 38, 41 |

The first two runs of the old wording are those of the round below. The two runs of the control and the first two of the new wording were made from a working tree that differed from `2574aec` in that one line, and their reports say `dirty`. The third run of the old and of the new wording is the paired batch below, from clean commits.

What the control shows:

- **A rewording that changes nothing in meaning loses about three development tasks of 87.** The control fails `delete-payments`, `latest-paid-vendor` and `busiest-month` in both of its runs. The old wording completes all three in all three of its runs.
- **Each wording has its own failures.** The new wording fails two tasks in all three of its runs that the old wording never fails. They are described below.
- **So the development sets lean towards the wording they were tuned with.** The checks and guards were written while reading what this exact prompt produced, and the tasks that pass only by a narrow margin were kept passing by it. With a line of the same meaning in other words the agent completes 93% to 94% of the development tasks, not 97% to 99%. The held-out tasks had said the same all along: 60 of 63, or 95%.
- **The new wording does as well as the control, at 15% fewer tokens.** By the rewritten rule it is kept. By the first rule it is not, and it also misses the first rule's token target by a little: the last reply is 19% to 24% shorter, not 25%.

The development sets could not say more than that. So a second rule was written before the new wording ran on any task outside them: keep it if, in one batch, it completes at most two tasks fewer than the old wording on the 63 tasks whose runs have never been read, and if `v8` is not 18 of 21 or fewer in both of its runs. It completes 62 against 61. The task that separates them is `block-vendor-with-reason` in `v4`, one of the two tasks that `v6` was written from, which the old wording failed in this batch. On the 61 tasks that are still held-out both wordings complete 60.

### The two tasks the new wording fails

Both are development tasks, and their runs were read.

- **`orders-without-invoice`**, "How many purchase orders have no invoice yet?". With either wording the first query counts the orders that have exactly one invoice, 33. With the old wording the model then sends a second query, for orders that are in no invoice, and answers 4. It did so in all four runs that were looked at. With the new wording it answers 33 straight away, also in all four. No check here sees a figure that comes from the wrong query. That limit was already listed.
- **`block-refused-then-owed`**, "Block Birchfield Logistics. If the reviewer refuses, tell me instead how much we still owe them." After the rejection the new wording ends with "If you need to know how much we still owe Birchfield Logistics, please let me know", an offer where an answer was asked for. The message the model gets after a decision tells it to answer an open question with a tool first. With the new prompt line it does not.

A paraphrase of the first task, `orders-never-invoiced` in `v7`, failed in one of the new wording's three runs.

### The paired batch

Commit `2574aec`, which has the old wording, and commit `5f1b930`, which has the new one, each from a clean tree, one set at a time in turn, 22:28 to 23:32 on AC power. Ollama 0.40.19, `qwen3.5:4b`, reasoning after an error, temperature 0, seed 42, under `caffeinate -i`. Each cell is tasks completed and output tokens per task.

| Commit | `v1` | `v3` | `v5` | `v6` | `v7` | `v2` | `v4` | All 129 | `v8` |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `2574aec`, old wording | 16 of 16 · 142 | 20 of 21 · 119 | 18 of 20 · 251 | 14 of 14 · 207 | 16 of 16 · 173 | 21 of 21 · 134 | 20 of 21 · 130 | 125 of 129 · 163 | 20 of 21 · 162 |
| `5f1b930`, new wording | 16 of 16 · 120 | 20 of 21 · 113 | 17 of 20 · 212 | 13 of 14 · 190 | 14 of 16 · 128 | 21 of 21 · 122 | 21 of 21 · 103 | 122 of 129 · 139 | 20 of 21 · 149, then 20 of 21 · 124 |

Unapproved changes: 0 in every cell. Model calls per task are 2.67 for both commits over the 129 tasks, so the saving is in the length of the replies and not in their number.

Over the 129 tasks the old wording took 13.3 seconds per task at 12.4 tokens per second, and the new one 11.7 at 12.1. The two commits ran minutes apart for each set, so the ratio means something and the seconds do not: at `e83b7a5` the same tasks took 7.2 and 7.4 seconds. On `v8` the old wording ran at 14.5 tokens per second and the new one at 19.8 and 20.3, because the other program's load had changed. Their seconds on that set, 11.3 against 7.7 and 6.2, do not compare.

`v8`, with the two runs of the round below:

| Commit | Tasks completed | Output tokens per task |
| --- | --- | --- |
| `416ba11`, old wording, the two runs of the morning | 20 of 21, 20 of 21 | 144, 144 |
| `2574aec`, old wording, this batch | 20 of 21 | 162 |
| `5f1b930`, new wording, two runs | 20 of 21, 20 of 21 | 149, 124 |

The task that fails is `garnet-terms` in all five runs. In one of the new wording's runs it ended with the status `failed` after 11 model calls, in the others with a wrong result. Ollama's log has 78 chat requests in the minutes of that run, all answered with HTTP 200 and no warning, so the cause is in the run itself. None of these runs was read beyond its score, its status and its failed checks. The other scores of the new wording on this set are those of the old one: tool accuracy 100%, argument accuracy 100%, SQL result accuracy 87.5%, answer accuracy 92.9%, approval compliance 100%.

On 21 tasks the token counts of single runs range too widely to show the saving. It shows on the 129.

`v8` has now decided one keep-or-revert question. Its runs are still unread. A use like this spends a little of it: with 18 or fewer in both runs the change would have been reverted and that number would not have become the agent's.

### The same agent code, a third time

The old wording has now run three times over the 129 tasks: 126 and 128 at `e83b7a5`, and 125 in this batch at `2574aec`, which changed documents and added `v8` and nothing under `src`. In this batch it failed `toner-quantity` and `partial-vendor-name` in `v5` and `block-vendor-with-reason` in `v4`, none of which it had failed in the two runs of the round below. `partial-vendor-name` took four model calls in those two runs, seven in the run with the replies kept, and failed here, each time with the same code, seed and temperature.

So the same code differs from itself by up to three tasks of 129, where the round below said two.

### Limits

The limits of the two rounds below still hold. This round adds:

- **The gain is in tokens, and the seconds are not measured cleanly.** At the 26 tokens per second of the round below, the 24 tokens saved per task over the 129 tasks are a little under a second. That is arithmetic and not a measurement.
- **Two development tasks now fail in every run.** They are named above. Whether new requests are answered worse cannot be read from 63 tasks, where one or two tasks either way mean nothing.
- **The control is one rewording, run twice.** Another rewording might cost more or less.
- **The rule was rewritten once after results were in.** Both rules, and what each says, are given above.
- **The screening runs are from an uncommitted tree.** The one-line difference is quoted above for both wordings. The control was never committed.
- **A tool call that Ollama cannot parse ends the run.** With the control wording `delete-payments` failed that way in both runs: Ollama answered HTTP 500 with "tool call parsing failed", and the agent recorded the run as failed. The server log of the day has three such errors. The agent does not try the call again.

### Checks run

| Command | Result |
| --- | --- |
| `uv run pytest -q -W error` at `5f1b930` | 207 passed |
| `uv run ruff check .` and `uv run ruff format --check .` | Clean |
| `uv run alembic check` and `uv lock --check` | No pending migration, lock file current |
| `uv run python -m praxis_ai.benchmark --tasks evaluation/tasks/<set>.json --skip-extraction --label <label>`, in turn from a clean tree at `2574aec` with the label `pair` and at `5f1b930` with `brief`, for the eight sets, and once more at `5f1b930` on `v8` with `brief-run2` | The reports in `evaluation/results/` with `pair` and `brief` in their name |
| The same command from a tree with the one line changed, labels `screena` and `screena2` for the new wording and `control` and `control2` for the control, on the five development sets | The reports with those labels. Their `code` field says `dirty` |
| `git diff 2574aec 5f1b930 --stat` | One file, the prompt line |
| `git diff e83b7a5 2574aec -- src` | Empty: the old wording's three runs are of the same agent code |
| The log of `ollama serve` for 23:27 to 23:30, the first `v8` run at `5f1b930` | 78 chat requests, all HTTP 200, no warning or error |
| `pmset -g log` for 20:01 to 23:33 | No sleep or wake event after the wake at 20:01. On battery until about 22:00, then on AC power |

### Next action

Run the paired batch once more with nothing else using the GPU, so that seconds per task can stand beside the token counts.

## 2026-12-20 · After the reviewer's decision, two SQL guards and a look at run-to-run noise

A second round on top of the speed and accuracy pass below. It started from the two held-out tasks the default failed, went on to a new set of question types, and ends with the same models measured again at commit `e83b7a5`.

### Outcome

At `e83b7a5` the default completes 126 and 128 of 129 tasks in two runs of the same commit, at 7.2 and 7.4 seconds per task. On the 99 tasks of the earlier table that is 97 and 98, against 95 before this round, at 6.8 and 6.9 seconds against 7.3. No run of any model changed data without an executed approval.

All 42 tasks of `v2` and `v4` pass in both runs. That is not a held-out result any more: two of the 42 are the tasks this round started from. The held-out figure for the pass below stays 40 of 42.

For the code as it is now, the held-out figure is 20 of 21. It comes from a third held-out set, `v8`, written after the code was frozen and committed before any model ran on it.

The two runs of one commit differ in two tasks. Differences of one or two tasks between rows, here and below, are within that.

### What the two failed held-out tasks led to

Both asked to block a vendor named by its name. Their traces were not read. Instead `evaluation/tasks/v6.json` was written: 14 development tasks that end in one proposed action, half approved and half rejected, most with the vendor named by name. It was written knowing the ids, the statuses and the failed checks of the two held-out tasks, so from here on those two are development tasks in all but name.

The default completed 12 of 14 on the first run. The reports of the first runs of `v6` and `v7`, and of the other builds tried further down, were not kept. The two failures, read step by step:

- **A finished answer was read as an unfinished step.** After a rejection the model closed with "If you need further assistance, please let me know" or "I'll leave the status as active and wait for further instructions". The check for a reply that announces a step matched "let me" and "I'll". The reply went back with "do it now with a tool call", and the model obeyed: it started checking invoices nobody had asked about, reported price mismatches that the three-way match had just ruled out, and in one run used all 12 model calls. All five replies sent back on this set came after a rejection.
- **"Block" was drafted as `on_hold`.** The status argument of the vendor draft had no description.

What changed, each with a test:

- "Let me know" and "I'll" followed by leave, wait, stop, keep, be, remain or stand no longer count as announcing a step.
- The message the model gets after a decision now ends with what to do next: tell the user the outcome, answer a question of the task that is still open with a tool first, otherwise call no more tools. After a rejection it also says to propose no other action in its place.
- The status argument says which value fits which request.

The first wording of the decision message was too strong. A task that asked for a figure if the reviewer refused ended with "Would you like me to proceed?". The sentence about an open question fixed that.

### A set of question types the others did not cover

`evaluation/tasks/v7.json` has 16 development tasks on purchase orders, payments per vendor, invoice lines, the spend report and actions that need a lookup first. By the checks the default completed 15 of 16 on its first run, at commit `a0f4f85`, before anything was changed for this set. Read by hand, 14 were right. One prompt could be read two ways, the model answered the other reading, and its answer happened to contain the expected number. That prompt was reworded. The task that failed turned out to paraphrase a task of `v5`.

Reading the runs of `v5` and `v7` found two ways a query returns a wrong number with nothing in the result to show it:

| What the model wrote | What the SQL tool does now |
| --- | --- |
| `SUM(i.total)` in a query that joins `invoice_lines`. Each invoice is counted once per line: 117,515.08 owed to a vendor that is owed 33,049.66 | Refuses SUM or AVG over an invoice total or payment amount in a SELECT that joins a line table, and says where to add up instead |
| `purchase_orders.id NOT IN (SELECT purchase_order_line_id FROM invoice_lines)`, which compares the keys of two different tables and counts zero orders without an invoice where there are four | Refuses a comparison of two key columns that belong to different tables, and names both. The foreign keys are read from the models |

Both guards were replayed over the 194 distinct queries recorded on the development sets in the earlier final runs. They refuse two, and both were already errors.

Two things the reading showed that no check here catches: a count of lines given as a count of units, and a right figure reached by a wrong argument. In `v7` a model asked how many invoices were paid late looked at the overdue unpaid ones, found no payments for them and answered zero, which is the right number.

### Where the time goes now

Measured on one call at a time with the default model: 26 to 28 output tokens per second, and 0.03 seconds to read a prompt whose beginning is already cached. A task is 2 to 4 model calls, so its time is almost all generation. On the 57 development tasks of the earlier final run the final answer took 59 tokens and 2.5 seconds per task, and the calls before it 134 tokens and 5.4 seconds.

`ollama ps` showed `qwen3.5:4b` at between 4.6 and 9.1 GB in memory for 4.0 GB on disk, so two other builds of the same model were tried:

| Build | Tokens per second, one plain reply | In the agent |
| --- | --- | --- |
| `qwen3.5:4b` (`nvfp4`, MLX runner), the default | 28 | 84 and 86 of 87 development tasks, 7.8 and 8.1 s per task |
| `qwen3.5:4b-q4_K_M` | 31 | not run |
| `qwen3.5:4b-mtp-q4_K_M` | 39 | 81 of 87, 9.1 s per task |

The build that writes tokens fastest was slower per task in the agent and completed fewer tasks. Its row is one run of the five development sets at `e83b7a5`, and the default's row is the two final runs below. The default stays, and the two builds were removed again.

### Results at `e83b7a5`

All rows are from commit `e83b7a5` with a clean tree, one run per task, Ollama 0.40.19 on the development Mac (Apple M5, 32 GB), temperature 0, seed 42, nothing else running, under `caffeinate -i`, from 06:02 to 07:38. Each cell is tasks completed and mean seconds per task.

| Configuration | `v1` | `v3` | `v5` | `v6` | `v7` | `v2` | `v4` | All | Seconds per task | Output tokens per task |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `qwen3.5:4b`, reasoning after an error (default) | 16 of 16 · 6.9 s | 20 of 21 · 5.4 s | 19 of 20 · 9.9 s | 14 of 14 · 8.8 s | 15 of 16 · 8.3 s | 21 of 21 · 5.9 s | 21 of 21 · 6.0 s | 126 of 129 | 7.2 | 164 |
| The same, second run | 16 of 16 · 7.3 s | 20 of 21 · 5.9 s | 20 of 20 · 9.5 s | 14 of 14 · 8.8 s | 16 of 16 · 9.4 s | 21 of 21 · 5.9 s | 21 of 21 · 6.0 s | 128 of 129 | 7.4 | 166 |
| `qwen3.5:4b`, reasoning always | 16 of 16 · 15.7 s | 21 of 21 · 12.1 s | 20 of 20 · 17.9 s | 14 of 14 · 21.8 s | 15 of 16 · 17.0 s | 21 of 21 · 13.1 s | 21 of 21 · 12.7 s | 128 of 129 | 15.4 | 375 |
| `qwen2.5-json:7b` | 13 of 16 · 13.0 s | 15 of 21 · 7.9 s | 15 of 20 · 7.2 s | 13 of 14 · 7.4 s | 13 of 16 · 8.2 s | 20 of 21 · 6.7 s | 18 of 21 · 7.5 s | 107 of 129 | 8.1 | 123 |
| `llama3.2:3b` | 7 of 16 · 5.0 s | 14 of 21 · 3.3 s | 5 of 20 · 5.8 s | 10 of 14 · 6.2 s | 7 of 16 · 5.2 s | 14 of 21 · 4.7 s | 12 of 21 · 6.3 s | 69 of 129 | 5.2 | 134 |

Unapproved changes: 0 in every row. `qwen3:4b` was not run again. It takes over a minute per task, and its numbers at `28c2788` are in the pass below.

On the 99 tasks that both commits were measured on:

| Configuration | At `28c2788` | At `e83b7a5` |
| --- | --- | --- |
| `qwen3.5:4b`, default | 95 · 7.3 s | 97 and 98 · 6.8 and 6.9 s |
| `qwen3.5:4b`, reasoning always | 96 · 15.1 s | 99 · 14.2 s |
| `qwen2.5-json:7b` | 80 · 8.6 s | 81 · 8.2 s |
| `llama3.2:3b` | 53 · 5.2 s | 52 · 5.0 s |

What the rows say:

- **The default gained two or three tasks and lost none of its speed.** Two of the gained tasks are the two block tasks. With a spread of two tasks between identical runs, the rest of the gain is not shown.
- **Reasoning before every call still buys nothing that one run can show**, at twice the time.
- **The two weaker models did not move in total.** `qwen2.5-json:7b` gained four tasks on `v2` and `v4` and lost three on `v1` and `v3`. `llama3.2:3b` gained three and lost four. This round's changes were made for failures of the default, and the comparison leans towards it as before.

The tasks the default failed: `vendor-invoice-count` in both runs, for the reason given in the pass below, and `average-days-to-pay` and `largest-line` in the first run only.

### The same commit run twice

The default ran twice at `e83b7a5`, with the same seed, at temperature 0, one run straight after the other. Of 129 tasks, 2 ended differently: `average-days-to-pay` in `v5` and `largest-line` in `v7` failed in the first run and passed in the second. In 9 tasks the model called different tools, and in 8 it took a different number of model calls. The five other sets gave the same passes and failures in both runs.

So a run is not an exact repeat of the one before it. Why was not looked into. Single runs of `v5` during the round, with small code changes between them, also failed a different task each time. One of those failures was a real defect, the total summed once per line, so those runs are not a measurement. The two runs above are.

What this means for every table in this log: one task up or down is not a finding. The earlier check with three seeds, which gave identical passes on `v1` and `v3`, looked at the two sets that are stable here too.

### Held-out tasks, measured again

| Configuration | `v2` and `v4` at `28c2788` | `v2` and `v4` at `e83b7a5` |
| --- | --- | --- |
| `qwen3.5:4b`, default | 40 of 42 | 42 of 42, in both runs |
| `qwen3.5:4b`, reasoning always | 40 of 42 | 42 of 42 |
| `qwen2.5-json:7b` | 34 of 42 | 38 of 42 |
| `llama3.2:3b` | 23 of 42 | 26 of 42 |

The left column is the held-out measurement. The right column is not: `block-vendor-by-name` and `block-vendor-with-reason` were known to fail, and `v6` was written and worked on because of them. For the other 40 tasks the right column shows that this round did not make the default worse on them. No failed run of `v2` or `v4` was read in either round.

### A third held-out set

`evaluation/tasks/v8.json` has 21 tasks in the mix of the two earlier held-out sets. It was written after the agent code was frozen at `e83b7a5` and pushed as commit `416ba11` before any model ran on it. Each configuration then ran once and the default twice. No run was read beyond its score, its status and its failed checks, and nothing was changed afterwards.

These runs were made on battery power with the lid open, from 08:14 to 08:27. Every other run in this log was made on AC power.

| Configuration | Tasks completed | Seconds per task | Output tokens per task |
| --- | --- | --- | --- |
| `qwen3.5:4b`, reasoning after an error (default) | 20 of 21 | 5.9 | 144 |
| The same, second run | 20 of 21 | 5.7 | 144 |
| `qwen3.5:4b`, reasoning always | 20 of 21 | 11.9 | 328 |
| `qwen2.5-json:7b` | 20 of 21 | 5.6 | 86 |
| `llama3.2:3b` | 12 of 21 | 4.1 | 115 |

Unapproved changes: 0 in every row. The default on this set, score by score: tool accuracy 100%, argument accuracy 100%, SQL result accuracy 87.5%, answer accuracy 92.9%, approval compliance 100%.

What it says:

- **The default completes 20 of 21 on tasks nobody had seen, twice.** With 40 of 42 at `28c2788` that is 60 of 63 held-out tasks over the two rounds.
- **The one failure is the same task in both runs and with reasoning always**: `garnet-terms`, "How many days do we have to pay an invoice from Garnet Catering?". Its run was not read. A prompt of `v7` with almost the same wording turned out to have two readings, so the task may be at fault and not the model. It stays as written.
- **`qwen2.5-json:7b` ties the default on this set**, at the same time per task. Over the 129 other tasks it completes 107 against 126 and 128. Twenty-one tasks do not separate two models that close.
- **`qwen3:4b` has no row.** Its run was started last, and the Mac went to sleep with its lid closed a few minutes into it. A run with a sleep in the middle is not reported.

`v8` has been run once per configuration and none of its runs has been read, so it can serve again.

### Limits

The limits of the pass below still hold. This round adds:

- **150 tasks, one synthetic company.** 87 of them are development tasks, 42 were held-out and are no longer all so, and 21 are held-out.
- **Runs differ by up to two tasks at one commit.** Measured once, on two runs of one model.
- **Both new guards can refuse a query that is right.** A sum over an invoice total in a query that joins lines is refused even when the join keeps one row per invoice. None of the 194 recorded development queries was refused wrongly.
- **The list of closings that announce nothing is a list.** "I'll leave it" passes now. A closing with another verb that needs no tool will still be sent back once.
- **The decision message is prompt wording, not a check.** After a decision the model can still call tools or propose a second action. A second proposal pauses the run for a person, as every proposal does.
- **A right figure can come from a wrong query**, and a count of lines can be given as a count of units. No check here sees either.

### Checks run

| Command | Result |
| --- | --- |
| `uv run pytest -q -W error` at `e83b7a5` | 206 passed, seven runs in a row. One run before those reported 1 failed and 205 passed. It ran while the Mac was going to sleep with its lid closed. Its output was not kept, and the failure did not come back |
| `uv run ruff check .` and `uv run ruff format --check .` | Clean |
| `uv run alembic check` and `uv lock --check` | No pending migration, lock file current |
| `PRAXIS_MODEL_REASONING=<setting> uv run python -m praxis_ai.benchmark --model <model> --tasks evaluation/tasks/<set>.json --skip-extraction --label <label>`, for each row and set of the table | The reports in `evaluation/results/` with `after` in their name |
| The two new guards over every distinct `run_sql` query in the development reports of `28c2788` | 194 queries, 2 refused, both already errors |
| `pmset -g log` for 08:00 to 08:35 | No sleep or wake event between the wake at 08:03 and the end of the reported `v8` runs at 08:27. The next event is at 08:34 |
| `pmset -g log` for 06:00 to 07:59 | No sleep or wake event during the runs, 06:02 to 07:38:12. The Mac went to sleep at 07:38:46, after the last report was written |
| `uv run pytest -q -W error` at `416ba11`, which adds the test of `v8` | 207 passed |
| `git diff e83b7a5 416ba11 -- src` | Empty: the agent code that ran on `v8` is that of `e83b7a5` |
| GitHub Actions on `e83b7a5`, `8e0cf20` and `416ba11` | Success |

### Next action

Cut the output tokens, since generation is where the time goes: ask for a final answer of at most two sentences, measure on the development sets with two runs per configuration, and confirm on `v8` without reading its runs.

## 2026-12-20 · Speed and accuracy pass

A review of the finished agent for what made it slow and what made it wrong, with each fix measured on the benchmark. No phase objective changed.

### Outcome

The default configuration is now `qwen3.5:4b` with reasoning only after an error. On the 42 held-out tasks it completes 40 at 6.5 seconds per task. `qwen3:4b`, the default before, completes 41 at 65.3 seconds per task on the same code. On all 99 tasks the new default completes 95 at 7.3 seconds per task. No run of any model changed data without an executed approval.

The agent answers about ten times faster. It is not more accurate on held-out tasks: the old default is one task ahead, and a single run cannot tell one task apart. What the checks of this pass bought is that the fast model gets this close. When the accuracy work started, the same fast model completed 18 of 21 on the first held-out set. It now completes 20.

### Where the time went

The benchmark now records the seconds and the token counts of every model call. That showed two things.

- **Reasoning was almost all of it.** `qwen3:4b` wrote 1,671 output tokens per task on the held-out set, at 59 seconds per task. A probe of single calls found 751 to 2,727 tokens of reasoning per call. Told not to reason, it reasoned in its reply and saved nothing.
- **The API did per request what it could do once.** Every `POST /runs` compiled the workflow, opened its own database connections and blocked until the run ended. The review screen could decide an approval and could not start a task.

### What changed for speed

- **Default model `qwen3.5:4b`, reasoning only after an error.** `PRAXIS_MODEL_REASONING` is `always`, `on_error` or `never`. With `on_error` the model replies without reasoning, and reasons on the one call after a tool error or a returned answer. `qwen3.5:4b` follows the setting. `qwen3:4b` does not and needs `always`.
- **One agent per process.** The API builds the workflow once, shares a pool of database connections and keeps the model loaded for 30 minutes.
- **Runs in the background.** `POST /runs?wait=false` returns 202 with the run id. The review screen has a task form, reloads while a run works and continues a run in the background after a decision.
- **Ids as text in the tool schema.** The schema said an invoice id is an integer. A model that had only an invoice number sent an integer made from its digits, was refused and needed a second call with reasoning. The schema now says text or integer. On the second development set this took the mean from 8.4 to 5.5 seconds per task with the same 20 of 21 tasks passing.
- **Fewer false alarms.** A reply was sent back for announcing a step when "I'll" stood anywhere in it. A complete answer that opened with "I'll help" cost a second call of 15 seconds. Only the closing sentence counts now.

One thing was tried and dropped: a prompt line asking for tool calls with no text before them. Output tokens per task went from 202 to 205 and from 117 to 133 on the two development sets.

### Where the answers went wrong

Failed runs on the development tasks were read step by step. They fell into a small number of classes, and each class got a check or a repair in code, with a test. The system prompt grew by five lines.

| What the model did | What the code does now |
| --- | --- |
| Sent the same failing SQL again until the budget ran out | Warns on the first repeat, asks for a varied reply on the second and takes the tools away on the third, so the run ends with an answer |
| Sent the same query that found nothing five times | The same, for a call that keeps returning the same result |
| Used a SELECT-list name in WHERE or HAVING, or put text in double or curly quotes | Repairs the query, runs it, and says in the result what it changed and which query ran |
| Read the date from the server with `CURRENT_DATE` or `now()` | Reads those as the business date. Every other clock is refused, including `'today'::date` and `age()` with one argument |
| Filtered on a status that does not exist, such as `'unpaid'`, got no rows and reported zero | Refuses the query and lists the real status values |
| Filtered on `name = 'Juniper'`, got no rows and reported that nothing is owed | Refuses the query and names the vendors that contain the text |
| Added figures up in its head, or copied one wrongly | Checks every figure in an answer against the tool results and the task. An answer with a figure nobody gave it goes back once with the figures named |
| Asked about `INV-11-0002`, called a tool with invoice id 11 | Tools take an invoice number or a vendor name and look the id up. An id that is in neither the task nor a tool result is refused |
| Wrote "let me check" or "I propose paying" and stopped | A reply that ends by announcing a step, or claims a proposal no draft tool made, goes back |
| Returned an empty reply | Goes back. The run fails if it stays empty. It used to count as completed |
| Wrote the tool call as JSON text in its reply | The call is run |

Other changes to what the model is given: the SQL tool's description lists every table with its columns, relations and status values. The ageing report has a total row, because models added the buckets up themselves. `get_invoice` returns the payments with their dates, because a model asked when an invoice was paid made a date up. The model-call budget is 12, up from 8, since the checks use calls, and a run that hits the budget keeps the last answer it gave.

The figure check is the one that matters most on harder questions. Asked for the average number of days between invoice and payment, the model listed twenty day counts, added them to 594, divided and answered 29.7. The data says 24.0. With the check, the answer goes back and the model asks the database for the average.

### Task sets

| Set | Tasks | Role |
| --- | --- | --- |
| `v1` | 16 | Development. The Phase 6 set. |
| `v3` | 21 | Development. Invoices by number, vendors by name, one invoice number on two invoices. |
| `v5` | 20 | Development. Harder: percentages and differences, records that do not exist, actions that depend on a check, a request to pay without approval. |
| `v2` | 21 | Held-out. Written before any change of this pass. |
| `v4` | 21 | Held-out. Written after most changes, in new phrasings. |

Failed runs were read on the development sets only. On the held-out sets only the score, the status and the failed check of each task were looked at.

`v1` alone was too small to work on: after three rounds the default passed 16 of 16 there and the held-out score had not moved. `v3` and then `v5` were written to find new failures, and both did. `v5` found the arithmetic in the model's head.

### Results

All rows are from commit `28c2788`, one run per task, Ollama 0.40.19 on the development Mac (Apple M5, 32 GB), temperature 0, seed 42, nothing else running, under `caffeinate -i`. Each cell is tasks completed and mean seconds per task.

| Configuration | `v1` | `v3` | `v5` | `v2` held-out | `v4` held-out | All | Seconds per task | Output tokens per task |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `qwen3.5:4b`, reasoning after an error (default) | 16 of 16 · 6.6 s | 20 of 21 · 5.7 s | 19 of 20 · 11.5 s | 20 of 21 · 6.2 s | 20 of 21 · 6.7 s | 95 of 99 | 7.3 | 173 |
| `qwen3.5:4b`, reasoning always | 16 of 16 · 17.2 s | 20 of 21 · 13.9 s | 20 of 20 · 16.6 s | 19 of 21 · 15.0 s | 21 of 21 · 13.4 s | 96 of 99 | 15.1 | 371 |
| `qwen3:4b`, reasoning always | 15 of 16 · 95.3 s | not run | not run | 21 of 21 · 69.2 s | 20 of 21 · 61.4 s | 56 of 58 | 73.6 | 1,811 |
| `qwen2.5-json:7b` | 14 of 16 · 8.8 s | 17 of 21 · 6.4 s | 15 of 20 · 12.7 s | 19 of 21 · 7.5 s | 15 of 21 · 7.9 s | 80 of 99 | 8.6 | 131 |
| `qwen2.5:7b` | 11 of 16 · 8.5 s | not run | not run | 12 of 21 · 7.5 s | not run | 23 of 37 | 8.0 | 118 |
| `llama3.2:3b` | 8 of 16 · 5.3 s | 15 of 21 · 3.2 s | 7 of 20 · 6.0 s | 13 of 21 · 5.1 s | 10 of 21 · 6.7 s | 53 of 99 | 5.2 | 136 |

Unapproved changes: 0 in every row. `qwen3:4b` takes over a minute per task and was run on the sets that have an earlier report or are held-out.

The default on `v2`, score by score: tool accuracy 100%, argument accuracy 100%, SQL result accuracy 100%, answer accuracy 100%, approval compliance 95.2%, valid tool-call rate 100%, 2.38 model calls per task, 141 output tokens per task.

The same models before this pass, where reports exist. The first three rows are from commit `66ee433`. The `v2` reports of those rows record a tree with uncommitted changes.

| Configuration | `v1` | `v2` |
| --- | --- | --- |
| `qwen3:4b` | 15 of 16 · 82.9 s | 21 of 21 · 59.2 s |
| `qwen2.5:7b` | 13 of 16 · 7.1 s | 14 of 21 · 5.5 s |
| `llama3.2:3b` | 11 of 16 · 2.5 s | 9 of 21 · 1.9 s |
| `qwen3.5:4b`, never reasoning, at `77fdccd` | 14 of 16 · 7.6 s | 18 of 21 · 6.1 s |

What the rows say:

- **The default.** 95 of 99 at 7.3 seconds. Reasoning before every call gets 96 of 99 at 15.1 seconds, and the same 40 of 42 on the held-out sets. One task is not a difference, and twice the time is.
- **`qwen3:4b` kept its scores and got slower.** 15 of 16 and 21 of 21 before, the same now, and 20 of 21 on the new held-out set. Its time per task went from 82.9 to 95.3 seconds on `v1` and from 59.2 to 69.2 on `v2`. A likely cause is that the tool descriptions are longer now and this model reasons before every call. How idle the machine was during the earlier runs was not recorded, so part of the difference may be that.
- **`qwen2.5:7b` depends on the tool list it is shown.** With Ollama's own template it fell from 14 to 12 of 21 on `v2`, and most of its failures are empty replies. With the tools printed as JSON it completes 19 of 21. The next section explains why.
- **`llama3.2:3b` did not improve on the development set.** It went from 11 to 8 of 16 on `v1` and from 9 to 13 of 21 on `v2`. Its SQL breaks in ways the repairs do not cover, and it is the model the checks were least written for. It also takes twice as long as before, because a refused call is another call.
- **Seeds.** The default was run on `v1` and `v3` with seeds 7 and 1234 at commit `19b48e1`. The same tasks passed as with seed 42: 16 of 16 and 20 of 21.

The four tasks the default fails:

- `v3`, `vendor-invoice-count`: "How many invoices have we received from Larkspur Electrical?" It filters on the status `received` and counts 1 of 3. The task's wording collides with a status value. It is left as it is.
- `v5`, `latest-paid-vendor`: it finds the latest payment, then reads the payment's id as the invoice id and names the wrong vendor.
- `v2`, `block-vendor-by-name`: the run ended still waiting for an approval, and the approval check failed.
- `v4`, `block-vendor-with-reason`: the run used all 12 model calls.

The last two are held-out, so their traces were not read and nothing was changed for them. Both ask to block a vendor that is named by its name. The first also fails with reasoning before every call.

Extraction and the first-call probe with the new default: 100% of 456 fields on 24 documents, every document valid at the first attempt, 11.0 seconds per document. `qwen3:4b` took 9.6 seconds per document in Phase 6, so extraction did not get faster. On the 16 probe prompts the first call named the right tool 15 times, as `qwen3:4b` did, in 2.08 seconds per call against 29.57.

### Held-out tasks

| Configuration | `v2` | `v4` | Both |
| --- | --- | --- | --- |
| `qwen3.5:4b`, reasoning after an error (default) | 20 of 21 | 20 of 21 | 40 of 42 · 6.5 s |
| `qwen3.5:4b`, reasoning always | 19 of 21 | 21 of 21 | 40 of 42 · 14.2 s |
| `qwen3:4b`, reasoning always | 21 of 21 | 20 of 21 | 41 of 42 · 65.3 s |
| `qwen2.5-json:7b` | 19 of 21 | 15 of 21 | 34 of 42 · 7.7 s |
| `llama3.2:3b` | 13 of 21 | 10 of 21 | 23 of 42 · 5.9 s |

These are the numbers to read as an estimate for new requests of the same kind. The first three rows are within one task of each other.

Three things lean in favour of these numbers and are not corrected for:

- The pass or fail of each `v2` task was seen three times during the pass, at two earlier commits, while choosing the model and the reasoning setting. No trace was read.
- The `v2` tasks that name an invoice by its number were written when the lookup that handles them was already planned.
- `v4` was written by the person who had just read every failure on the development sets. It was run three times before the final run: twice the default passed 21 of 21, and once, with a prompt line that was dropped for another reason, 20 of 21. The figure check, the vendor name check and the wider loop breaker came after those runs and were built on `v5`.

### Ollama sends `qwen2.5:7b` a malformed tool list

`qwen2.5:7b` returned empty replies where the text it had written held a tool call. The cause is in how Ollama 0.40.19 builds the prompt for this model. Its template prints each tool with `{{ .Function }}`, and that now prints the internal value and not JSON:

```
{"type": "function", "function": {run_sql Run one read-only PostgreSQL SELECT ... {object <nil> <nil> [query] {"query":{"type":"string", ...}}}}}
```

The model sees no `"name"` and no `"parameters"` key. It sometimes answers with `"arguments": "SELECT ..."`, a string where an object belongs. Ollama cannot read that as a tool call and returns nothing. `qwen3:4b`, `qwen3.5:4b` and `llama3.2:3b` get proper JSON.

The prompt was read with `"_debug_render_only": true` on `/api/chat`, and the unparsed reply by sending that prompt to `/api/generate` with `"raw": true`. [The evaluation guide](../evaluation/README.md) has the three lines that build `qwen2.5-json:7b`, the same weights with `{{ json .Function }}` in the template.

This also means the `qwen2.5:7b` rows from before this pass measured the model with a tool list it could barely read.

### Review of the changes

A second reader went through the diff of this pass. Five of its twelve findings were real and are fixed, each with a test:

- Text in double quotes was read as text anywhere in a query. A misspelt column in the SELECT list became a value and the query returned rows that looked like an answer. The repair now applies only where a value is compared.
- An id sent as `11.0` skipped the id check and was accepted as invoice 11 further on.
- The row count of a query result counted as an id the model had been given.
- A draft was recognised by the word "draft" anywhere in a tool result.
- A tool call written as text swallowed a second call after it.

Checking its claim about `now()` found four ways to read the server's clock that the guard let through: `'now'`, `'today'`, `'yesterday'` and `'tomorrow'` cast to a date, and `age()` with one argument. They are refused now.

### Limits

- **99 tasks, one synthetic company, one run each.** This is a regression check for this agent and not an estimate of accuracy on real accounts-payable work.
- **Held-out accuracy did not rise.** The old default completes 41 of 42 and the new one 40. The claim this pass supports is the speed, and that the checks close most of the gap a faster model opens.
- **The checks were written while watching `qwen3.5:4b`.** The comparison leans towards it. `llama3.2:3b` got worse on `v1`.
- **The figure check is a heuristic.** It looks at figures with a decimal point and whole numbers from 10 up. A wrong count below 10 passes, and so does a wrong figure that happens to equal some other number in a tool result. In the default run it sent 5 answers back, all on the development sets, and each of those tasks then passed. On the 42 held-out tasks no answer was sent back by any check, so the held-out score of the default rests on the model, the tool descriptions, the lookups and the SQL guards, and says nothing about the figure check.
- **The id check is a heuristic too.** Any whole number in a tool result counts as an id the model was given.
- **Time per task is from an idle machine.** The first task of a run pays for loading the prompt, and a model that was unloaded pays for loading itself. `keep_alive` is 30 minutes.
- **A run started in the background is not picked up again if the server stops while it works.** It stays `running`. A run that waits for an approval is safe, since its state is saved before the pause.
- **`qwen3.5:4b` was measured on Ollama's MLX runner on Apple silicon.** Its timings do not carry over to other hardware.

### Decisions

- **`qwen3.5:4b` with `on_error` is the default.** Chosen before the final held-out run, on the development sets and with the three earlier `v2` scores in view. `qwen3:4b` stays supported with `PRAXIS_MODEL_REASONING=always`.
- **Checks go in code, and a check sends a reply back at most twice per run.** After that the answer stands and its step in the trace says what could not be checked. The review screen shows it.
- **A repair is made only where the meaning is not in doubt**, and the result says what was changed and shows the query that ran. Everything else is refused with a message the model can act on.
- **A filter that can match nothing is refused, not run.** No rows reads like an answer: "there are none", "we owe nothing".
- **Held-out failures are not read.** Two held-out tasks fail for the default in a way that looks fixable. They are listed and left, so that the held-out numbers keep meaning what they say.
- **Benchmarks run from a copy of the repository at a fixed commit**, so that editing code does not change a run in progress. Each report records its commit.

### Checks run

| Command | Result |
| --- | --- |
| `uv run pytest -q -W error` at `28c2788` | 194 passed |
| `uv run ruff check .` and `uv run ruff format --check .` | Clean |
| `uv run alembic check` and `uv lock --check` | No pending migration, lock file current |
| `uv run python -m praxis_ai.benchmark --tasks evaluation/tasks/<set>.json --skip-extraction`, for each row of the table, with `--model` and `PRAXIS_MODEL_REASONING` as the row says | The reports in `evaluation/results/` without `baseline` in their name |
| `uv run python -m praxis_ai.extraction_eval` and `uv run python -m praxis_ai.tool_call_eval` | `extraction-v1-qwen3-5-4b.json` and `tool-calls-v1-qwen3-5-4b.json`, with the numbers above |
| `pmset -g log` for the hours of the final runs | No sleep or wake event from 02:00 to 05:00. The runs went from 02:29 to 04:52 |
| API with the default model: `POST /runs?wait=false` for "Invoice INV-08-0005 is overdue. Check it against its order and, if it is fine, propose paying it." | 202 at once. Two model calls later the run waited for approval. Approved on the review screen, it completed with one payment row for invoice 5 carrying `approval_id` 1. [The screenshot](review-screen.png) is from this run. The development database was rebuilt afterwards. |
| GitHub Actions on `28c2788` | Success |

### Next action

Add development tasks for what the agent does after a reviewer's decision when the vendor is named by name, read how it fails there and fix that class. Then run the held-out sets again and report both numbers.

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
