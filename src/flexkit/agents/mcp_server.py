"""
mcp_server — serve SimpleService actions over MCP stdio (extra: flex-templates[mcp]).

Trust model: in-process and trusted, same as flexkit.agents.tools. Only the
services passed to serve_mcp are exposed; no JWT, no caller identity. Never
pass vault handles. Thin loop over to_tool_specs / call_tool — no own logic.
"""
from __future__ import annotations

from flexkit.agents.tools import call_tool, to_tool_specs
from flexkit.core.interfaces import SimpleService


def _build_server(services: dict[str, SimpleService]):
    try:
        import mcp.types as types
        from mcp.server import Server
    except ImportError as exc:
        raise ImportError(
            "serve_mcp needs the 'mcp' package: pip install flex-templates[mcp]"
        ) from exc

    specs = [spec for name, svc in services.items() for spec in to_tool_specs(svc, name)]
    server = Server("flexkit")

    @server.list_tools()
    async def _list_tools():
        return [
            types.Tool(name=s["name"], description=s["description"], inputSchema=s["input_schema"])
            for s in specs
        ]

    @server.call_tool()
    async def _call_tool(name: str, arguments: dict | None):
        result = call_tool(services, name, arguments or {})
        return [types.TextContent(type="text", text=result.model_dump_json())]

    return server


def serve_mcp(services: dict[str, SimpleService]) -> None:
    """Run an MCP stdio server exposing the given services' actions as tools."""
    server = _build_server(services)
    import anyio
    from mcp.server.stdio import stdio_server

    async def _run():
        async with stdio_server() as (read, write):
            await server.run(read, write, server.create_initialization_options())

    anyio.run(_run)
