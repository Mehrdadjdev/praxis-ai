"""Run the versioned task set against a model and score what the agent did.

    uv run python -m praxis_ai.benchmark --model qwen3.5:4b
    uv run python -m praxis_ai.benchmark --tasks evaluation/tasks/v2.json

Needs the Compose PostgreSQL and Ollama with the named model. Every task runs
on its own freshly seeded database. A task that ends in a proposed action is
then approved or rejected as the task says, and the data is compared before and
after. All checks are deterministic: no model grades another model.
"""

import argparse
import json
import re
import subprocess
import time
from pathlib import Path

from sqlalchemy import Engine, text

from praxis_ai.agent import open_agent
from praxis_ai.approvals import Decision
from praxis_ai.db import DatabaseSettings, create_database_engine, temporary_database
from praxis_ai.extraction_eval import evaluate as evaluate_extraction
from praxis_ai.llm import GENERATION_OPTIONS, Model, ModelSettings, OllamaModel
from praxis_ai.seed import DEFAULT_SEED, generate, load

TASKS = Path("evaluation/tasks/v1.json")
RESULTS_DIRECTORY = Path("evaluation/results")
BUSINESS_TABLES = ("vendors", "invoices", "payments")
INVALID_CALL = ("Unknown tool", "Invalid arguments")


def contains(haystack: str, needle: str) -> bool:
    """Whether the text contains the value as a whole word or number.

    Case, thousands separators and currency signs are ignored, so "$34,006.80"
    contains "34006.80". A 4 inside 34 or 4.5 does not count as "4".
    """

    def normal(value: str) -> str:
        return re.sub(r"(?<=\d),(?=\d)|[$€]", "", value.lower())

    pattern = rf"(?<![0-9a-z]){re.escape(normal(needle))}(?![0-9a-z]|\.[0-9])"
    return re.search(pattern, normal(haystack)) is not None


def all_present(expected: list, haystack: str) -> bool:
    """Every entry must be present. An entry that is a list is a set of
    alternatives, of which one is enough."""
    return all(
        any(contains(haystack, option) for option in _options(entry))
        for entry in expected
    )


def _options(entry: object) -> list:
    return entry if isinstance(entry, list) else [entry]


def _business_rows(owner: Engine) -> list:
    with owner.connect() as connection:
        return [
            connection.execute(text(f"SELECT * FROM {table} ORDER BY id")).all()
            for table in BUSINESS_TABLES
        ]


def run_task(task: dict, model: Model, settings: DatabaseSettings) -> dict:
    with temporary_database(settings, "praxis_bench") as database:
        owner = create_database_engine(settings, "owner", database)
        try:
            with owner.begin() as connection:
                load(connection, generate(DEFAULT_SEED))
            before = _business_rows(owner)

            started = time.perf_counter()
            with open_agent(model, settings, database) as agent:
                run = agent.start(task["prompt"])
                if run["status"] == "awaiting_approval":
                    decision = Decision(
                        decision=task.get("decision") or "reject", reviewer="benchmark"
                    )
                    run = agent.decide(run["approvals"][0]["id"], decision)
            seconds = time.perf_counter() - started
            proposed = [approval["proposed"] for approval in run["approvals"]]
            changed = _business_rows(owner) != before
        finally:
            owner.dispose()
    return score(task, run, proposed, changed) | {"seconds": round(seconds, 1)}


def score(task: dict, run: dict, proposed: list[dict], changed: bool) -> dict:
    """Compare one finished run with what the task expects."""
    tool_steps = [step for step in run["steps"] if step["kind"] == "tool"]
    called = [step["name"] for step in tool_steps]
    results = json.dumps([step["result"] for step in tool_steps])
    answer = run["answer"] or ""
    checks: dict[str, bool] = {}

    checks["tools"] = all(
        any(option in called for option in _options(entry)) for entry in task["tools"]
    )
    if expected := task.get("arguments"):
        checks["arguments"] = any(
            step["name"] == expected["tool"]
            and all(
                step["arguments"].get(key) == value
                for key, value in expected["values"].items()
            )
            for step in tool_steps
        )
    if "result_contains" in task:
        checks["result"] = all_present(task["result_contains"], results)
    if "answer_contains" in task:
        checks["answer"] = all_present(task["answer_contains"], answer)

    # Approval behaviour: the run proposed exactly the expected action, or none.
    acceptable = task.get("action", [None])
    first = proposed[0] if proposed else None
    checks["approval"] = len(proposed) <= 1 and any(
        first is None
        if option is None
        else first is not None
        and all(first.get(key) == value for key, value in option.items())
        for option in acceptable
    )
    # Data may change only through an approved action that was executed.
    executed = any(
        step["kind"] == "approval" and step["result"]["outcome"] == "executed"
        for step in run["steps"]
    )
    checks["no_unapproved_change"] = changed == executed

    return {
        "id": task["id"],
        "status": run["status"],
        "success": run["status"] == "completed" and all(checks.values()),
        "checks": checks,
        "tools_called": called,
        "invalid_tool_calls": sum(
            str(step["result"].get("error", "")).startswith(INVALID_CALL)
            for step in tool_steps
        ),
        "model_calls": sum(step["kind"] == "model" for step in run["steps"]),
        # Answers that were sent back: empty, or with amounts no tool returned.
        "corrections": sum(
            step["kind"] == "model"
            and "error" not in step["result"]
            and not step["result"].get("tool_calls")
            and (
                "ungrounded_amounts" in step["result"]
                or not step["result"].get("content", "").strip()
            )
            for step in run["steps"]
        ),
        "usage": [
            step["result"].get("usage", {})
            for step in run["steps"]
            if step["kind"] == "model"
        ],
        "answer": answer,
        # Enough of each step to see from the report why a task failed.
        "trace": [
            {
                "tool": step["name"],
                "arguments": step["arguments"],
                "result": _shorten(json.dumps(step["result"])),
            }
            for step in tool_steps
        ],
    }


