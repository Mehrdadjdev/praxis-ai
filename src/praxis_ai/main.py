from collections.abc import AsyncIterator
from contextlib import ExitStack, asynccontextmanager
from threading import Lock
from typing import Annotated, Literal

from fastapi import BackgroundTasks, Depends, FastAPI, Form, HTTPException, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, Field

from praxis_ai import approvals
from praxis_ai.agent import Agent, open_agent
from praxis_ai.approvals import ApprovalError, Decision
from praxis_ai.llm import OllamaModel
from praxis_ai.reports import ReportKind
from praxis_ai.review import render_review, render_run

# The agent and its connection pools are opened once, on first use, and shared
# by every request. They are closed when the application stops.
_resources = ExitStack()
_agent: Agent | None = None
_agent_lock = Lock()


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    global _agent
    try:
        yield
    finally:
        with _agent_lock:
            _agent = None
            _resources.close()


app = FastAPI(
    title="Praxis AI",
    description="Accounts-payable operations agent",
    version="0.1.0",
    lifespan=lifespan,
)


def get_agent() -> Agent:
    """The process-wide agent on the configured local model. Tests replace this."""
    global _agent
    with _agent_lock:
        if _agent is None:
            _agent = _resources.enter_context(open_agent(OllamaModel()))
        return _agent


AgentDependency = Annotated[Agent, Depends(get_agent)]


class Task(BaseModel):
    task: str = Field(min_length=3, max_length=2000)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "praxis-ai"}


@app.post("/runs", status_code=201)
def start_run(
    task: Task,
    agent: AgentDependency,
    background: BackgroundTasks,
    response: Response,
    wait: bool = True,
) -> dict:
    """Give the agent a task.

    By default the reply comes when the run has finished or stopped for an
    approval. With `wait=false` the reply comes at once, with status 202, and
    the run goes on in the background: read it with GET /runs/{id}.
    """
    if wait:
        return agent.start(task.task)
    run_id = agent.create(task.task)
    background.add_task(agent.execute, run_id)
    response.status_code = 202
    return agent.get_run(run_id)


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


@app.post("/review/runs")
def review_start(
    agent: AgentDependency,
    background: BackgroundTasks,
    task: Annotated[str, Form(min_length=3, max_length=2000)],
) -> RedirectResponse:
    """The task form on the review screen. The run page shows it progressing."""
    run_id = agent.create(task)
    background.add_task(agent.execute, run_id)
    return RedirectResponse(f"/review/runs/{run_id}", status_code=303)


@app.post("/review/approvals/{approval_id}")
def review_decision(
    approval_id: int,
    agent: AgentDependency,
    background: BackgroundTasks,
    decision: Annotated[Literal["approve", "reject"], Form()],
    reviewer: Annotated[str, Form(min_length=1, max_length=100)],
    reason: Annotated[str, Form(max_length=500)] = "",
) -> RedirectResponse:
    """The form on the review screen. The decision is stored before the reply.
    The run then continues in the background and its page shows the outcome."""
    try:
        approval = approvals.decide(
            agent.app,
            approval_id,
            Decision(decision=decision, reviewer=reviewer, reason=reason or None),
        )
    except LookupError as error:
        raise HTTPException(404, str(error)) from error
    except ApprovalError as error:
        raise HTTPException(409, str(error)) from error
    background.add_task(agent.resume, approval["run_id"])
    return RedirectResponse(f"/review/runs/{approval['run_id']}", status_code=303)
