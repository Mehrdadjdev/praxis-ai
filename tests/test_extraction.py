import copy
import json

import pytest
from sqlalchemy import text

from praxis_ai.documents import SET_DIRECTORY, render_text
from praxis_ai.extraction import MAX_ATTEMPTS, ExtractionFailed, extract, intake
from praxis_ai.extraction_eval import evaluate
from praxis_ai.llm import ScriptedModel
from praxis_ai.seed import generate, load

EXPECTED = json.loads((SET_DIRECTORY / "expected.json").read_text())
NAME = "invoice-001.txt"
DOCUMENT = (SET_DIRECTORY / NAME).read_text()
CORRECT = EXPECTED[NAME]


def changed(**fields) -> dict:
    return {**copy.deepcopy(CORRECT), **fields}


def stored_extractions(engines) -> int:
    with engines["owner"].connect() as connection:
        return connection.scalar(text("SELECT count(*) FROM invoice_extractions"))


def test_valid_output_is_accepted_with_the_location_of_each_field():
    model = ScriptedModel([CORRECT])

    extraction = extract(model, DOCUMENT)

    assert extraction.attempts == 1
    assert json.loads(extraction.invoice.model_dump_json()) == CORRECT
    rows = DOCUMENT.splitlines()
    assert extraction.locations["vendor_name"] == 1
    assert "Invoice number" in rows[extraction.locations["invoice_number"] - 1]
    assert "Total due" in rows[extraction.locations["total"] - 1]
    assert "Laptop 14 inch" in rows[extraction.locations["lines[0]"] - 1]
    assert model.calls[0]["schema"]["required"]


def test_amounts_are_stored_with_two_decimal_places():
    short = changed()
    short["lines"][0]["amount"] = "6138"
    assert CORRECT["lines"][0]["amount"] == "6138.00"

    extraction = extract(ScriptedModel([short]), DOCUMENT)

    assert json.loads(extraction.invoice.model_dump_json()) == CORRECT


def test_wrong_arithmetic_is_sent_back_with_the_reason():
    model = ScriptedModel([changed(total="1.00"), CORRECT])

    extraction = extract(model, DOCUMENT)

    assert extraction.attempts == 2
    feedback = model.calls[1]["messages"][-1]["content"]
    assert "rejected" in feedback
    assert "not the sum of lines" in feedback


@pytest.mark.parametrize(
    "fields, reason",
    [
        ({"vendor_name": "Acme Imaginary GmbH"}, "vendor_name: this value is not in"),
        ({"invoice_date": "2026-01-01"}, "invoice_date: this value is not in"),
        ({"due_date": "2020-01-01"}, "due_date is before invoice_date"),
        ({"lines": []}, "lines: List should have at least 1 item"),
    ],
)
def test_invented_or_inconsistent_values_are_rejected(fields, reason):
    model = ScriptedModel([changed(**fields)] * MAX_ATTEMPTS)

    with pytest.raises(ExtractionFailed) as failure:
        extract(model, DOCUMENT)

    assert failure.value.attempts == MAX_ATTEMPTS
    assert len(model.calls) == MAX_ATTEMPTS
    assert any(reason in error for error in failure.value.errors)


def test_text_that_is_not_json_is_rejected():
    model = ScriptedModel(["Here is the invoice you asked for."] * MAX_ATTEMPTS)

    with pytest.raises(ExtractionFailed):
        extract(model, DOCUMENT)


def test_output_failing_validation_never_reaches_the_database(engines):
    with engines["owner"].begin() as connection:
        load(connection, generate())
    model = ScriptedModel([changed(total="1.00")] * MAX_ATTEMPTS)

    with pytest.raises(ExtractionFailed):
        intake(model, NAME, DOCUMENT, readonly=engines["readonly"], app=engines["app"])

    assert stored_extractions(engines) == 0


def test_unknown_purchase_order_never_reaches_the_database(engines):
    with engines["owner"].begin() as connection:
        load(connection, generate())
    fields = changed(po_number="PO-9999")
    model = ScriptedModel([fields])

    with pytest.raises(ExtractionFailed, match="no purchase order 'PO-9999'"):
        intake(
            model,
            "forged.txt",
            render_text(fields),
            readonly=engines["readonly"],
            app=engines["app"],
        )

    assert stored_extractions(engines) == 0


def test_valid_extraction_is_stored_once_with_its_evidence(engines):
    with engines["owner"].begin() as connection:
        load(connection, generate())
    model = ScriptedModel([changed(total="1.00"), CORRECT])

    extraction_id = intake(
        model, NAME, DOCUMENT, readonly=engines["readonly"], app=engines["app"]
    )

    with engines["readonly"].connect() as connection:
        row = connection.execute(
            text("SELECT * FROM invoice_extractions WHERE id = :id"),
            {"id": extraction_id},
        ).one()
    assert stored_extractions(engines) == 1
    assert row.payload == CORRECT
    assert row.attempts == 2
    assert row.model == "scripted"
    assert row.locations["vendor_name"] == 1
    assert len(row.source_sha256) == 64


def test_benchmark_scores_fields_against_the_expected_values():
    names = sorted(EXPECTED)
    replies = [EXPECTED[name] for name in names]
    # One wrong header field in the first document, and the last document fails.
    wrong = copy.deepcopy(replies[0])
    wrong["due_date"] = wrong["invoice_date"]
    failing = [{**replies[-1], "total": "1.00"}] * MAX_ATTEMPTS
    model = ScriptedModel([wrong, *replies[1:-1], *failing])

    report = evaluate(model)

    last = EXPECTED[names[-1]]
    lost = 1 + 6 + 4 * len(last["lines"])
    assert report["documents"] == 24
    assert report["field_accuracy"] == round(1 - lost / report["fields"], 4)
    assert report["valid_output_rate"] == round(23 / 24, 4)
    assert report["field_accuracy_by_field"]["vendor_name"] == round(23 / 24, 4)
    assert [failure["document"] for failure in report["failures"]] == [names[-1]]
