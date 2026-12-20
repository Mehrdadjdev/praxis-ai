from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient

from praxis_ai import main
from praxis_ai.main import app, get_agent
from praxis_ai.review import render_run
from tests.conftest import tool_call


@pytest.fixture
def client(make_agent):
    """The API with a scripted agent. Set `client.replies` before a request."""
    client = TestClient(app)
    client.replies = []
    app.dependency_overrides[get_agent] = lambda: make_agent(client.replies)
    yield client
    app.dependency_overrides.clear()


def test_a_run_is_started_and_can_be_read_back(client):
    client.replies = [tool_call("three_way_match", invoice_id=2), "It does not match."]

    created = client.post("/runs", json={"task": "Does invoice 2 match its order?"})

    assert created.status_code == 201
    run = created.json()
    assert run["status"] == "completed"
    assert run["answer"] == "It does not match."
    assert [step["kind"] for step in run["steps"]] == ["model", "tool", "model"]
    assert client.get(f"/runs/{run['id']}").json() == run


def test_unknown_runs_and_empty_tasks_are_refused(client):
    assert client.get("/runs/not-a-run").status_code == 404
    assert client.post("/runs", json={"task": ""}).status_code == 422


def test_report_endpoint_returns_figures_with_queries(client):
    report = client.get("/reports/exceptions").json()

    assert report["kind"] == "exceptions"
    assert [figure["value"] for figure in report["figures"]] == ["4", "3", "2", "3"]
    assert all(figure["query"].startswith("SELECT") for figure in report["figures"])
    assert client.get("/reports/weather").status_code == 422


def test_an_action_is_approved_through_the_api_and_only_once(client):
    client.replies = [tool_call("draft_payment_approval", invoice_id=5)]
    run = client.post("/runs", json={"task": "Pay invoice 5."}).json()

    assert run["status"] == "awaiting_approval"
    (pending,) = client.get("/approvals", params={"status": "pending"}).json()
    assert pending["run_id"] == run["id"]
    assert pending["action"]["invoice_id"] == 5
    url = f"/approvals/{pending['id']}/decision"

    client.replies = ["Invoice 5 has been paid."]
    assert (
        client.post(url, json={"decision": "edit", "reviewer": "dana"}).status_code
        == 422
    )
    decided = client.post(url, json={"decision": "approve", "reviewer": "dana"})
    repeated = client.post(url, json={"decision": "approve", "reviewer": "dana"})

    assert decided.status_code == 200
    assert decided.json()["status"] == "completed"
    assert decided.json()["steps"][2]["result"]["outcome"] == "executed"
    assert repeated.status_code == 409
    assert client.get("/approvals", params={"status": "pending"}).json() == []
    assert len(client.get("/approvals").json()) == 1
    missing = client.post(
        "/approvals/9999/decision", json={"decision": "reject", "reviewer": "dana"}
    )
    assert missing.status_code == 404


def test_review_screen_shows_a_pending_approval_and_the_trace_behind_it(client):
    client.replies = [
        tool_call("three_way_match", invoice_id=5),
        tool_call("draft_payment_approval", invoice_id=5),
    ]
    run = client.post("/runs", json={"task": "Check invoice 5 and pay it."}).json()

    page = client.get("/review")

    assert page.status_code == 200
    assert page.headers["content-type"].startswith("text/html")
    html = page.text
    assert "Pending approvals (1)" in html
    assert "Pay 12350.00 to Hollis Furniture for invoice INV-08-0005." in html
    assert "approve_payment" in html
    assert "Check invoice 5 and pay it." in html
    # The trace: both tool calls, in order, with a result.
    assert html.index("tool: three_way_match") < html.index(
        "tool: draft_payment_approval"
    )
    assert "matched" in html
    (approval,) = run["approvals"]
    assert f"action='/review/approvals/{approval['id']}'" in html
    assert run["id"][:8] in html


def test_review_form_decides_and_shows_the_finished_run(client):
    client.replies = [tool_call("draft_payment_approval", invoice_id=5)]
    run = client.post("/runs", json={"task": "Pay invoice 5."}).json()
    url = f"/review/approvals/{run['approvals'][0]['id']}"

    client.replies = ["Invoice 5 has been paid."]
    assert client.post(url, data={"decision": "approve"}).status_code == 422
    shown = client.post(url, data={"decision": "approve", "reviewer": "dana"})

    assert shown.status_code == 200
    assert shown.url.path == f"/review/runs/{run['id']}"
    assert "completed" in shown.text
    assert "Invoice 5 has been paid." in shown.text
    assert "approval: approve_payment" in shown.text
    assert "Decided by dana" in shown.text
    assert "Nothing is waiting for a decision." in client.get("/review").text
    assert (
        client.post(url, data={"decision": "reject", "reviewer": "x"}).status_code
        == 409
    )
    assert client.get("/review/runs/unknown").status_code == 404


