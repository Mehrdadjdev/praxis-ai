r"""The agent: a loop in which the model asks for tools until it can answer.

    model -> tools -> model -> ... -> answer
               \-> approval (pauses for a person) -> model

When a tool drafts an action, the run stores it as a pending approval and
pauses. It continues after a person has decided, in this process or another.

LangGraph runs the loop and saves the state to PostgreSQL after every node.
Each model reply and each tool call is also written to run_steps as it happens,
so a reviewer can replay a run, including one that failed or was stopped.

    uv run python -m praxis_ai.agent "Which invoices are overdue?"
"""

import argparse
import json
import operator
import re
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, TypedDict

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from sqlalchemy import Engine, func, insert, select, update
from sqlalchemy.dialects.postgresql import insert as upsert

from praxis_ai import approvals
from praxis_ai.approvals import ApprovalError, Decision
from praxis_ai.db import DatabaseSettings, connection_string, create_database_engine
from praxis_ai.llm import Model, ModelError, ModelSettings, OllamaModel
from praxis_ai.models import Run, RunStep
from praxis_ai.seed import AS_OF
from praxis_ai.tools import MORE_THAN_ONE, Toolbox

# Enough for a task of several steps with a few corrections. A fast model makes
# each call in seconds, so the budget guards against loops more than against cost.
MAX_MODEL_CALLS = 12
# How often one run sends an answer back to the model to be put right.
MAX_CORRECTIONS = 2
# How often a failing call may be sent again unchanged before the tools are taken away.
MAX_REPEATS = 2
# How much of a model's reasoning a step keeps.
REASONING_KEPT = 2000

SYSTEM_PROMPT = f"""\
You are an accounts-payable assistant for Northgate Trading Ltd.
Today is {AS_OF.isoformat()}.

An invoice is unpaid while its status is not 'paid'. It is overdue when it is
unpaid and its due_date is before today.

Work in steps. Call a tool, read its result, then decide the next step.
- Use the tools for every fact. Never guess a number, a name or an id.
- Do not calculate yourself. For a sum, an average, a count, a difference or
  the days between two dates, use run_sql.
- "Invoice 30" means the invoice with id 30. An invoice number such as
  INV-08-0005 is not an id: pass the number itself to a tool.
- Name a vendor by its name, not by its id. Join vendors to get the name.
- To find invoices, vendors or totals, use run_sql. For one invoice or one
  purchase order, use get_invoice or get_purchase_order.
- Before proposing a payment, check the invoice with three_way_match.
- You cannot change data. To pay, hold or change a vendor, call a draft tool.
  A person decides whether the drafted action runs.
- An action is proposed only by calling its draft tool. Writing "I propose" in
  your answer proposes nothing.
- If a tool returns an error, read it, correct the call and try again.
- When you have what you need, answer without a tool call: one or two plain
  sentences, or the list that was asked for, and nothing else.
"""


# A figure as a model writes it: 594, 29.7, 34006.80 or 34,006.80. Not part of a
# date, an invoice number or a word.
FIGURE = re.compile(r"(?<![\w.,-])(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?![\w-]|[.,]\d)")
NUMBER = re.compile(r"\d+(?:\.\d+)?")
# How a message that sends an answer back to the model starts.
CHECK = "[Check]"
# A reply that says what the model is about to do, and does not do it. "Let me
# know" and "I'll wait for instructions" close an answer and announce nothing.
PROMISE = re.compile(
    r"\b(let me(?! know)|"
    r"(?:i will|i'll)(?! (?:not|leave|wait|await|stop|keep|be|remain|stand)\b)|"
    r"i am going to|i'm going to|"
    r"(?:we|i|you) (?:would )?need to (?:run|check|find|look|query))\b",
    re.IGNORECASE,
)
SENTENCE_END = re.compile(r"(?<=[.!?])\s+|\n+")
# A reply that claims to propose an action. Only a draft tool proposes one.
PROPOSAL = re.compile(
    r"\bi(?: am|'m)? (?:propos\w+|recommend\w*|suggest\w*) "
    r"(?:to )?(?:hold|pay|block|put)\w*",
    re.IGNORECASE,
)


