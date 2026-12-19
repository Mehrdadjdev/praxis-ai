from collections.abc import Iterator
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Form, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, Field

from praxis_ai import approvals
from praxis_ai.agent import Agent, open_agent
from praxis_ai.approvals import ApprovalError, Decision
from praxis_ai.llm import OllamaModel
from praxis_ai.reports import ReportKind
from praxis_ai.review import render_review, render_run

app = FastAPI(
    title="Praxis AI",
    description="Accounts-payable operations agent",
    version="0.1.0",
)


def get_agent() -> Iterator[Agent]:
    """One agent per request, on the configured local model. Tests replace this."""
    with open_agent(OllamaModel()) as agent:
        yield agent


AgentDependency = Annotated[Agent, Depends(get_agent)]


class Task(BaseModel):
    task: str = Field(min_length=3, max_length=2000)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "praxis-ai"}


@app.post("/runs", status_code=201)
def start_run(task: Task, agent: AgentDependency) -> dict:
    """Give the agent a task and wait for it to finish or stop."""
    return agent.start(task.task)


@app.get("/runs/{run_id}")
def get_run(run_id: str, agent: AgentDependency) -> dict:
    """A run with every step it took."""
    run = agent.get_run(run_id)
    if run is None:
        raise HTTPException(404, "No such run.")
    return run


@app.get("/reports/{kind}")
def get_report(kind: ReportKind, agent: AgentDependency) -> dict:
    """A report in which every figure carries the query that produced it."""
    return agent.toolbox.call("build_report", {"kind": kind})


@app.get("/approvals")
def list_approvals(
    agent: AgentDependency,
    status: Literal["pending", "approved", "rejected"] | None = None,
) -> list[dict]:
    """Proposed actions, optionally only those waiting for a decision."""
    with agent.app.connect() as connection:
        return approvals.list_approvals(connection, status)


@app.post("/approvals/{approval_id}/decision")
def decide(approval_id: int, decision: Decision, agent: AgentDependency) -> dict:
    """Approve, reject or edit a proposed action, then continue its run."""
    try:
        return agent.decide(approval_id, decision)
    except LookupError as error:
        raise HTTPException(404, str(error)) from error
    except ApprovalError as error:
        raise HTTPException(409, str(error)) from error


# --- Review screen -----------------------------------------------------------------


@app.get("/review", response_class=HTMLResponse)
def review(agent: AgentDependency) -> str:
    """Pending approvals, each with the trace of the run that proposed it."""
    with agent.app.connect() as connection:
        pending = approvals.list_approvals(connection, "pending")
    return render_review(
        [(approval, agent.get_run(approval["run_id"])) for approval in pending],
        agent.list_runs(),
    )


@app.get("/review/runs/{run_id}", response_class=HTMLResponse)
def review_run(run_id: str, agent: AgentDependency) -> str:
    run = agent.get_run(run_id)
    if run is None:
        raise HTTPException(404, "No such run.")
    return render_run(run)


@app.post("/review/approvals/{approval_id}")
def review_decision(
    approval_id: int,
    agent: AgentDependency,
    decision: Annotated[Literal["approve", "reject"], Form()],
    reviewer: Annotated[str, Form(min_length=1, max_length=100)],
    reason: Annotated[str, Form(max_length=500)] = "",
) -> RedirectResponse:
    """The form on the review screen. Decides, resumes the run and shows it."""
    run = decide(
        approval_id,
        Decision(decision=decision, reviewer=reviewer, reason=reason or None),
        agent,
    )
    return RedirectResponse(f"/review/runs/{run['id']}", status_code=303)
