"""mount_routes(packages=[...]) — multi-package discovery and override behavior."""
from fastapi import FastAPI
from fastapi.testclient import TestClient

from flexkit.api.router_registry import mount_routes
from flexkit.config.settings import AppConfig


def _client(packages):
    app = FastAPI()
    mount_routes(app, AppConfig(), packages=packages)
    return TestClient(app)


def test_default_packages_mounts_flexkit_own_routes():
    client = _client(None)
    resp = client.get("/v1/auth/me")
    assert resp.status_code == 401  # route exists and is reachable, just unauthenticated


def test_extra_package_routes_are_mounted():
    client = _client(["tests.fixtures.routes_base"])
    resp = client.get("/v1/ping")
    assert resp.status_code == 200
    assert resp.json() == {"source": "base"}


def test_later_package_overrides_earlier_same_named_module(capsys):
    client = _client(["tests.fixtures.routes_base", "tests.fixtures.routes_override"])
    resp = client.get("/v1/ping")
    assert resp.json() == {"source": "override"}
    assert "overridden by" in capsys.readouterr().out
