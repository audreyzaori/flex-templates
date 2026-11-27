"""
Safety tests for the ERP security foundation.

Verifies security boundaries hold under adversarial or edge-case conditions:
- Middleware attaches headers to ALL responses (not just 200s)
- deny-override (UserPermission granted=False) blocks role-granted permissions
- requires() returns 401 (not 403) when no token is present
- seed_admin is idempotent — calling twice never creates two admins
- Inactive API keys are never verified
- New users default to is_superuser=False
- grant-override (UserPermission granted=True) works without any role
- Session revocation persists
"""
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from flexkit.security.headers import SecurityHeadersMiddleware

# ── Helpers ───────────────────────────────────────────────────────────────────

def _secure_app_minimal(http_factory):
    """Build a minimal FastAPI app with SecurityHeadersMiddleware and real routes.

    Mirrors the pattern from test_security_behaviour.py to avoid
    create_app()/ConnectionRegistry double-registration conflicts.
    """
    import flexkit.models  # noqa: F401 — register ORM metadata
    from flexkit.api.router_registry import mount_routes
    from flexkit.config.settings import AppConfig

    app = FastAPI()
    app.add_middleware(SecurityHeadersMiddleware)
    config = AppConfig(rate_limit_per_minute=10000, rate_limit_login_per_minute=10000)
    mount_routes(app, config)
    return app


_EXPECTED_SECURITY_HEADERS = [
    "X-Frame-Options",
    "X-Content-Type-Options",
    "Strict-Transport-Security",
]


# ── Test 1: Security headers on error responses ───────────────────────────────

def test_security_headers_on_404(http_factory):
    """SecurityHeadersMiddleware must add security headers even to 404 responses."""
    app = _secure_app_minimal(http_factory)
    client = TestClient(app, raise_server_exceptions=False)
    r = client.get("/v1/nonexistent")
    assert r.status_code == 404
    for header in _EXPECTED_SECURITY_HEADERS:
        assert header in r.headers, f"Missing {header} on 404 response"


def test_security_headers_on_401_unauthenticated(http_factory):
    """SecurityHeadersMiddleware must add security headers to 401 responses."""
    app = _secure_app_minimal(http_factory)
    client = TestClient(app, raise_server_exceptions=False)
    # /v1/users requires auth — no Authorization header → 401
    r = client.get("/v1/users")
    assert r.status_code == 401
    for header in _EXPECTED_SECURITY_HEADERS:
        assert header in r.headers, f"Missing {header} on 401 response"


