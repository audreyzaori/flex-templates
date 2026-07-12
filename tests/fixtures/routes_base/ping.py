"""Test-only route module for discovery tests — the 'base' package."""
from fastapi import APIRouter

_PUBLIC_ROUTER = True
router = APIRouter()


@router.get("/ping")
def ping():
    return {"source": "base"}
