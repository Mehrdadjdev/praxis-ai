import os
import sys

import anyio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from praxis_ai.seed import generate, load
from praxis_ai.tools import TOOLS

CALLS = {
    "run_sql": {"query": "SELECT count(*) AS vendors FROM vendors"},
    "get_invoice": {"invoice_id": 1},
    "get_purchase_order": {"po_number": "PO-0001"},
    "three_way_match": {"invoice_id": 2},
    "build_report": {"kind": "exceptions"},
    "draft_payment_approval": {"invoice_id": 5},
    "draft_invoice_hold": {"invoice_id": 2, "reason": "Price differs from order"},
    "draft_vendor_status_change": {
        "vendor_id": 1,
        "status": "on_hold",
        "reason": "Under review",
    },
}


def test_mcp_client_lists_the_tools_and_calls_each_one(engines, database):
    """A real client and server, talking over standard input and output."""
    with engines["owner"].begin() as connection:
        load(connection, generate())
    server = StdioServerParameters(
        command=sys.executable,
        args=["-m", "praxis_ai.mcp_server"],
        env={**os.environ, "POSTGRES_DB": database},
    )

    async def session() -> dict:
        async with (
            stdio_client(server) as (reader, writer),
            ClientSession(reader, writer) as client,
        ):
            await client.initialize()
            tools = (await client.list_tools()).tools
            results = {
                name: await client.call_tool(name, arguments)
                for name, arguments in CALLS.items()
            }
            refused = await client.call_tool(
                "run_sql", {"query": "DELETE FROM payments"}
            )
            return {"tools": tools, "results": results, "refused": refused}

    outcome = anyio.run(session)

    assert [tool.name for tool in outcome["tools"]] == [tool.name for tool in TOOLS]
    assert set(CALLS) == {tool.name for tool in TOOLS}
    for tool in outcome["tools"]:
        assert tool.annotations.readOnlyHint
        assert tool.inputSchema["additionalProperties"] is False
    for name, result in outcome["results"].items():
        assert not result.isError, (name, result.content)
    results = outcome["results"]
    assert results["run_sql"].structuredContent["rows"] == [[12]]
    assert results["three_way_match"].structuredContent["matched"] is False
    assert (
        results["draft_payment_approval"].structuredContent["draft"]["invoice_id"] == 5
    )
    assert outcome["refused"].isError
    assert "read-only SELECT" in outcome["refused"].content[0].text
