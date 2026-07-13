from fastapi import FastAPI
from fastapi.testclient import TestClient

from flexkit.security.headers import SecurityHeadersMiddleware


def _app_with_headers():
    app = FastAPI()
    app.add_middleware(SecurityHeadersMiddleware)

    @app.get("/ping")
    def ping():
        return {"ok": True}

    return app


def test_security_headers_present():
    client = TestClient(_app_with_headers())
    r = client.get("/ping")
    assert r.status_code == 200
    assert r.headers["X-Frame-Options"] == "DENY"
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert "max-age=" in r.headers["Strict-Transport-Security"]
    assert r.headers["Permissions-Policy"] == "camera=(), microphone=(), geolocation=()"
