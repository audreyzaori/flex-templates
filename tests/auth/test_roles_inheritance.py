"""
Role inheritance tests.

All tests use a single TestClient (roles_client) — one door into the security layer.
The fixture route modules in tests/fixtures/routes/ are the "models":
  - admin_zone.py    _REQUIRED_ROLES = ["admin"] with @roles() overrides
  - mixed_access.py  no module default; per-endpoint @roles() only

Scenarios covered:
  1. Module default inherited           → 200 for correct role, 403 for wrong role
  2. @roles("superuser") override       → 200 for superuser, 403 for admin
  3. @roles() clear                     → 200 for any auth user, 401 for no token
  4. No module default, no decorator    → 200 for any auth user
  5. Per-endpoint @roles() only         → enforced correctly
  6. Multi-role @roles("a", "b")        → either role passes
"""
import uuid

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from flexkit.api.router_registry import _apply_role_dependencies
from flexkit.api.v1 import make_v1_router
from flexkit.auth.jwt_handler import create_token
from flexkit.config.settings import AppConfig


# ── Token helpers ─────────────────────────────────────────────────────────────

def _token(*role_names: str) -> str:
    return create_token({
        "sub": str(uuid.uuid4()),
        "roles": list(role_names),
        "is_superuser": False,
        "jti": str(uuid.uuid4()),
    })


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# ── Single test app — one door ────────────────────────────────────────────────

@pytest.fixture(scope="module")
def roles_client():
    """One TestClient with both fixture route modules mounted.

    scope=module so _apply_role_dependencies runs once — it appends to
    route.dependencies in place and is not idempotent.
    """
    from tests.fixtures.routes import admin_zone, mixed_access

    config = AppConfig(rate_limit_per_minute=10_000, rate_limit_login_per_minute=10_000)
    app = FastAPI()
    v1_router, public, protected = make_v1_router(config)

    _apply_role_dependencies(admin_zone.router, admin_zone)
    _apply_role_dependencies(mixed_access.router, mixed_access)

    protected.include_router(admin_zone.router)
    protected.include_router(mixed_access.router)

    v1_router.include_router(public)
    v1_router.include_router(protected)
    app.include_router(v1_router)

    return TestClient(app)


# ── admin_zone: module default = ["admin"] ────────────────────────────────────

def test_module_default_allows_admin(roles_client):
    r = roles_client.get("/v1/test-admin/list", headers=_auth(_token("admin")))
    assert r.status_code == 200


def test_module_default_rejects_wrong_role(roles_client):
    r = roles_client.get("/v1/test-admin/list", headers=_auth(_token("viewer")))
    assert r.status_code == 403


def test_module_default_rejects_no_token(roles_client):
    r = roles_client.get("/v1/test-admin/list")
    assert r.status_code == 401


# ── @roles("superuser") override ─────────────────────────────────────────────

def test_override_allows_superuser(roles_client):
    r = roles_client.delete("/v1/test-admin/items/42", headers=_auth(_token("superuser")))
    assert r.status_code == 200


def test_override_rejects_admin(roles_client):
    """Admin satisfies the module default but NOT the per-endpoint override."""
    r = roles_client.delete("/v1/test-admin/items/42", headers=_auth(_token("admin")))
    assert r.status_code == 403


def test_override_rejects_no_token(roles_client):
    r = roles_client.delete("/v1/test-admin/items/42")
    assert r.status_code == 401


# ── @roles() clear ────────────────────────────────────────────────────────────

def test_cleared_allows_any_role(roles_client):
    r = roles_client.get("/v1/test-admin/stats", headers=_auth(_token("viewer")))
    assert r.status_code == 200


def test_cleared_still_requires_jwt(roles_client):
    """Clearing roles does not make the endpoint unauthenticated."""
    r = roles_client.get("/v1/test-admin/stats")
    assert r.status_code == 401


# ── mixed_access: no module default ──────────────────────────────────────────

def test_no_default_open_to_any_auth(roles_client):
    r = roles_client.get("/v1/test-mixed/open", headers=_auth(_token("viewer")))
    assert r.status_code == 200


def test_endpoint_role_enforced_without_module_default(roles_client):
    r = roles_client.get("/v1/test-mixed/editors", headers=_auth(_token("admin")))
    assert r.status_code == 403


def test_endpoint_role_allows_correct_role(roles_client):
    r = roles_client.get("/v1/test-mixed/editors", headers=_auth(_token("editor")))
    assert r.status_code == 200


def test_multi_role_allows_either(roles_client):
    r_admin = roles_client.get("/v1/test-mixed/admin-or-editor", headers=_auth(_token("admin")))
    r_editor = roles_client.get("/v1/test-mixed/admin-or-editor", headers=_auth(_token("editor")))
    assert r_admin.status_code == 200
    assert r_editor.status_code == 200


def test_multi_role_rejects_neither(roles_client):
    r = roles_client.get("/v1/test-mixed/admin-or-editor", headers=_auth(_token("viewer")))
    assert r.status_code == 403