def test_security_headers_on_403_forbidden(http_factory):
    """SecurityHeadersMiddleware must add security headers to 403 responses."""
    from flexkit.auth.jwt_handler import create_token

    app = FastAPI()
    app.add_middleware(SecurityHeadersMiddleware)

    from flexkit.auth.permissions import requires

    @app.get("/restricted", dependencies=[requires("admin:restricted")])
    def restricted():
        return {}

    # Valid token, but user has no permissions → 403
    token = create_token({
        "sub": str(uuid.uuid4()),
        "roles": [],
        "is_superuser": False,
        "jti": str(uuid.uuid4()),
    })
    client = TestClient(app, raise_server_exceptions=False)
    r = client.get("/restricted", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 403
    for header in _EXPECTED_SECURITY_HEADERS:
        assert header in r.headers, f"Missing {header} on 403 response"


# ── Test 2: deny-override blocks role-granted permission ──────────────────────

def test_deny_override_blocks_role_permission(http_factory):
    """A UserPermission(granted=False) override must remove a permission the user
    would otherwise inherit from their role."""
    from flexkit.models.permission import Permission
    from flexkit.models.role import Role
    from flexkit.models.role_permission import role_permissions
    from flexkit.models.user import User, user_roles
    from flexkit.repositories.permission_repository import PermissionRepository
    from flexkit.security.password import hash_password

    repo = PermissionRepository(http_factory)

    # Set up user, role, and permission
    ph, salt = hash_password("pw-longpass")
    with http_factory.session() as s:
        user = User(username="deny_test", email="deny@test.com",
                    password_hash=ph, salt=salt)
        role = Role(name="reporter", description="Can read reports")
        perm = Permission(name="read:reports", resource="reports", action="read")
        s.add_all([user, role, perm])
        s.flush()

        # Assign role to user
        s.execute(user_roles.insert().values(user_id=user.id, role_id=role.id))
        # Grant permission to role
        s.execute(role_permissions.insert().values(role_id=role.id, permission_id=perm.id))
        s.flush()

        user_id = user.id

    # Before the deny override, user should have the permission via role
    effective = repo.get_effective_permissions(user_id)
    assert "read:reports" in effective, "Expected role-granted permission before deny override"

    # Add the deny override
    repo.revoke_permission(user_id, "read:reports")

    # After the deny override, the permission must be absent
    effective_after = repo.get_effective_permissions(user_id)
    assert "read:reports" not in effective_after, (
        "deny override (granted=False) must remove permission inherited from role"
    )


# ── Test 3: requires() with no token returns 401, not 403 ────────────────────

def test_requires_no_token_returns_401(http_factory):
    """When no Authorization header is sent, requires() must return 401 (from
    get_current_user), not 403 (from the permission check)."""
    from flexkit.auth.permissions import requires

    app = FastAPI()

    @app.get("/protected", dependencies=[requires("read:x")])
    def protected():
        return {}

    client = TestClient(app, raise_server_exceptions=False)
    r = client.get("/protected")  # no Authorization header
    assert r.status_code == 401, (
        f"Expected 401 (no token) but got {r.status_code}. "
        "Dependency chain order may be wrong — get_current_user must run before permission check."
    )


# ── Test 4: seed_admin is idempotent ─────────────────────────────────────────

def test_seed_admin_idempotent(db_factory, tmp_path, monkeypatch):
    """Calling seed_admin twice with the same email must NOT create two admin users
    and must NOT raise."""
    from flexkit.factory.config import FrameworkConfig
    from flexkit.security import bootstrap

    # Point _SECRETS_PATH at a temp location so _clear_admin_password has a file to write
    secrets_file = tmp_path / ".secrets" / ".env"
    secrets_file.parent.mkdir(parents=True)
    secrets_file.write_text("ADMIN_PASSWORD=secret123\n")
    monkeypatch.setattr(bootstrap, "_SECRETS_PATH", secrets_file)

    config = FrameworkConfig(
        app_env="development",
        jwt_secret_key="test-secret",
        database_postgres="sqlite:///:memory:",
        admin_email="admin@test.com",
        admin_password="secret123-longpass",
    )

    bootstrap.seed_admin(config, db_factory)
    bootstrap.seed_admin(config, db_factory)  # second call must not raise

    from flexkit.models.user import User
    with db_factory.session() as s:
        count = s.query(User).filter(User.email == "admin@test.com").count()
    assert count == 1, f"Expected exactly 1 admin user, got {count}"


# ── Test 5: Inactive API key returns None from verify_key ─────────────────────

def test_inactive_api_key_not_verified(db_factory):
    """verify_key must return None for an inactive API key even when the raw key
    is cryptographically correct."""
    import bcrypt

    from flexkit.models.api_key import ApiKey
    from flexkit.models.user import User
    from flexkit.repositories.api_key_repository import ApiKeyRepository
    from flexkit.security.password import hash_password

    repo = ApiKeyRepository(db_factory)
    raw_key = "sk-inactive-test-key"
    key_hash = bcrypt.hashpw(raw_key.encode(), bcrypt.gensalt()).decode()

    ph, salt = hash_password("pw-longpass")
    with db_factory.session() as s:
        user = User(username="apikey_inactive_user",
                    email="apikey_inactive@test.com",
                    password_hash=ph, salt=salt)
        s.add(user)
        s.flush()

        api_key = ApiKey(
            user_id=user.id,
            key_hash=key_hash,
            name="Inactive Key",
            is_active=False,  # explicitly inactive
        )
        s.add(api_key)
        s.flush()

    result = repo.verify_key(raw_key)
    assert result is None, (
        "verify_key must return None for inactive keys even when the raw key matches"
    )


# ── Test 6: New users are NOT superusers by default ──────────────────────────

def test_new_user_is_not_superuser(db_factory):
    """Users created via UserService.create_user must default to is_superuser=False."""
    from flexkit.services.user_service import UserService

    svc = UserService(db_factory)
    svc.create_user(username="regular", email="regular@test.com", password="pass123-longpass")

    from flexkit.models.user import User
    with db_factory.session() as s:
        u = s.query(User).filter_by(username="regular").first()
        assert u is not None
        assert u.is_superuser is False, (
            "Newly created users must have is_superuser=False by default"
        )


# ── Test 7: grant-override without role still grants permission ───────────────

def test_grant_override_without_role_grants_permission(http_factory):
    """A UserPermission(granted=True) override must grant the permission even when
    the user belongs to no roles at all."""
    from flexkit.models.permission import Permission
    from flexkit.models.user import User
    from flexkit.repositories.permission_repository import PermissionRepository
    from flexkit.security.password import hash_password

    repo = PermissionRepository(http_factory)

    ph, salt = hash_password("pw-longpass")
    with http_factory.session() as s:
        user = User(username="grant_only_user", email="grant_only@test.com",
                    password_hash=ph, salt=salt)
        perm = Permission(name="write:reports", resource="reports", action="write")
        s.add_all([user, perm])
        s.flush()
        user_id = user.id

    # Confirm the user starts with no effective permissions
    effective_before = repo.get_effective_permissions(user_id)
    assert "write:reports" not in effective_before

    # Add the explicit grant (no role involved)
    repo.grant_permission(user_id, "write:reports")

    effective_after = repo.get_effective_permissions(user_id)
    assert "write:reports" in effective_after, (
        "UserPermission(granted=True) must grant permission independent of roles"
    )


# ── Test 8: Session revocation persists ───────────────────────────────────────

def test_session_revoke_persists(db_factory):
    """After revoke(), is_revoked() must return True — verifying the write persists."""
    from flexkit.models.user import User
    from flexkit.repositories.session_repository import SessionRepository
    from flexkit.security.password import hash_password

    repo = SessionRepository(db_factory)

    ph, salt = hash_password("pw-longpass")
    with db_factory.session() as s:
        user = User(username="session_test_user", email="session_test@test.com",
                    password_hash=ph, salt=salt)
        s.add(user)
        s.flush()
        user_id = user.id

    # Active session — should NOT be revoked
    jti_active = str(uuid.uuid4())
    expires_future = datetime.now(timezone.utc) + timedelta(minutes=30)
    repo.create_session(user_id, jti_active, expires_future)
    assert not repo.is_revoked(jti_active), (
        "Active (non-expired, non-revoked) session must not be revoked"
    )

    # Unknown jti — should be treated as revoked (no session = untrusted)
    assert repo.is_revoked("completely-unknown-jti"), (
        "Unknown jti must be treated as revoked (deny-by-default)"
    )

    # Revoke the active session — must persist
    repo.revoke(jti_active)
    assert repo.is_revoked(jti_active), (
        "After revoke(), is_revoked() must return True (write must persist)"
    )