def ungrounded_numbers(answer: str, messages: list[dict]) -> list[str]:
    """Figures in the answer that the model was not given and so worked out itself.

    A small model miscopies a figure, or adds, averages and subtracts in its
    head and gets it wrong. Code checks instead of trusting it: a figure counts
    as given when a tool result or the task holds a number that equals it once
    rounded to the same number of decimals.

    Checked are figures with a decimal point and whole numbers from 10 up.
    Smaller ones are counts a reader can check against the rows, and asking
    for each of them again would cost more than it catches.
    """
    given = {Decimal(part) for part in NUMBER.findall(AS_OF.isoformat())}
    for message in messages:
        # A check message quotes the figures it rejects. They ground nothing.
        from_outside = message["role"] in ("tool", "user")
        if from_outside and not message["content"].startswith(CHECK):
            for number in NUMBER.findall(message["content"].replace(",", "")):
                given.add(Decimal(number))
    missing = set()
    for match in FIGURE.finditer(answer):
        figure = match[0].replace(",", "")
        _, _, decimals = figure.partition(".")
        if not decimals and (int(figure) < 10 or answer[match.end() :][:1] == "%"):
            continue
        step = Decimal(1).scaleb(-len(decimals))
        value = Decimal(figure)
        if not any(number.quantize(step, ROUND_HALF_UP) == value for number in given):
            missing.add(figure)
    return sorted(missing)


# Arguments that carry an id, and what the id names.
ID_ARGUMENTS = {"invoice_id": "Invoice", "vendor_id": "Vendor"}
INVOICE_NUMBER = re.compile(r"INV-\d{2}-\d{4}", re.IGNORECASE)


NOT_GIVEN = "is in neither the task nor a tool result."
WHOLE_NUMBER = re.compile(r"[0-9]+")
# How many rows came back is a number in every query result and is no id.
ROW_COUNT = re.compile(r'"row_count": \d+')


def _gives_ids(message: dict) -> bool:
    """Whether ids in this message are ids the model was given.

    An error can repeat the model's own guess: a refusal names the id it
    refuses, and a database error quotes the query. Only the error that lists
    the invoices or vendors a reference fits hands out ids.
    """
    content = message["content"]
    if message["role"] == "user":
        return not content.startswith(CHECK)
    if message["role"] != "tool":
        return False
    return not content.startswith('{"error"') or MORE_THAN_ONE in content


def guessed_id(arguments: dict, messages: list[dict]) -> str | None:
    """Why a call is refused, when it carries an id the model was never given.

    An id must stand in the task or in a tool result. A model that is asked
    about INV-11-0002 and calls a tool with invoice id 11 has made the id up
    from the number, and would act on another invoice.
    """
    given = " ".join(ROW_COUNT.sub("", m["content"]) for m in messages if _gives_ids(m))
    asked = " ".join(m["content"] for m in messages if m["role"] == "user")
    for key, kind in ID_ARGUMENTS.items():
        value = arguments.get(key)
        if isinstance(value, float) and value.is_integer():
            # 11.0 is accepted as invoice 11 further on, so it is checked as 11.
            value = int(value)
        if isinstance(value, bool) or not WHOLE_NUMBER.fullmatch(str(value).strip()):
            continue
        # The id as a number of its own: not inside 34006.80, 2026-10-24 or INV-11.
        if re.search(rf"(?<![\w.-]){int(value)}(?![\w-]|\.\d)", given):
            continue
        refusal = f"{kind} id {value} {NOT_GIVEN}"
        numbers = INVOICE_NUMBER.findall(asked)
        if key == "invoice_id" and numbers:
            return (
                f"{refusal} An invoice number is not an id. To work on "
                f'{numbers[0]}, pass "{numbers[0]}" as invoice_id.'
            )
        if key == "invoice_id":
            return f"{refusal} Find the invoice with run_sql first."
        return (
            f"{refusal} Pass the vendor's name as vendor_id, or find the id "
            "with run_sql first."
        )
    return None


