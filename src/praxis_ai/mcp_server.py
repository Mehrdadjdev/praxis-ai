"""Serve the tools over MCP on standard input and output.

uv run python -m praxis_ai.mcp_server
"""

import asyncio
from functools import cache

from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server

from praxis_ai.db import DatabaseSettings, create_database_engine
from praxis_ai.tools import Toolbox

server = Server("praxis-ai")


@cache
def get_toolbox() -> Toolbox:
    return Toolbox(create_database_engine(DatabaseSettings(), role="readonly"))


@server.list_tools()
async def list_tools() -> list[types.Tool]:
    return [
        types.Tool(
            name=spec["function"]["name"],
            description=spec["function"]["description"],
            inputSchema=spec["function"]["parameters"],
            annotations=types.ToolAnnotations(
                readOnlyHint=True, destructiveHint=False, openWorldHint=False
            ),
        )
        for spec in get_toolbox().specs()
    ]


@server.call_tool()
async def call_tool(name: str, arguments: dict) -> dict:
    result = await asyncio.to_thread(get_toolbox().call, name, arguments)
    if "error" in result:
        # The SDK turns an exception into a tool result marked as an error.
        raise ValueError(result["error"])
    return result


async def main() -> None:
    async with stdio_server() as (reader, writer):
        await server.run(reader, writer, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
