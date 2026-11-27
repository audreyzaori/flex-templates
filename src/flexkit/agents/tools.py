"""
tools — turn SimpleService actions into Anthropic-format tool specs and dispatch calls.

Trust model: in-process and trusted. Only services the host explicitly passes
in are reachable; no JWT, no caller identity. Never pass vault handles or any
service that needs per-user authorization — use the HTTP API for those.

Tool names are "<service>__<action>"; service names may not contain "__".
"""
from __future__ import annotations

from flexkit.contracts.base import ActionRequest, ActionResult
from flexkit.core.interfaces import SimpleService
from flexkit.core.manifest import describe_service, service_actions

_SEP = "__"


def to_tool_specs(service: SimpleService, name: str) -> list[dict]:
    if not name or _SEP in name:
        raise ValueError(f"service name must be non-empty and not contain {_SEP!r}: {name!r}")
    return [
        {
            "name": f"{name}{_SEP}{spec.name}",
            "description": spec.summary,
            "input_schema": spec.input_schema or {"type": "object"},
        }
        for spec in describe_service(service)
    ]


def call_tool(services: dict[str, SimpleService], tool_name: str, args: dict) -> ActionResult:
    service_name, sep, action = tool_name.partition(_SEP)
    service = services.get(service_name) if sep else None
    # Only manifest actions: stage/confirm/cancel/execute and _private stay unreachable.
    if service is None or action not in service_actions(service):
        return ActionResult(success=False, error="unknown tool")
    if not isinstance(args, dict):
        return ActionResult(success=False, error="tool arguments must be a dict")
    return service.execute(ActionRequest(action=action, data=args))