class State(TypedDict):
    run_id: str
    messages: Annotated[list[dict], operator.add]
    # The number of the last step written to run_steps.
    step: int
    model_calls: int
    status: str
    answer: str | None
    # The approval the run is waiting for, if any.
    approval_id: int | None
    # How many answers have been sent back to the model to be put right.
    corrections: int
    # Tool calls that returned an error, to notice one that is sent again.
    failed_calls: Annotated[list[str], operator.add]
    # How often the last failing call had been sent before. The model is then
    # asked for a different reply than the one it keeps giving.
    repeats: int
    # Set when the model keeps sending one failing call. It then gets no tools.
    stuck: bool


class Agent:
    def __init__(
        self,
        model: Model,
        toolbox: Toolbox,
        app: Engine,
        checkpointer: BaseCheckpointSaver,
        max_model_calls: int = MAX_MODEL_CALLS,
    ):
        self.model = model
        self.toolbox = toolbox
        self.app = app
        self.max_model_calls = max_model_calls
        self.graph = self._build().compile(checkpointer=checkpointer)

    # --- Graph ---------------------------------------------------------------

    def _build(self) -> StateGraph:
        graph = StateGraph(State)
        graph.add_node("model", self._call_model)
        graph.add_node("tools", self._run_tools)
        graph.add_node("approval", self._await_approval)
        graph.add_edge(START, "model")
        graph.add_conditional_edges("model", self._after_model, ["tools", "model", END])
        graph.add_conditional_edges("tools", self._after_tools, ["approval", "model"])
        graph.add_edge("approval", "model")
        return graph

    def _call_model(self, state: State) -> dict:
        if state["model_calls"] >= self.max_model_calls:
            # Our own counter, so the run ends with a recorded status, not an error.
            # An answer that was sent back and never replaced is better than none:
            # its step carries the reason it was sent back.
            return {
                "status": "budget_exhausted",
                "answer": _last_answer(state["messages"]),
            }
        started = time.perf_counter()
        try:
            reply = self.model.chat(
                state["messages"],
                # A stuck model must answer: it has no tool left to repeat.
                tools=None if state.get("stuck") else self.toolbox.specs(),
                careful=_went_wrong(state["messages"]),
                vary=state.get("repeats", 0),
            )
        except ModelError as error:
            self._record(
                state, state["step"] + 1, "model", result={"error": str(error)}
            )
            return {"status": "failed", "step": state["step"] + 1}

        calls = [
            {
                "name": call["function"]["name"],
                "arguments": _as_dict(call["function"].get("arguments")),
            }
            for call in reply.get("tool_calls") or []
        ]
        content = reply.get("content") or ""
        # A small model sometimes writes its tool call into the text.
        calls = calls or _calls_in_text(content, set(self.toolbox.tools))
        if state.get("stuck"):
            calls = []
        number = state["step"] + 1
        usage = {"seconds": round(time.perf_counter() - started, 2)} | (
            reply.get("usage") or {}
        )
        result = {"content": content, "tool_calls": calls, "usage": usage}
        if reply.get("thinking"):
            # What the model reasoned, for the reader of the trace only. It is
            # not sent back to the model.
            result["reasoning"] = reply["thinking"][:REASONING_KEPT]
        changes = {
            "messages": [
                {
                    "role": "assistant",
                    "content": content,
                    "tool_calls": [{"function": call} for call in calls],
                }
            ],
            "step": number,
            "model_calls": state["model_calls"] + 1,
        }
        if calls:
            self._record(state, number, "model", result=result)
            return changes

        # An answer is checked before it is used.
        problem = None
        ungrounded = ungrounded_numbers(content, state["messages"])
        if ungrounded:
            result["ungrounded_numbers"] = ungrounded
        if not content.strip():
            problem = "Your reply was empty. Call a tool, or answer the question."
            # The same context would give the same empty reply again.
            changes["repeats"] = state.get("repeats", 0) + 1
        elif announces_a_step(content) and not state.get("stuck"):
            problem = (
                "You said what you would do next but called no tool. Do it now "
                "with a tool call. If nothing is left to do, give your final "
                "answer without announcing a next step."
            )
        elif PROPOSAL.search(content) and not _has_drafted(state["messages"]):
            problem = (
                "Nothing has been proposed. An action is proposed only by calling "
                "its draft tool. Call the draft tool now, or answer without "
                "saying that you propose something."
            )
        elif ungrounded:
            problem = (
                f"These numbers are in no tool result: {', '.join(ungrounded)}. "
                "Do not calculate yourself. Copy numbers exactly as the tools "
                "returned them, and get a sum, an average, a difference or a "
                "number of days with run_sql. Then give your answer again."
            )
        # .get: a run paused before this key existed can still be resumed.
        corrections = state.get("corrections", 0)
        if problem and corrections < MAX_CORRECTIONS:
            # The trace shows that this reply went back, and why.
            result["sent_back"] = problem
            changes["messages"].append(
                {"role": "user", "content": f"{CHECK} {problem}"}
            )
            changes["corrections"] = corrections + 1
        elif not content.strip():
            # No answer after being asked again is a failure, not a completed run.
            changes["status"] = "failed"
        else:
            # The answer stands. One that could not be put right keeps the
            # flagged numbers in its step for the reader.
            changes |= {"status": "completed", "answer": content}
        self._record(state, number, "model", result=result)
        return changes

    def _after_model(self, state: State) -> str:
        if state["status"] != "running":
            return END
        # After a check message the model answers again.
        return "model" if state["messages"][-1]["role"] == "user" else "tools"

    def _run_tools(self, state: State) -> dict:
        messages = []
        number = state["step"]
        approval_id = None
        failed: list[str] = []
        repeats = 0
        for call in state["messages"][-1]["tool_calls"]:
            name, arguments = call["function"]["name"], call["function"]["arguments"]
            signature = json.dumps([name, arguments], sort_keys=True)
            if approval_id is not None:
                result = {
                    "error": "Not run. An action is waiting for a person's decision."
                }
            elif name in self.toolbox.tools and (
                guess := guessed_id(arguments, state["messages"])
            ):
                result = {"error": guess}
            else:
                # A failing tool returns {"error": ...}. The model reads it and goes on.
                # The step records the arguments the tool actually ran with.
                arguments, result = self.toolbox.execute(name, arguments)
            number += 1
            if "draft" in result:
                with self.app.begin() as connection:
                    if approvals.was_rejected(
                        connection, state["run_id"], result["draft"]
                    ):
                        # A rejection stands for the rest of the run.
                        result = {
                            "error": "A reviewer already rejected this action in "
                            "this run. Do not propose it again."
                        }
                    else:
                        # Store the proposal where a reviewer can see it.
                        # Nothing runs.
                        approval_id = approvals.propose(
                            connection, state["run_id"], number, result
                        )
                        result = result | {"approval_id": approval_id}
            # A model can get stuck sending one call. Say so. The key keeps its
            # old name so that a run paused before this change still resumes.
            earlier = (state.get("failed_calls", []) + failed).count(signature)
            if "error" in result:
                if earlier:
                    result = {
                        "error": f"{result['error']} You sent exactly this call "
                        "before and it failed the same way. Change it, or answer "
                        "with what you have."
                    }
                repeats = max(repeats, earlier)
                failed.append(signature)
            elif "draft" not in result:
                # The same call with the same result again tells it nothing new.
                # After an approved action the result differs and this is skipped.
                same = json.dumps(result)
                if earlier and any(
                    m["role"] == "tool" and m["content"] in (same, _repeated(result))
                    for m in state["messages"] + messages
                ):
                    result = json.loads(_repeated(result))
                    repeats = max(repeats, earlier)
                failed.append(signature)
            self._record(state, number, "tool", name, arguments, result)
            messages.append(
                {"role": "tool", "tool_name": name, "content": json.dumps(result)}
            )
        stuck = repeats >= MAX_REPEATS
        if stuck:
            # Telling it did not help, so the loop is ended by code: the next
            # reply is made without tools and has to be an answer.
            messages.append(
                {
                    "role": "user",
                    "content": f"{CHECK} You keep sending the same call. Stop "
                    "calling tools. Answer now with what the tools have returned, "
                    "and say plainly what you could not find out.",
                }
            )
        return {
            "messages": messages,
            "step": number,
            "approval_id": approval_id,
            "failed_calls": failed,
            "repeats": repeats,
            "stuck": stuck or state.get("stuck", False),
        }

    def _after_tools(self, state: State) -> str:
        return "approval" if state["approval_id"] is not None else "model"

    def _await_approval(self, state: State) -> dict:
        # The first time, interrupt() saves the state and stops the run here.
        # When the run is resumed, this node starts again from its first line and
        # interrupt() returns instead of stopping. That is why nothing with an
        # effect comes before it.
        interrupt({"approval_id": state["approval_id"]})

        # The decision is read from the database, not from the resume value, and
        # an approved action runs once however often this line is reached.
        outcome = approvals.apply_decision(self.app, state["approval_id"])
        number = state["step"] + 1
        self._record(
            state,
            number,
            "approval",
            outcome["action"]["type"],
            outcome["action"],
            {
                key: outcome[key]
                for key in ("decision", "decided_by", "outcome", "detail")
            },
        )
        told = {
            "executed": "A reviewer approved the action and it has been carried out.",
            "not_executed": "A reviewer rejected the action. It was not carried out. "
            "Do not propose it again, and propose no other action in its place.",
            "failed": "A reviewer approved the action, but it could not be carried out.",
        }[outcome["outcome"]]
        detail = f" Detail: {outcome['detail']}" if outcome["detail"] else ""
        # Without this a model goes on checking things nobody asked about.
        then = (
            " Now tell the user the outcome. If the task also asks a question "
            "that is still open, answer it with a tool first. Otherwise call no "
            "more tools."
        )
        return {
            "messages": [
                {"role": "user", "content": f"[Reviewer decision] {told}{detail}{then}"}
            ],
            "step": number,
            "approval_id": None,
        }

    def _record(
        self,
        state: State,
        number: int,
        kind: str,
        name: str | None = None,
        arguments: dict | None = None,
        result: dict | None = None,
    ) -> None:
        """Write one step. Writing the same step twice keeps the first."""
        with self.app.begin() as connection:
            connection.execute(
                upsert(RunStep)
                .values(
                    run_id=state["run_id"],
                    number=number,
                    kind=kind,
                    name=name,
                    arguments=arguments,
                    result=result,
                )
                .on_conflict_do_nothing(index_elements=["run_id", "number"])
            )

    # --- Runs ----------------------------------------------------------------

    def start(self, task: str) -> dict:
        """Run a task until it ends or stops. Returns the stored run."""
        return self.execute(self.create(task))

    def create(self, task: str) -> str:
        """Store a new run and return its id. Nothing runs yet."""
        run_id = str(uuid.uuid4())
        with self.app.begin() as connection:
            connection.execute(
                insert(Run).values(id=run_id, task=task, model=self.model.name)
            )
        return run_id

    def execute(self, run_id: str) -> dict:
        """Work on a created run until it ends or stops for an approval."""
        run = self.get_run(run_id)
        if run is None:
            raise LookupError(f"There is no run {run_id}.")
        state: State = {
            "run_id": run_id,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": run["task"]},
            ],
            "step": 0,
            "model_calls": 0,
            "status": "running",
            "answer": None,
            "approval_id": None,
            "corrections": 0,
            "failed_calls": [],
            "repeats": 0,
            "stuck": False,
        }
        return self._advance(run_id, state)

    def decide(self, approval_id: int, decision: Decision) -> dict:
        """Record a person's decision, then continue the run that was waiting."""
        approval = approvals.decide(self.app, approval_id, decision)
        return self.resume(approval["run_id"])

    def resume(self, run_id: str) -> dict:
        """Continue a paused run whose approval has been decided.

        Safe to call again, for example after a crash between the decision and
        the resume: the action still runs once.
        """
        run = self.get_run(run_id)
        if run is None:
            raise LookupError(f"There is no run {run_id}.")
        if run["status"] != "awaiting_approval":
            return run
        if any(approval["status"] == "pending" for approval in run["approvals"]):
            raise ApprovalError(f"Run {run_id} is still waiting for a decision.")
        return self._advance(run_id, Command(resume=True))

    def _advance(self, run_id: str, graph_input: object) -> dict:
        config = {
            "configurable": {"thread_id": run_id},
            # Above anything our own budget allows, so ours always applies first.
            "recursion_limit": 4 * self.max_model_calls + 10,
        }
        try:
            state = self.graph.invoke(graph_input, config)
            # An interrupted run comes back with the interrupt in its state.
            paused = "__interrupt__" in state
            status = "awaiting_approval" if paused else state["status"]
            answer = state["answer"]
        except Exception:
            status, answer = "failed", None
            self._finish(run_id, status, answer)
            raise
        self._finish(run_id, status, answer)
        return self.get_run(run_id)

    def _finish(self, run_id: str, status: str, answer: str | None) -> None:
        ended = status not in ("running", "awaiting_approval")
        with self.app.begin() as connection:
            connection.execute(
                update(Run)
                .where(Run.id == run_id)
                .values(
                    status=status,
                    answer=answer,
                    finished_at=func.now() if ended else None,
                )
            )

    def list_runs(self, limit: int = 20) -> list[dict]:
        """The most recent runs, newest first, without their steps."""
        with self.app.connect() as connection:
            rows = connection.execute(
                select(Run.id, Run.task, Run.model, Run.status)
                .order_by(Run.created_at.desc())
                .limit(limit)
            )
            return [dict(row._mapping) for row in rows]

    def get_run(self, run_id: str) -> dict | None:
        """The run, its steps and its approvals, as stored."""
        with self.app.connect() as connection:
            run = connection.execute(select(Run).where(Run.id == run_id)).first()
            if run is None:
                return None
            steps = connection.execute(
                select(
                    RunStep.number,
                    RunStep.kind,
                    RunStep.name,
                    RunStep.arguments,
                    RunStep.result,
                )
                .where(RunStep.run_id == run_id)
                .order_by(RunStep.number)
            )
            return {
                "id": run.id,
                "task": run.task,
                "model": run.model,
                "status": run.status,
                "answer": run.answer,
                "steps": [dict(step._mapping) for step in steps],
                "approvals": approvals.list_approvals(connection, run_id=run_id),
            }


