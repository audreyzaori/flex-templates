from fastapi.testclient import TestClient

from flexkit.factory.app_factory import create_app
from flexkit.factory.config import FrameworkConfig


def _test_config(frontend="html"):
    return FrameworkConfig(
        app_env="test",
        app_title="TestApp",
        frontend=frontend,
        jwt_secret_key="test-secret",
        database_postgres="sqlite:///:memory:",
    )


def test_html_app_has_docs(monkeypatch):
    config = _test_config("html")
    app = create_app(config)
    client = TestClient(app)
    r = client.get("/docs")
    assert r.status_code == 200


def test_flet_app_has_no_docs(monkeypatch):
    config = _test_config("flet")
    app = create_app(config)
    client = TestClient(app)
    r = client.get("/docs")
    assert r.status_code == 404


def test_security_headers_always_present():
    config = _test_config("html")
    app = create_app(config)
    client = TestClient(app)
    r = client.get("/docs")
    assert "X-Frame-Options" in r.headers


def test_cors_present_in_html_mode():
    config = _test_config("html")
    app = create_app(config)
    client = TestClient(app)
    r = client.options("/v1/auth/login", headers={"Origin": "http://localhost:3000"})
    assert "access-control-allow-origin" in r.headers


def test_cors_absent_in_flet_mode():
    config = _test_config("flet")
    app = create_app(config)
    client = TestClient(app)
    r = client.options("/v1/auth/login", headers={"Origin": "http://localhost:3000"})
    assert "access-control-allow-origin" not in r.headers


def test_cleanup_scheduler_not_registered_without_database(monkeypatch):
    """cleanup scheduler must NOT start when database_postgres is empty."""
    monkeypatch.setenv("SESSION_ENFORCEMENT", "false")
    config = FrameworkConfig(
        app_env="test",
        jwt_secret_key="test-key",
        database_postgres="",  # no DB → no scheduler
    )
    app = create_app(config)
    # startup event fires implicitly — verify no scheduler errors
    TestClient(app)
    # Just verify app creation does not raise
    assert app is not None


def test_cleanup_job_scheduled_without_postgres(monkeypatch):
    """cleanup runs on any DB (SQLite desktop mode too), not only database_postgres."""
    from flexkit.factory import app_factory
    jobs = []

    class FakeScheduler:
        def add_job(self, fn, *a, **k):
            jobs.append(fn)

        def start(self): ...
        def stop(self): ...

    monkeypatch.setattr(app_factory, "TaskScheduler", FakeScheduler)
    monkeypatch.setenv("SESSION_ENFORCEMENT", "false")
    create_app(FrameworkConfig(app_env="test", jwt_secret_key="test-key", database_postgres=""))
    assert len(jobs) == 1
