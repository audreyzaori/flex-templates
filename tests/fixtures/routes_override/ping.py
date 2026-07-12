"""Test-only route module for discovery tests — the 'override' package.

Same module name (ping) as tests/fixtures/routes_base/ping.py — used to
prove that a later-listed package overrides an earlier one's same-named
route module.
"""
from fastapi import APIRouter

_PUBLIC_ROUTER = True
router = APIRouter()


@router.get("/ping")
def ping():
    return {"source": "override"}