ONE_TEXT_ARGUMENT = re.compile(
    r"""\{\s*"name"\s*:\s*"(?P<name>\w+)"\s*,\s*"(?:parameters|arguments)"\s*:\s*"""
    r"""\{\s*"(?P<key>\w+)"\s*:\s*"(?P<value>.*?)"\s*\}\s*\}""",
    re.DOTALL,
)


def _calls_in_text(content: str, tools: set[str]) -> list[dict]:
    """Tool calls written as JSON inside a reply, for a tool that exists.

    The reply {"name": "run_sql", "parameters": {...}} was meant as a call. Read
    as an answer it would end the run with nothing done.
    """
    calls = []
    decoder = json.JSONDecoder()
    position = content.find("{")
    while position != -1:
        try:
            value, end = decoder.raw_decode(content, position)
        except ValueError:
            end = position + 1
            # SQL with "paid" in double quotes breaks the JSON around it.
            loose = ONE_TEXT_ARGUMENT.match(content, position)
            if loose and loose["name"] in tools:
                arguments = {loose["key"]: loose["value"]}
                calls.append({"name": loose["name"], "arguments": arguments})
                end = loose.end()
        else:
            arguments = (
                value.get("parameters", value.get("arguments"))
                if isinstance(value, dict)
                else None
            )
            if value.get("name") in tools and isinstance(arguments, dict):
                calls.append({"name": value["name"], "arguments": arguments})
        position = content.find("{", end)
    return calls


