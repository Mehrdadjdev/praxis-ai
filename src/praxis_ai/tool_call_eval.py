"""Measure whether a model picks the right tool with the right arguments.

    uv run python -m praxis_ai.tool_call_eval --model qwen3.5:4b

One prompt, one model reply, no tool is run, so this needs Ollama and no
database. It checks the first tool call against evaluation/tool_calls/v1.json.
A case may accept more than one tool where two first steps are both reasonable.
"""

import argparse
import json
import re
import time
from pathlib import Path

from praxis_ai.agent import SYSTEM_PROMPT, _as_dict
from praxis_ai.llm import Model, ModelSettings, OllamaModel
from praxis_ai.tools import TOOLS, Toolbox

DATASET = Path("evaluation/tool_calls/v1.json")
RESULTS_DIRECTORY = Path("evaluation/results")


def evaluate(model: Model, dataset: Path = DATASET) -> dict:
    cases = json.loads(dataset.read_text())
    toolbox = Toolbox(readonly=None)
    schemas = {tool.name: tool.arguments for tool in TOOLS}
    valid = right_tool = right_arguments = with_arguments = 0
    seconds = []
    misses = []

    for case in cases:
        started = time.perf_counter()
        reply = model.chat(
            [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": case["prompt"]},
            ],
            tools=toolbox.specs(),
        )
        seconds.append(time.perf_counter() - started)

        calls = reply.get("tool_calls") or []
        name = calls[0]["function"]["name"] if calls else None
        arguments = _as_dict(calls[0]["function"].get("arguments")) if calls else {}
        try:
            # A valid call names a real tool and passes that tool's schema.
            schemas[name].model_validate(arguments)
            is_valid = True
        except (KeyError, ValueError):
            is_valid = False
        accepted = case["tool"] if isinstance(case["tool"], list) else [case["tool"]]
        tool_ok = is_valid and name in accepted
        expected = case["arguments"]
        arguments_ok = tool_ok and all(
            arguments.get(key) == value for key, value in (expected or {}).items()
        )

        valid += is_valid
        right_tool += tool_ok
        if expected is not None:
            with_arguments += 1
            right_arguments += arguments_ok
        if not tool_ok or (expected is not None and not arguments_ok):
            misses.append(
                {"prompt": case["prompt"], "expected": accepted, "got": name}
                | {"arguments": arguments}
            )

    return {
        "dataset": dataset.as_posix(),
        "model": model.name,
        "cases": len(cases),
        "valid_call_rate": round(valid / len(cases), 4),
        "tool_accuracy": round(right_tool / len(cases), 4),
        "argument_accuracy": round(right_arguments / with_arguments, 4),
        "mean_seconds_per_call": round(sum(seconds) / len(cases), 2),
        "misses": misses,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", default=ModelSettings().name)
    args = parser.parse_args()

    report = evaluate(OllamaModel(ModelSettings(name=args.model)))
    RESULTS_DIRECTORY.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "-", args.model.lower()).strip("-")
    path = RESULTS_DIRECTORY / f"tool-calls-v1-{slug}.json"
    path.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    print(f"Wrote {path}")


if __name__ == "__main__":
    main()
