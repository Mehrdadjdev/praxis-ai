import json

from praxis_ai.documents import SET_DIRECTORY, SET_SIZE, build_set, read_document


def test_committed_invoice_set_matches_the_generator():
    files = build_set()

    assert len(files) == 2 * SET_SIZE + 1
    for name, content in files.items():
        if not name.endswith(".pdf"):
            assert (SET_DIRECTORY / name).read_bytes() == content, name


def test_pdf_and_text_versions_say_the_same():
    def words(text: str) -> list[list[str]]:
        return [row.split() for row in text.splitlines() if row.strip()]

    for pdf in sorted(SET_DIRECTORY.glob("*.pdf")):
        assert words(read_document(pdf)) == words(pdf.with_suffix(".txt").read_text())


def test_expected_totals_add_up():
    expected = json.loads((SET_DIRECTORY / "expected.json").read_text())

    assert len(expected) == 2 * SET_SIZE
    for fields in expected.values():
        cents = sum(round(float(line["amount"]) * 100) for line in fields["lines"])
        assert cents == round(float(fields["total"]) * 100)