def _repeated(result: dict) -> str:
    """A tool result marked as one the model has already had."""
    note = (
        "You sent exactly this call before and got exactly this result. Use it, "
        "or answer with what you have."
    )
    return json.dumps(result | {"repeated": note})


def announces_a_step(content: str) -> bool:
    """Whether a reply ends by saying what the model is about to do.

    Only the closing sentence counts. "I'll help with that. However, no tool
    can add a vendor." opens politely and is a complete answer.
    """
    closing = SENTENCE_END.split(content.strip())[-1]
    return PROMISE.search(closing) is not None


def _has_drafted(messages: list[dict]) -> bool:
    """Whether a draft tool has returned a proposal in this run."""
    # The key, not the word: "draft" can also be text in a query result.
    return any(
        message["role"] == "tool" and "draft" in json.loads(message["content"])
        for message in messages
    )


def _last_answer(messages: list[dict]) -> str | None:
    """The model's latest reply that was an answer and not a tool call."""
    for message in reversed(messages):
        is_answer = message["role"] == "assistant" and not message.get("tool_calls")
        if is_answer and message["content"].strip():
            return message["content"]
    return None


def _went_wrong(messages: list[dict]) -> bool:
    """Whether the model's last step ended in a tool error or a rejected answer."""
    for message in reversed(messages):
        if message["role"] == "assistant":
            break
        if message["content"].startswith(('{"error"', CHECK)):
            return True
    return False