def test_review_screen_escapes_text_from_users_and_models(client):
    attack = "<script>alert(1)</script>"
    client.replies = [
        tool_call("draft_invoice_hold", invoice_id=2, reason=f"Because {attack}")
    ]
    client.post("/runs", json={"task": f"Hold invoice 2 {attack}"})

    html = client.get("/review").text

    assert "Pending approvals (1)" in html
    assert attack not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html


def test_a_run_can_start_in_the_background_and_be_polled(client):
    client.replies = [tool_call("three_way_match", invoice_id=2), "It does not match."]

    created = client.post(
        "/runs", params={"wait": "false"}, json={"task": "Does invoice 2 match?"}
    )

    # The reply was built before the agent took its first step.
    assert created.status_code == 202
    assert created.json()["status"] == "running"
    assert created.json()["steps"] == []
    run = client.get(f"/runs/{created.json()['id']}").json()
    assert run["status"] == "completed"
    assert run["answer"] == "It does not match."


def test_review_screen_starts_a_task_and_follows_it(client):
    client.replies = ["There are four overdue invoices."]
    assert "action='/review/runs'" in client.get("/review").text

    shown = client.post("/review/runs", data={"task": "How many are overdue?"})

    assert shown.status_code == 200
    assert shown.url.path.startswith("/review/runs/")
    assert "There are four overdue invoices." in shown.text
    assert client.post("/review/runs", data={"task": ""}).status_code == 422


def test_a_run_page_reloads_itself_only_while_the_run_is_working():
    run = {"id": "r" * 36, "task": "t", "model": "m", "answer": None, "steps": []}
    decided = {
        "id": 1,
        "status": "approved",
        "summary": "s",
        "action": {},
        "decided_by": "dana",
        "reason": None,
    }

    def reloads(status: str, approvals: list) -> bool:
        page = render_run(run | {"status": status, "approvals": approvals})
        return "http-equiv='refresh'" in page

    assert reloads("running", [])
    assert reloads("awaiting_approval", [decided])
    assert not reloads("awaiting_approval", [decided | {"status": "pending"}])
    assert not reloads("completed", [decided])
    assert not reloads("failed", [])


def test_a_run_lists_only_its_own_approvals(client):
    client.replies = [tool_call("draft_payment_approval", invoice_id=5)]
    first = client.post("/runs", json={"task": "Pay invoice 5."}).json()
    client.replies = [tool_call("draft_invoice_hold", invoice_id=2, reason="Price")]
    second = client.post("/runs", json={"task": "Hold invoice 2."}).json()

    assert [a["action"]["type"] for a in first["approvals"]] == ["approve_payment"]
    assert [a["action"]["type"] for a in second["approvals"]] == ["hold_invoice"]
    assert len(client.get("/approvals").json()) == 2


def test_the_agent_is_opened_once_and_closed_when_the_application_stops(monkeypatch):
    events = []

    @contextmanager
    def fake_open_agent(model):
        events.append("opened")
        yield object()
        events.append("closed")

    monkeypatch.setattr(main, "open_agent", fake_open_agent)
    monkeypatch.setattr(main, "OllamaModel", lambda: None)

    with TestClient(app):
        assert get_agent() is get_agent()
        assert events == ["opened"]
    assert events == ["opened", "closed"]


def test_a_run_page_shows_flagged_amounts_and_folds_the_reasoning_away():
    step = {
        "number": 1,
        "kind": "model",
        "name": None,
        "arguments": None,
        "result": {
            "content": "The balance is 777.77.",
            "tool_calls": [],
            "usage": {"seconds": 1.5},
            "ungrounded_numbers": ["777.77"],
            "reasoning": "The invoice says <b>777.77</b>.",
        },
    }
    run = {
        "id": "r" * 36,
        "task": "t",
        "model": "m",
        "status": "completed",
        "answer": "The balance is 777.77.",
        "steps": [step],
        "approvals": [],
    }

    page = render_run(run)

    assert "model · 1.5 s" in page
    assert "<strong>Numbers in no tool result:</strong> 777.77" in page
    assert "<details><summary>Reasoning</summary>" in page
    assert "&lt;b&gt;777.77&lt;/b&gt;" in page
    assert "<b>777.77</b>" not in page
