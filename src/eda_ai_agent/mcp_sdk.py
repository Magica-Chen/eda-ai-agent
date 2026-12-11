"""Official MCP Python SDK v2 stdio transport for the shared command service."""

import asyncio

from . import __version__
from .errors import EdaError
from .mcp_server import INSTRUCTIONS, Tools, tool_result


def serve(service):
    try:
        import mcp_types as types
        from mcp.server import Server
        from mcp.server.stdio import stdio_server
    except ImportError as exc:
        raise EdaError("DEPENDENCY_MISSING", 'Install the optional extra: pip install ".[mcp-sdk]"') from exc

    tools = Tools(service)

    async def list_tools(ctx, params):
        return types.ListToolsResult(tools=[types.Tool.model_validate(tool) for tool in tools.list()])

    async def call_tool(ctx, params):
        data = await asyncio.to_thread(tools.call, params.name, params.arguments or {})
        return types.CallToolResult.model_validate(tool_result(data))

    server = Server("eda-ai-agent", version=__version__, instructions=INSTRUCTIONS,
                    on_list_tools=list_tools, on_call_tool=call_tool)

    async def run():
        async with stdio_server() as (reader, writer):
            await server.run(reader, writer, server.create_initialization_options())

    asyncio.run(run())