def _as_dict(arguments: object) -> dict:
    """Tool arguments as a dict. Some models send them as a JSON string."""
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except ValueError:
            return {"_unparsed": arguments}
    return arguments if isinstance(arguments, dict) else {}


@contextmanager
def open_agent(
    model: Model,
    settings: DatabaseSettings | None = None,
    database: str | None = None,
    **options,
) -> Iterator[Agent]:
    """An agent wired to PostgreSQL: read-only tools, app-role writes, checkpoints."""
    settings = settings or DatabaseSettings()
    readonly = create_database_engine(settings, "readonly", database)
    app = create_database_engine(settings, "app", database)
    # A small pool, so that runs in several threads can save state at once and
    # a dropped connection is replaced.
    pool = ConnectionPool(
        connection_string(settings, "app", database),
        min_size=1,
        max_size=4,
        open=False,
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
    )
    try:
        with pool:
            yield Agent(model, Toolbox(readonly), app, PostgresSaver(pool), **options)
    finally:
        readonly.dispose()
        app.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="Give the agent one task.")
    parser.add_argument("task")
    parser.add_argument("--model", default=ModelSettings().name)
    args = parser.parse_args()

    settings = ModelSettings(name=args.model)
    with open_agent(OllamaModel(settings)) as agent:
        run = agent.start(args.task)
    for step in run["steps"]:
        if step["kind"] == "tool":
            result = json.dumps(step["result"])
            print(
                f"{step['number']:>2} {step['name']}({json.dumps(step['arguments'])})"
            )
            print(f"     -> {result[:300]}{'...' if len(result) > 300 else ''}")
    print(f"\n{run['status']} ({run['model']}, run {run['id']})\n{run['answer']}")


if __name__ == "__main__":
    main()
