"""
manifest — describe which actions a SimpleService exposes.

Module-level functions on purpose: a public method on SimpleService would
itself become an HTTP action via mount_service.
"""
from __future__ import annotations

import inspect
import typing
from dataclasses import dataclass
from typing import Callable

from pydantic import BaseModel

from flexkit.core.interfaces import SimpleService

# execute is the dispatcher; stage/confirm/cancel need HTTP context mount_service can't infer.
_SKIP = {"execute", "stage", "confirm", "cancel"}


@dataclass(frozen=True)
class ActionSpec:
    name: str
    summary: str
    input_schema: dict | None


def service_actions(service: SimpleService) -> dict[str, Callable]:
    """Public action handlers by name — the single source of truth for mount_service."""
    cls = type(service)
    return {
        name: getattr(service, name)
        for name in dir(cls)
        if not name.startswith("_")
        and name not in _SKIP
        and callable(getattr(cls, name, None))
    }


def _input_schema(handler: Callable) -> dict | None:
    try:
        hints = typing.get_type_hints(handler)
    except Exception:
        return None
    for param in inspect.signature(handler).parameters:
        hint = hints.get(param)
        if isinstance(hint, type) and issubclass(hint, BaseModel):
            return hint.model_json_schema()
    return None


def describe_service(service: SimpleService) -> list[ActionSpec]:
    specs = []
    for name, handler in service_actions(service).items():
        doc = inspect.getdoc(handler) or ""
        summary = doc.splitlines()[0] if doc else ""
        specs.append(ActionSpec(name, summary, _input_schema(handler)))
    return specs
