"""Real stdio round trip against serve_mcp (skipped without the mcp extra)."""
import sys
import textwrap

import anyio
import pytest

pytest.importorskip("mcp")
from mcp import ClientSession, StdioServerParameters  # noqa: E402
from mcp.client.stdio import stdio_client  # noqa: E402

SERVER = textwrap.dedent('''
    from flexkit.core.interfaces import SimpleService
    from flexkit.agents.mcp_server import serve_mcp

    class Echo(SimpleService):
        def shout(self, data: dict) -> dict:
            """Uppercase text."""
            return {"out": data["text"].upper()}

    serve_mcp({"echo": Echo()})
''')


def test_list_and_call_over_stdio(tmp_path):
    script = tmp_path / "srv.py"
    script.write_text(SERVER)
    params = StdioServerParameters(command=sys.executable, args=[str(script)])

    async def run():
        async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
            await s.initialize()
            tools = (await s.list_tools()).tools
            res = await s.call_tool(tools[0].name, {"text": "hi"})
            return [t.name for t in tools], res.content[0].text

    names, text = anyio.run(run)
    assert names == ["echo__shout"]
    assert '"out":"HI"' in text
