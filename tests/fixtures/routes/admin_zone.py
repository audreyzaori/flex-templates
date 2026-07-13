"""Test-only route module: all endpoints require 'admin' by default.

Demonstrates _REQUIRED_ROLES inheritance and per-endpoint @roles() overrides.
Not mounted in production — only used by test_roles_inheritance.py.
"""
from fastapi import APIRouter

from flexkit.auth.roles import roles

_REQUIRED_ROLES = ["admin"]

router = APIRouter(prefix="/test-admin")


@router.get("/list")
def list_items():
    """Inherits module default — requires 'admin'."""
    return {"items": []}


@router.delete("/items/{id}")
@roles("superuser")
def delete_item(id: str):
    """Overrides to 'superuser' — admin alone is not enough."""
    return {"deleted": id}


@router.get("/stats")
@roles()
def stats():
    """Clears module default — any authenticated user can reach this."""
    return {"stats": True}
