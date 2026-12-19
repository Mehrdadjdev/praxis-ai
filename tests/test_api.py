import pytest
from fastapi.testclient import TestClient

from praxis_ai.main import app, get_agent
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