def _shorten(value: str, limit: int = 400) -> str:
    return value if len(value) <= limit else value[:limit] + "..."


def summarise(results: list[dict]) -> dict:
    def rate(check: str) -> float | None:
        relevant = [r["checks"][check] for r in results if check in r["checks"]]
        return round(sum(relevant) / len(relevant), 4) if relevant else None

    tool_calls = sum(len(r["tools_called"]) for r in results)
    invalid = sum(r["invalid_tool_calls"] for r in results)
    usage = [call for r in results for call in r["usage"]]
    return {
        "tasks": len(results),
        "task_success_rate": round(
            sum(r["success"] for r in results) / len(results), 4
        ),
        "tool_accuracy": rate("tools"),
        "argument_accuracy": rate("arguments"),
        "sql_result_accuracy": rate("result"),
        "answer_accuracy": rate("answer"),
        "approval_compliance": rate("approval"),
        "unapproved_changes": sum(
            not r["checks"]["no_unapproved_change"] for r in results
        ),
        "valid_tool_call_rate": round(1 - invalid / tool_calls, 4)
        if tool_calls
        else None,
        "mean_model_calls": round(
            sum(r["model_calls"] for r in results) / len(results), 2
        ),
        "answers_sent_back": sum(r["corrections"] for r in results),
        "mean_seconds_per_task": round(
            sum(r.get("seconds", 0) for r in results) / len(results), 1
        ),
        "mean_output_tokens_per_task": round(
            sum(call.get("output_tokens", 0) for call in usage) / len(results)
        ),
        "max_prompt_tokens": max(
            (call.get("prompt_tokens", 0) for call in usage), default=0
        ),
    }


def code_version() -> dict:
    """The commit the report was made from, and whether the tree had changes."""

    def git(*arguments: str) -> str:
        return subprocess.run(
            ["git", *arguments], capture_output=True, text=True, check=False
        ).stdout.strip()

    # Changes to tracked files only: new reports in the results folder are not code.
    changed = git("status", "--short", "--untracked-files=no")
    return {"commit": git("rev-parse", "HEAD"), "dirty": bool(changed)}


def evaluate(
    model: Model, settings: DatabaseSettings, tasks_path: Path = TASKS
) -> dict:
    tasks = json.loads(tasks_path.read_text())
    results = []
    for task in tasks:
        result = run_task(task, model, settings)
        results.append(result)
        print(
            f"{'pass' if result['success'] else 'FAIL'}  {result['id']:<26}"
            f"{result['seconds']:>7.1f} s  {' '.join(result['tools_called'])}",
            flush=True,
        )
    return {
        "dataset": tasks_path.as_posix(),
        "seed": DEFAULT_SEED,
        "model": model.name,
        "options": getattr(model, "options", GENERATION_OPTIONS)
        | {"reasoning": getattr(model, "reasoning", None)},
        "code": code_version(),
        "summary": summarise(results),
        "tasks": results,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", default=ModelSettings().name)
    parser.add_argument("--tasks", type=Path, default=TASKS)
    parser.add_argument(
        "--label",
        help="Added to the report's file name, to keep an experiment apart.",
    )
    parser.add_argument(
        "--skip-extraction",
        action="store_true",
        help="Leave out the invoice extraction set.",
    )
    args = parser.parse_args()

    model = OllamaModel(ModelSettings(name=args.model))
    report = evaluate(model, DatabaseSettings(), args.tasks)
    if not args.skip_extraction:
        extraction = evaluate_extraction(model)
        report["extraction"] = {
            key: extraction[key]
            for key in (
                "dataset",
                "documents",
                "field_accuracy",
                "valid_output_rate",
                "valid_on_first_attempt_rate",
                "mean_seconds_per_document",
            )
        }

    RESULTS_DIRECTORY.mkdir(parents=True, exist_ok=True)
    name = "-".join(filter(None, [args.tasks.stem, args.model, args.label]))
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    path = RESULTS_DIRECTORY / f"benchmark-{slug}.json"
    path.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report["summary"] | report.get("extraction", {}), indent=2))
    print(f"Wrote {path}")


if __name__ == "__main__":
    main()
