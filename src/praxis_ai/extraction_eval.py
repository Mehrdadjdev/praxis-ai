"""Measure extraction field accuracy on the versioned invoice set.

    uv run python -m praxis_ai.extraction_eval --model qwen3.5:4b

Needs Ollama with the named model. Needs no database: reference checks are
tested separately, and this measures only what the model reads.
"""

import argparse
import json
import re
import time
from collections import defaultdict
from pathlib import Path

from praxis_ai.documents import SET_DIRECTORY, read_document
from praxis_ai.extraction import Extraction, ExtractionFailed, extract
from praxis_ai.llm import Model, ModelSettings, OllamaModel

RESULTS_DIRECTORY = Path("evaluation/results")
HEADER_FIELDS = (
    "vendor_name",
    "invoice_number",
    "po_number",
    "invoice_date",
    "due_date",
    "total",
)
LINE_FIELDS = ("description", "quantity", "unit_price", "amount")


def score(expected: dict, actual: dict | None) -> dict[str, list[int]]:
    """Field name to [correct, total]. A failed extraction scores zero everywhere."""
    actual = actual or {}
    result = {name: [0, 0] for name in (*HEADER_FIELDS, *LINE_FIELDS)}
    for name in HEADER_FIELDS:
        result[name][0] += actual.get(name) == expected[name]
        result[name][1] += 1
    actual_lines = actual.get("lines", [])
    for index, line in enumerate(expected["lines"]):
        got = actual_lines[index] if index < len(actual_lines) else {}
        for name in LINE_FIELDS:
            result[name][0] += got.get(name) == line[name]
            result[name][1] += 1
    return result


def evaluate(model: Model, directory: Path = SET_DIRECTORY) -> dict:
    expected = json.loads((directory / "expected.json").read_text())
    totals: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    by_format: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    attempts: list[int] = []
    seconds: list[float] = []
    failures = []

    for name, fields in sorted(expected.items()):
        document = read_document(directory / name)
        started = time.perf_counter()
        extraction: Extraction | None = None
        try:
            extraction = extract(model, document)
            attempts.append(extraction.attempts)
        except ExtractionFailed as error:
            failures.append({"document": name, "errors": error.errors})
        seconds.append(time.perf_counter() - started)

        actual = (
            json.loads(extraction.invoice.model_dump_json()) if extraction else None
        )
        for field, (correct, total) in score(fields, actual).items():
            for bucket in (totals[field], by_format[Path(name).suffix[1:]]):
                bucket[0] += correct
                bucket[1] += total

    def rate(pair: list[int]) -> float:
        return round(pair[0] / pair[1], 4)

    documents = len(expected)
    overall = [sum(pair[i] for pair in totals.values()) for i in (0, 1)]
    return {
        "dataset": directory.as_posix(),
        "model": model.name,
        "documents": documents,
        "fields": overall[1],
        "field_accuracy": rate(overall),
        "field_accuracy_by_field": {name: rate(pair) for name, pair in totals.items()},
        "field_accuracy_by_format": {
            name: rate(pair) for name, pair in sorted(by_format.items())
        },
        "valid_output_rate": round(len(attempts) / documents, 4),
        "valid_on_first_attempt_rate": round(attempts.count(1) / documents, 4),
        "mean_seconds_per_document": round(sum(seconds) / documents, 2),
        "failures": failures,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", default=ModelSettings().name)
    args = parser.parse_args()

    report = evaluate(OllamaModel(ModelSettings(name=args.model)))
    RESULTS_DIRECTORY.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "-", args.model.lower()).strip("-")
    path = RESULTS_DIRECTORY / f"extraction-v1-{slug}.json"
    path.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: v for k, v in report.items() if k != "failures"}, indent=2))
    print(f"{len(report['failures'])} failed documents. Wrote {path}")


if __name__ == "__main__":
    main()
