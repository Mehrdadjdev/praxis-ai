"""The review screen: pending approvals with the trace that led to each one.

Plain HTML built on the server, with ordinary forms and no script. Everything
that came from a model, a tool or a user is escaped before it is put on a page.
"""

import json
from html import escape

STYLE = """
body { font: 15px/1.5 system-ui, sans-serif; margin: 2rem auto; max-width: 62rem;
       padding: 0 1rem; color: #1f2933; }
h1 { font-size: 1.4rem; } h2 { font-size: 1.1rem; margin-top: 2rem; }
table { border-collapse: collapse; width: 100%; margin: .5rem 0 1rem; }
th, td { border: 1px solid #d5dbe1; padding: .35rem .5rem; text-align: left;
         vertical-align: top; }
th { background: #f3f5f7; }
pre { margin: 0; white-space: pre-wrap; word-break: break-word; font-size: 12.5px; }
.card { border: 1px solid #d5dbe1; border-radius: 6px; padding: 1rem; margin: 1rem 0; }
.status { font-weight: 600; }
input[type=text] { padding: .3rem; width: 14rem; }
button { padding: .35rem .9rem; margin-right: .4rem; }
.muted { color: #66727f; }
"""


def _json(value: object) -> str:
    return f"<pre>{escape(json.dumps(value, indent=1, default=str))}</pre>"


def _page(title: str, body: str, refresh: bool = False) -> str:
    # A page about a run that is still working reloads itself. No script needed.
    reload = "<meta http-equiv='refresh' content='3'>" if refresh else ""
    return (
        f"<!doctype html><html lang='en'><head><meta charset='utf-8'>{reload}"
        f"<title>{escape(title)} · Praxis AI</title><style>{STYLE}</style></head>"
        f"<body><p><a href='/review'>Praxis AI review</a></p>{body}</body></html>"
    )


def _trace(run: dict) -> str:
    rows = []
    for step in run["steps"]:
        if step["kind"] == "model":
            usage = step["result"].get("usage") or {}
            what = "model" + (f" · {usage['seconds']} s" if "seconds" in usage else "")
            calls = step["result"].get("tool_calls") or []
            detail = (
                _json(calls) if calls else escape(step["result"].get("content", ""))
            )
            if "error" in step["result"]:
                detail = escape(step["result"]["error"])
            # What a reviewer should know about this reply: amounts no tool
            # returned, and the model's reasoning, folded away until asked for.
            notes = []
            if flagged := step["result"].get("ungrounded_numbers"):
                notes.append(
                    "<strong>Numbers in no tool result:</strong> "
                    f"{escape(', '.join(flagged))}"
                )
            if reason := step["result"].get("sent_back"):
                notes.append(f"<strong>Sent back:</strong> {escape(reason)}")
            if reasoning := step["result"].get("reasoning"):
                notes.append(
                    "<details><summary>Reasoning</summary>"
                    f"<pre>{escape(reasoning)}</pre></details>"
                )
            result = "".join(notes)
        else:
            what = f"{step['kind']}: {step['name']}"
            detail = _json(step["arguments"])
            result = _json(step["result"])
        rows.append(
            f"<tr><td>{step['number']}</td><td>{escape(what)}</td>"
            f"<td>{detail}</td><td>{result}</td></tr>"
        )
    return (
        "<table><tr><th>#</th><th>Step</th><th>Arguments or reply</th>"
        f"<th>Result</th></tr>{''.join(rows)}</table>"
    )


def _approval_card(approval: dict, run: dict) -> str:
    form = ""
    if approval["status"] == "pending":
        form = (
            f"<form method='post' action='/review/approvals/{approval['id']}'>"
            "<p><label>Reviewer <input type='text' name='reviewer' required></label> "
            "<label>Reason <input type='text' name='reason'></label></p>"
            "<button name='decision' value='approve'>Approve</button>"
            "<button name='decision' value='reject'>Reject</button></form>"
        )
    else:
        form = (
            f"<p class='muted'>Decided by {escape(approval['decided_by'] or '')}"
            f"{': ' + escape(approval['reason']) if approval['reason'] else ''}</p>"
        )
    return (
        "<div class='card'>"
        f"<h2>Approval {approval['id']} · "
        f"<span class='status'>{escape(approval['status'])}</span></h2>"
        f"<p>{escape(approval['summary'])}</p>{_json(approval['action'])}"
        f"<p class='muted'>Task: {escape(run['task'])} · model {escape(run['model'])}"
        f" · <a href='/review/runs/{escape(run['id'])}'>run {escape(run['id'][:8])}</a></p>"
        f"<h3>Trace behind this proposal</h3>{_trace(run)}{form}</div>"
    )


def render_review(pending: list[tuple[dict, dict]], runs: list[dict]) -> str:
    """The front page: each pending approval with its run, then recent runs."""
    cards = "".join(_approval_card(approval, run) for approval, run in pending)
    if not pending:
        cards = "<p class='muted'>Nothing is waiting for a decision.</p>"
    rows = "".join(
        f"<tr><td><a href='/review/runs/{escape(run['id'])}'>{escape(run['id'][:8])}</a>"
        f"</td><td>{escape(run['status'])}</td><td>{escape(run['model'])}</td>"
        f"<td>{escape(run['task'])}</td></tr>"
        for run in runs
    )
    form = (
        "<form method='post' action='/review/runs'><p><label>New task "
        "<input type='text' name='task' required minlength='3' maxlength='2000' "
        "style='width: 36rem'></label> <button>Start</button></p></form>"
    )
    return _page(
        "Review",
        f"{form}<h1>Pending approvals ({len(pending)})</h1>{cards}<h2>Recent runs</h2>"
        "<table><tr><th>Run</th><th>Status</th><th>Model</th><th>Task</th></tr>"
        f"{rows}</table>",
    )


def render_run(run: dict) -> str:
    """One run: its task, answer, every step and every approval."""
    approvals = "".join(_approval_card(approval, run) for approval in run["approvals"])
    # Working: started and not finished, or decided and not yet continued.
    working = run["status"] == "running" or (
        run["status"] == "awaiting_approval"
        and all(approval["status"] != "pending" for approval in run["approvals"])
    )
    return _page(
        f"Run {run['id'][:8]}",
        f"<h1>Run {escape(run['id'])}</h1>"
        f"<p><span class='status'>{escape(run['status'])}</span> · "
        f"model {escape(run['model'])}</p>"
        f"<p><strong>Task.</strong> {escape(run['task'])}</p>"
        f"<p><strong>Answer.</strong> {escape(run['answer'] or '')}</p>"
        f"<h2>Trace</h2>{_trace(run)}{approvals}",
        refresh=working,
    )
