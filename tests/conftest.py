"""
Shared test fixtures.

Read this file once and you'll know how every other test sets up its world:
- A FakePage stands in for ft.Page (doesn't render, just records).
- The event_bus / nav_service / router fixtures wire up a fresh app every test.
- The db_factory fixture provides an in-memory SQLite session factory.
"""
import os

os.environ.setdefault("SESSION_ENFORCEMENT", "false")

# Tests sign tokens with the dev secret; production refuses it (see tests/test_jwt_secret_source.py).
os.environ.setdefault("ALLOW_DEV_SECRET", "true")

import pytest
from sqlalchemy.pool import StaticPool

import flexkit.models  # noqa: F401 — ensures all ORM models are registered in Base.metadata
from flexkit.core.events import EventBus
from flexkit.database.base import Base
from flexkit.database.session import ConnectionRegistry, SessionFactory
from flexkit.repositories.user_repository import UserRepository
from flexkit.services.navigation_service import NavigationService
from flexkit.ui.router import FletRouter


class FakePage:
    """Stand-in for ft.Page. Records what would have happened without rendering."""

    def __init__(self, route: str = "/"):
        self.route = route
        self.views = []
        self.overlay = []
        self.update_count = 0

    def update(self):
        self.update_count += 1

    def go(self, url: str):
        self.route = url

    def run_task(self, coro_fn, *args, **kwargs):
        """Run async tasks synchronously so test assertions see the result."""
        import asyncio
        asyncio.run(coro_fn(*args, **kwargs))


@pytest.fixture
def event_bus():
    return EventBus()


@pytest.fixture
def nav_service(event_bus):
    return NavigationService(event_bus)


@pytest.fixture
def router(nav_service):
    r = FletRouter(nav_service, views_packages=["flexkit.views"])
    r.set_props_factory(lambda: {"nav_service": nav_service})
    return r


@pytest.fixture
def fake_page():
    return FakePage()


@pytest.fixture
def db_factory():
    factory = SessionFactory("sqlite:///:memory:")
    factory.create_tables(Base)
    yield factory
    factory.dispose()


@pytest.fixture
def user_repo(db_factory):
    return UserRepository(db_factory)


# ── HTTP adapter test infrastructure ─────────────────────────────────────────


def _http_mem_factory() -> SessionFactory:
    """In-memory SQLite that keeps one connection alive (for HTTP adapter tests)."""
    factory = SessionFactory.__new__(SessionFactory)
    factory._engine = __import__('sqlalchemy').create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    factory._Session = __import__('sqlalchemy.orm', fromlist=['sessionmaker']).sessionmaker(
        autocommit=False, autoflush=False, expire_on_commit=False, bind=factory._engine
    )
    return factory


@pytest.fixture
def http_factory(monkeypatch):
    """In-memory DB registered as 'postgres' — shared by http_backend + test_user."""
    factory = _http_mem_factory()
    factory.create_tables(Base)
    monkeypatch.setattr(
        ConnectionRegistry,
        "_factories",
        {"postgres": factory},
    )
    yield factory
    factory.dispose()


def _v1_app(*routers):
    """
    Build a test FastAPI app serving the given routers under /v1/ with no
    rate limiting or auth enforcement. Preserves /v1/... URL patterns after
    route modules dropped their /v1 prefix.
    """
    from fastapi import APIRouter, FastAPI
    v1 = APIRouter(prefix="/v1")
    for r in routers:
        v1.include_router(r)
    app = FastAPI()
    app.include_router(v1)
    return app


@pytest.fixture
def http_app(http_factory):
    """FastAPI app with all v1 routes — used by http_backend fixture."""
    from flexkit.api.routes import (
        auth as auth_routes,
    )
    from flexkit.api.routes import (
        roles as roles_routes,
    )
    from flexkit.api.routes import (
        scheduler as scheduler_routes,
    )
    from flexkit.api.routes import (
        users as users_routes,
    )
    return _v1_app(
        auth_routes.router,
        users_routes.router,
        roles_routes.router,
        scheduler_routes.router,
    )


@pytest.fixture
def http_backend(http_app):
    """HttpBackendAdapter wired to the in-memory test FastAPI app."""
    from fastapi.testclient import TestClient

    from flexkit.adapters.http_backend_adapter import HttpBackendAdapter
    client = TestClient(http_app, headers=_bearer("00000000-0000-0000-0000-000000000001", ["admin"]))
    return HttpBackendAdapter(base_url="http://testserver", _client=client)


@pytest.fixture
def test_user(http_factory):
    """Create a real user in the test DB; returns {username, password, email}."""
    from flexkit.services.user_service import UserService
    svc = UserService(http_factory)
    svc.create_user(username="testuser", email="test@example.com", password="testpass123")
    return {"username": "testuser", "password": "testpass123", "email": "test@example.com"}


@pytest.fixture
def admin_test_user(test_user, http_factory):
    """test_user with the admin role, for tests that log in then call admin routes."""
    import uuid

    from flexkit.repositories.user_repository import UserRepository
    from flexkit.services.role_service import RoleService
    uid = UserRepository(http_factory).find_for_auth(test_user["username"])["id"]
    rid = RoleService(http_factory).create_role("admin")["id"]
    UserRepository(http_factory).add_role(uuid.UUID(str(uid)), uuid.UUID(str(rid)))
    return test_user


# ── Auth header fixtures ─────────────────────────────────────────────────────


def _bearer(sub: str, roles: list[str]) -> dict:
    from flexkit.auth.jwt_handler import create_token
    return {"Authorization": f"Bearer {create_token({'sub': sub, 'roles': roles})}"}


@pytest.fixture
def user_token():
    """Bearer headers for an authenticated non-admin caller."""
    import uuid
    return _bearer(str(uuid.uuid4()), ["viewer"])


@pytest.fixture
def admin_token():
    """Bearer headers for an authenticated admin caller."""
    import uuid
    return _bearer(str(uuid.uuid4()), ["admin"])


@pytest.fixture(autouse=True)
def _fresh_auth_config():
    """_get_config is cached per process; tests that set env vars need a fresh read."""
    from flexkit.api.routes import auth as auth_routes
    from flexkit.auth import caller
    caller._get_config.cache_clear()
    auth_routes._get_config.cache_clear()
    yield
    caller._get_config.cache_clear()
    auth_routes._get_config.cache_clear()
