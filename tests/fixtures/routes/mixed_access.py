"""Test-only route module: no module-level role default.

Per-endpoint @roles() decorators are the only protection.
Not mounted in production — only used by test_roles_inheritance.py.
"""
from fastapi import APIRouter

from flexkit.auth.roles import roles

# No _REQUIRED_ROLES — module default is absent

router = APIRouter(prefix="/test-mixed")


@router.get("/open")
def open_to_all():
    """No decorator, no module default — any authenticated user."""
    return {"open": True}


@router.get("/editors")
@roles("editor")
def editors_only():
    """Explicit per-endpoint role with no module default."""
    return {"for": "editors"}


@router.get("/admin-or-editor")
@roles("admin", "editor")
def admin_or_editor():
    """Accepts either role — require_roles checks intersection."""
    return {"for": "admin or editor"}
