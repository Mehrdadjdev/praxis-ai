from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field

from praxis_ai.agent import Agent, open_agent
from praxis_ai.llm import OllamaModel
from praxis_ai.reports import ReportKind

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
