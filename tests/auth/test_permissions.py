import uuid
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from lib.auth.permissions import requires
from lib.auth.jwt_handler import create_token
from lib.database.session import ConnectionRegistry


def _make_token(user_id: str, is_superuser: bool = False, roles: list = None):
    return create_token({
        "sub": user_id,
        "roles": roles or [],
        "is_superuser": is_superuser,
        "jti": str(uuid.uuid4()),
    })


def test_requires_allows_superuser(http_factory):
    app = FastAPI()

    @app.get("/secret", dependencies=[requires("admin:everything")])
    def secret():
        return {"ok": True}

    user_id = str(uuid.uuid4())
    token = _make_token(user_id, is_superuser=True)
    client = TestClient(app)
    r = client.get("/secret", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200


def test_requires_blocks_without_permission(http_factory):
    app = FastAPI()

    @app.get("/reports", dependencies=[requires("read:reports")])
    def reports():
        return {"data": []}

    user_id = str(uuid.uuid4())
    token = _make_token(user_id, is_superuser=False)
    client = TestClient(app)
    r = client.get("/reports", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 403


def test_requires_allows_with_permission(http_factory):
    # Use http_factory (registered as "postgres") for all DB operations
    from lib.models.user import User
    from lib.models.permission import Permission
    from lib.repositories.permission_repository import PermissionRepository
    from lib.security.password import hash_password

    ph, salt = hash_password("pw")
    with http_factory.session() as s:
        u = User(username="permtest", email="perm@test.com", password_hash=ph, salt=salt)
        p = Permission(name="read:reports", resource="reports", action="read")
        s.add_all([u, p])
        s.flush()
        user_id = str(u.id)

    repo = PermissionRepository(http_factory)
    repo.grant_permission(uuid.UUID(user_id), "read:reports")

    app = FastAPI()

    @app.get("/reports", dependencies=[requires("read:reports")])
    def reports():
        return {"data": []}

    token = _make_token(user_id, is_superuser=False)
    client = TestClient(app)
    r = client.get("/reports", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
