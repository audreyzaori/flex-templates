"""Service action manifest: describe a SimpleService's HTTP actions."""
from dataclasses import asdict

from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import BaseModel

from flexkit.api.mount_service import mount_service
from flexkit.core.interfaces import StagingService
from flexkit.core.manifest import ActionSpec, describe_service, service_actions


class _Payload(BaseModel):
    name: str
    qty: int = 1


class _Svc(StagingService):
    def __init__(self):
        pass

    def create(self, data: _Payload) -> dict:
        """Create a thing.

        Longer description ignored.
        """
        return {}

    def get(self, data: dict) -> dict:
        return {}

    def _private(self, data: dict) -> dict:
        return {}


def test_lists_public_actions_only():
    names = set(service_actions(_Svc()))
    assert {"create", "get"} <= names
    assert names.isdisjoint({"execute", "stage", "confirm", "cancel", "_private"})


def test_summary_from_docstring():
    specs = {s.name: s for s in describe_service(_Svc())}
    assert specs["create"].summary == "Create a thing."
    assert specs["get"].summary == ""


def test_input_schema_from_pydantic_param():
    spec = next(s for s in describe_service(_Svc()) if s.name == "create")
    assert spec.input_schema == _Payload.model_json_schema()


def test_input_schema_none_for_plain_dict():
    spec = next(s for s in describe_service(_Svc()) if s.name == "get")
    assert isinstance(spec, ActionSpec)
    assert spec.input_schema is None


def test_manifest_endpoint_matches():
    svc = _Svc()
    app = FastAPI()
    app.include_router(mount_service(svc, "/x"))
    resp = TestClient(app).get("/x/_manifest")
    assert resp.status_code == 200
    assert resp.json() == [asdict(s) for s in describe_service(svc)]


def test_manifest_is_not_an_action():
    app = FastAPI()
    app.include_router(mount_service(_Svc(), "/x"))
    assert TestClient(app).post("/x/_manifest", json={}).status_code == 405


def test_manifest_inherits_router_auth_like_actions():
    def deny():
        raise HTTPException(status_code=401)

    app = FastAPI()
    app.include_router(mount_service(_Svc(), "/x"), dependencies=[Depends(deny)])
    client = TestClient(app)
    assert client.post("/x/get", json={}).status_code == 401
    assert client.get("/x/_manifest").status_code == 401


def test_mount_service_routes_unchanged():
    from flexkit.services.user_service import UserService

    router = mount_service(UserService.__new__(UserService), "/u")
    posts = {r.path for r in router.routes if r.methods == {"POST"}}
    # captured from mount_service at b42b445 (before the refactor)
    assert posts == {f"/u/{a}" for a in (
        "authenticate", "authenticate_user", "cancel_staged", "confirm_staged",
        "create", "create_user", "delete", "delete_user", "get", "get_user",
        "list", "list_users", "register", "request_reset", "reset_password",
        "stage_user_with_roles",
    )}
