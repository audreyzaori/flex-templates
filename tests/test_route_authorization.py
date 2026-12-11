"""Admin gates on roles, user listing/staging, cache, product-write and scheduler routes (mounted via mount_routes)."""
import uuid

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.conftest import _bearer

_ID = str(uuid.uuid4())
_ASSIGN = {"user_id": _ID, "role_id": _ID}

ADMIN_ROUTES = [
    ("POST", "/v1/roles", {"name": "x"}),
    ("GET", "/v1/roles", None),
    ("POST", "/v1/roles/assign", _ASSIGN),
    ("DELETE", "/v1/roles/remove", _ASSIGN),
    ("GET", f"/v1/roles/{_ID}", None),
    ("DELETE", f"/v1/roles/{_ID}", None),
    ("GET", "/v1/users", None),
    ("POST", "/v1/users/with-roles/stage", {}),
    ("POST", "/v1/users/with-roles/confirm", None),
    ("POST", "/v1/users/with-roles/cancel", None),
    ("GET", "/v1/caches/", None),
    ("GET", "/v1/caches/redis", None),
    ("POST", "/v1/caches/redis/get", {}),
    ("POST", "/v1/products", {"name": "x"}),
    ("PATCH", f"/v1/products/{_ID}", {"name": "y"}),
    ("DELETE", f"/v1/products/{_ID}", None),
    ("GET", "/v1/scheduler/jobs", None),
]


@pytest.fixture
def client(http_factory):
    import flexkit.models  # noqa: F401
    from flexkit.api.router_registry import mount_routes
    from flexkit.config.settings import AppConfig

    app = FastAPI()
    mount_routes(app, AppConfig(rate_limit_per_minute=10000, rate_limit_login_per_minute=10000))
    return TestClient(app, raise_server_exceptions=False)


def _call(client, method, path, body, headers=None):
    return client.request(method, path, json=body, headers=headers)


@pytest.mark.parametrize("method,path,body", ADMIN_ROUTES)
def test_non_admin_gets_403(client, user_token, method, path, body):
    assert _call(client, method, path, body, user_token).status_code == 403


@pytest.mark.parametrize("method,path,body", ADMIN_ROUTES)
def test_admin_not_blocked(client, admin_token, method, path, body):
    assert _call(client, method, path, body, admin_token).status_code not in (401, 403)


@pytest.mark.parametrize("method,path,body", ADMIN_ROUTES)
def test_no_token_gets_401(client, method, path, body):
    assert _call(client, method, path, body).status_code == 401


def test_user_can_read_self_not_others(client, http_factory):
    from flexkit.services.user_service import UserService
    svc = UserService(http_factory)
    me = svc.create_user("me", "me@x.com", "pw-longpass")
    other = svc.create_user("other", "o@x.com", "pw-longpass")
    hdr = _bearer(me["id"], ["viewer"])
    assert client.get(f"/v1/users/{me['id']}", headers=hdr).status_code == 200
    assert client.get(f"/v1/users/{other['id']}", headers=hdr).status_code == 403
    assert client.get(f"/v1/users/{other['id']}", headers=_bearer(_ID, ["admin"])).status_code == 200


def test_non_admin_cannot_assign_admin_role_to_self(client, http_factory):
    from flexkit.services.role_service import RoleService
    from flexkit.services.user_service import UserService
    me = UserService(http_factory).create_user("me", "me@x.com", "pw-longpass")
    role = RoleService(http_factory).create_role("admin")
    resp = client.post(
        "/v1/roles/assign",
        json={"user_id": me["id"], "role_id": role["id"]},
        headers=_bearer(me["id"], ["viewer"]),
    )
    assert resp.status_code == 403


def test_apply_role_dependencies_is_idempotent():
    import types

    from fastapi import APIRouter

    from flexkit.api.router_registry import _apply_role_dependencies
    router = APIRouter()
    router.get("/x")(lambda: 1)
    mod = types.SimpleNamespace(_REQUIRED_ROLES=["admin"])
    for _ in range(3):
        _apply_role_dependencies(router, mod)
    assert len(router.routes[0].dependencies) == 1


def test_admin_cannot_delete_self_but_can_delete_others(client, http_factory):
    from flexkit.services.user_service import UserService
    svc = UserService(http_factory)
    boss = svc.create_user("boss", "boss@x.com", "pw-longpass")
    other = svc.create_user("victim", "v@x.com", "pw-longpass")
    hdr = _bearer(boss["id"], ["admin"])
    r = client.delete(f"/v1/users/{boss['id']}", headers=hdr)
    assert r.status_code == 400 and "own account" in r.json()["detail"]
    assert client.get(f"/v1/users/{boss['id']}", headers=hdr).status_code == 200
    assert client.delete(f"/v1/users/{other['id']}", headers=hdr).status_code == 200
