"""Agent tool adapter: expose SimpleService actions as LLM tool specs."""
import builtins
import sys

import pytest
from pydantic import BaseModel

from flexkit.agents.tools import call_tool, to_tool_specs
from flexkit.core.interfaces import SimpleService, StagingService


class _Payload(BaseModel):
    text: str


class _Echo(StagingService):
    def __init__(self):
        pass

    def echo(self, data: _Payload) -> dict:
        """Echo the input back."""
        return {"echo": data}

    def boom(self, data: dict) -> dict:
        raise RuntimeError("kaboom")

    def _secret(self, data: dict) -> dict:
        return {"leaked": True}


def test_tool_specs_shape():
    specs = {s["name"]: s for s in to_tool_specs(_Echo(), "echo_svc")}
    assert specs["echo_svc__echo"] == {
        "name": "echo_svc__echo",
        "description": "Echo the input back.",
        "input_schema": _Payload.model_json_schema(),
    }
    assert specs["echo_svc__boom"]["input_schema"] == {"type": "object"}


def test_tool_specs_rejects_double_underscore_name():
    with pytest.raises(ValueError):
        to_tool_specs(_Echo(), "bad__name")


def test_skipped_actions_not_exposed():
    names = {s["name"] for s in to_tool_specs(_Echo(), "e")}
    for hidden in ("execute", "stage", "confirm", "cancel", "_secret"):
        assert f"e__{hidden}" not in names


def test_call_tool_dispatches():
    result = call_tool({"e": _Echo()}, "e__echo", {"text": "hi"})
    assert result.success
    assert result.data == {"echo": {"text": "hi"}}


def test_call_tool_splits_on_first_boundary():
    # "e__echo__x" -> service "e", action "echo__x" (not an action) -> unknown
    result = call_tool({"e": _Echo()}, "e__echo__x", {})
    assert not result.success
    assert result.error == "unknown tool"


@pytest.mark.parametrize("tool", ["nope__echo", "e__nope", "e", "e__", "__echo"])
def test_call_tool_unknown_returns_error(tool):
    result = call_tool({"e": _Echo()}, tool, {})
    assert not result.success
    assert result.error == "unknown tool"


@pytest.mark.parametrize("action", ["execute", "stage", "confirm", "cancel", "_secret"])
def test_call_tool_hidden_actions_unreachable(action):
    result = call_tool({"e": _Echo()}, f"e__{action}", {})
    assert not result.success
    assert result.error == "unknown tool"


def test_call_tool_non_dict_args_is_error():
    result = call_tool({"e": _Echo()}, "e__echo", ["not", "a", "dict"])
    assert not result.success
    assert "dict" in result.error


def test_call_tool_handler_exception_is_actionresult():
    result = call_tool({"e": _Echo()}, "e__boom", {})
    assert not result.success
    assert result.error == "kaboom"


def test_serve_mcp_missing_extra_raises_helpful_error(monkeypatch):
    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "mcp" or name.startswith("mcp."):
            raise ImportError("No module named 'mcp'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    for mod in [m for m in sys.modules if m == "mcp" or m.startswith("mcp.")]:
        monkeypatch.delitem(sys.modules, mod)
    from flexkit.agents.mcp_server import serve_mcp

    with pytest.raises(ImportError, match=r"pip install flex-templates\[mcp\]"):
        serve_mcp({"e": _Echo()})


def test_mcp_server_lists_tools():
    pytest.importorskip("mcp")
    from flexkit.agents.mcp_server import _build_server

    assert _build_server({"e": SimpleService()}) is not None


@pytest.mark.parametrize("name", ["has space", "dot.name", "x" * 60])
def test_tool_specs_rejects_invalid_tool_names(name):
    with pytest.raises(ValueError, match="invalid tool name"):
        to_tool_specs(_Echo(), name)
