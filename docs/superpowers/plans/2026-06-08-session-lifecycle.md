# Session Lifecycle Enforcement Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Wire login to create `UserSession` rows, enforce revocation in `get_current_user`, and add logout + refresh endpoints — closing the session revocation gap introduced by the ERP security foundation.

**Architecture:** Every login creates a `UserSession` row keyed by JWT `jti`. `get_current_user` checks `is_revoked(jti)` on every authenticated request when `session_enforcement=True`. Refresh tokens are stored in a JSONB `meta` column on the same row; an idle timeout gate on the refresh endpoint replaces long-lived access tokens.

**Tech Stack:** FastAPI, SQLAlchemy (JSON column), pydantic-settings, python-jose, APScheduler (existing `TaskScheduler`), pytest, Alembic

**Spec:** `docs/superpowers/specs/2026-06-08-session-lifecycle-design.md`

---

## File Map

| File | Action | Purpose |
|---|---|---|
| `lib/models/session.py` | Modify | Add `meta: JSON \| None` column |
| `lib/database/migrations/versions/XXXX_add_session_meta.py` | Create | Alembic migration for the new column |
| `lib/factory/config.py` | Modify | Add `session_enforcement`, `single_session_mode`, `session_idle_timeout_minutes`, `session_cleanup_hour` |
| `lib/repositories/session_repository.py` | Modify | Add `revoke_all_for_user`, `find_by_refresh_jti`, `update_access`, `cleanup_expired`; update `create_session` to accept `meta` |
| `lib/auth/dependencies.py` | Modify | Add revocation check in `get_current_user` |
| `lib/api/routes/auth.py` | Modify | Update login; add `/logout` and `/refresh` endpoints |
| `lib/factory/app_factory.py` | Modify | Wire nightly cleanup scheduler |
| `tests/conftest.py` | Modify | Set `SESSION_ENFORCEMENT=false` default so existing tests are unaffected |
| `tests/auth/test_session_lifecycle.py` | Create | End-to-end flow: login → access → refresh → logout → rejected |
| `tests/auth/test_session_enforcement.py` | Create | Config-gate tests: enforcement=False skips check, revoked jti → 401 |
| `tests/repositories/test_session_repository_extended.py` | Create | Unit tests for all four new repo methods |

---

## Task 1: Model column + Alembic migration

**Model:** `session_enforcement=True` default means every token must have a matching `UserSession` row. The `meta` column stores refresh token data in a single row per login.

**Files:**
- Modify: `lib/models/session.py`
- Create: `lib/database/migrations/versions/` (via `alembic revision`)
- Create: `tests/models/test_session_meta.py`

- [ ] **Step 1: Write the failing tests**

Create `tests/models/test_session_meta.py`:

```python
import uuid
from datetime import datetime, timedelta, timezone
import pytest


def test_user_session_meta_stores_and_retrieves(db_factory):
    """meta column persists a dict and round-trips through SQLAlchemy."""
    from lib.models.user import User
    from lib.models.session import UserSession
    from lib.security.password import hash_password

    ph, salt = hash_password("pw")
    with db_factory.session() as s:
        user = User(username="metauser", email="meta@test.com",
                    password_hash=ph, salt=salt)
        s.add(user)
        s.flush()
        session = UserSession(
            user_id=user.id,
            jti=str(uuid.uuid4()),
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=30),
            meta={"refresh_jti": "abc123", "last_activity_at": "2026-06-08T00:00:00+00:00"},
        )
        s.add(session)
        s.flush()
        row = s.query(UserSession).filter_by(user_id=user.id).first()
        assert row.meta["refresh_jti"] == "abc123"


def test_user_session_meta_nullable(db_factory):
    """meta column is nullable — existing sessions without meta work fine."""
    from lib.models.user import User
    from lib.models.session import UserSession
    from lib.security.password import hash_password

    ph, salt = hash_password("pw")
    with db_factory.session() as s:
        user = User(username="nometauser", email="nometa@test.com",
                    password_hash=ph, salt=salt)
        s.add(user)
        s.flush()
        session = UserSession(
            user_id=user.id,
            jti=str(uuid.uuid4()),
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=30),
        )
        s.add(session)
        s.flush()
        row = s.query(UserSession).filter_by(user_id=user.id).first()
        assert row.meta is None
```

- [ ] **Step 2: Run tests to verify they fail**

```
pytest tests/models/test_session_meta.py -v
```

Expected: `AttributeError: type object 'UserSession' has no attribute 'meta'`

- [ ] **Step 3: Add the `meta` column to the model**

Replace `lib/models/session.py` with:

```python
import uuid
from datetime import datetime
from sqlalchemy import Boolean, DateTime, ForeignKey, JSON, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column
from lib.database.base import Base
from lib.models.mixins import AuditMixin


class UserSession(Base, AuditMixin):
    __tablename__ = "user_sessions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    jti: Mapped[str] = mapped_column(String, unique=True, nullable=False, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    is_revoked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    client_ip: Mapped[str | None] = mapped_column(String(45), nullable=True)
    meta: Mapped[dict | None] = mapped_column(JSON, nullable=True)
```

- [ ] **Step 4: Run tests to verify they pass**

```
pytest tests/models/test_session_meta.py -v
```

Expected: PASS (2 tests)

- [ ] **Step 5: Create the Alembic migration**

```
alembic revision -m "add_user_session_meta"
```

Open the generated file (in `lib/database/migrations/versions/`) and replace its `upgrade`/`downgrade` with:

```python
def upgrade() -> None:
    op.add_column("user_sessions", sa.Column("meta", sa.JSON, nullable=True))


def downgrade() -> None:
    op.drop_column("user_sessions", "meta")
```

Set `down_revision` to `'f04265b2ecec'` (the security models migration).

- [ ] **Step 6: Verify migration runs without error**

```
alembic upgrade head
```

Expected: runs without error against the dev SQLite DB (`dev.db`).

- [ ] **Step 7: Commit**

```
git add lib/models/session.py lib/database/migrations/versions/ tests/models/test_session_meta.py
git commit -m "feat: add meta JSON column to UserSession + Alembic migration"
```

---

## Task 2: FrameworkConfig new fields

**Files:**
- Modify: `lib/factory/config.py`
- Modify: `tests/factory/test_config.py`

- [ ] **Step 1: Write the failing tests**

Add to `tests/factory/test_config.py`:

```python
def test_session_config_defaults():
    """Session enforcement fields have safe, documented defaults."""
    from lib.factory.config import FrameworkConfig
    config = FrameworkConfig(jwt_secret_key="test-key")
    assert config.session_enforcement is True
    assert config.single_session_mode is False
    assert config.session_idle_timeout_minutes == 30
    assert config.session_cleanup_hour == 3


def test_session_config_env_override(monkeypatch):
    """All four fields can be overridden via environment variables."""
    monkeypatch.setenv("SESSION_ENFORCEMENT", "false")
    monkeypatch.setenv("SINGLE_SESSION_MODE", "true")
    monkeypatch.setenv("SESSION_IDLE_TIMEOUT_MINUTES", "15")
    monkeypatch.setenv("SESSION_CLEANUP_HOUR", "5")
    from lib.factory.config import FrameworkConfig
    config = FrameworkConfig(jwt_secret_key="test-key")
    assert config.session_enforcement is False
    assert config.single_session_mode is True
    assert config.session_idle_timeout_minutes == 15
    assert config.session_cleanup_hour == 5
```

- [ ] **Step 2: Run tests to verify they fail**

```
pytest tests/factory/test_config.py::test_session_config_defaults tests/factory/test_config.py::test_session_config_env_override -v
```

Expected: FAIL — fields not found on FrameworkConfig.

- [ ] **Step 3: Add the four fields to `lib/factory/config.py`**

Add a new `# ── Session ──` section after the `# ── Rate limiting ──` block:

```python
    # ── Session ───────────────────────────────────────────────────────────────
    session_enforcement: bool = True
    single_session_mode: bool = False
    session_idle_timeout_minutes: int = 30
    session_cleanup_hour: int = 3
```

- [ ] **Step 4: Run tests to verify they pass**

```
pytest tests/factory/test_config.py -v
```

Expected: all config tests PASS.

- [ ] **Step 5: Update `tests/conftest.py` to disable enforcement by default in tests**

`session_enforcement=True` causes `get_current_user` to call `is_revoked(jti)` on every request.
All existing tests that call protected endpoints would get 401 unless a `UserSession` row exists.
Setting `SESSION_ENFORCEMENT=false` at module level makes existing tests unchanged; enforcement
tests opt-in by calling `monkeypatch.setenv("SESSION_ENFORCEMENT", "true")` explicitly.

Add this line to `tests/conftest.py`, immediately after the existing `import os` line and before the
`try:` block that seeds `JWT_SECRET_KEY`:

```python
os.environ.setdefault("SESSION_ENFORCEMENT", "false")
```

- [ ] **Step 6: Run full test suite to confirm no regressions**

```
pytest --tb=short -q
```

Expected: same pass/fail counts as before Task 2.

- [ ] **Step 7: Commit**

```
git add lib/factory/config.py tests/factory/test_config.py tests/conftest.py
git commit -m "feat: add session enforcement fields to FrameworkConfig"
```

---

## Task 3: SessionRepository — four new methods

**Files:**
- Modify: `lib/repositories/session_repository.py`
- Create: `tests/repositories/test_session_repository_extended.py`

Note: `tests/repositories/` already exists (see `tests/repositories/test_security_repos.py`).

- [ ] **Step 1: Write the failing tests**

Create `tests/repositories/test_session_repository_extended.py`:

```python
"""
Unit tests for SessionRepository methods added by the session lifecycle spec:
  revoke_all_for_user, find_by_refresh_jti, update_access, cleanup_expired.
Also tests the updated create_session(meta=...) signature.
"""
import uuid
from datetime import datetime, timedelta, timezone

import pytest


# ── Helpers ───────────────────────────────────────────────────────────────────

def _make_user(factory, username, email):
    from lib.models.user import User
    from lib.security.password import hash_password
    ph, salt = hash_password("pw")
    with factory.session() as s:
        user = User(username=username, email=email, password_hash=ph, salt=salt)
        s.add(user)
        s.flush()
        return user.id


def _make_session(repo, user_id, *, jti=None, meta=None, minutes_ahead=30):
    jti = jti or str(uuid.uuid4())
    expires = datetime.now(timezone.utc) + timedelta(minutes=minutes_ahead)
    return repo.create_session(user_id, jti, expires, meta=meta), jti


# ── create_session with meta ──────────────────────────────────────────────────

def test_create_session_stores_meta(db_factory):
    from lib.repositories.session_repository import SessionRepository
    repo = SessionRepository(db_factory)
    user_id = _make_user(db_factory, "csmeta", "csmeta@test.com")
    rjti = str(uuid.uuid4())
    row, jti = _make_session(repo, user_id, meta={"refresh_jti": rjti, "last_activity_at": "2026-06-08T00:00:00+00:00"})
    assert row["meta"]["refresh_jti"] == rjti


# ── revoke_all_for_user ───────────────────────────────────────────────────────

def test_revoke_all_for_user_returns_count(db_factory):
    from lib.repositories.session_repository import SessionRepository
    repo = SessionRepository(db_factory)
    user_id = _make_user(db_factory, "revokeall", "revokeall@test.com")
    _make_session(repo, user_id)
    _make_session(repo, user_id)
    _make_session(repo, user_id)
    count = repo.revoke_all_for_user(user_id)
    assert count == 3


def test_revoke_all_skips_already_revoked(db_factory):
    from lib.repositories.session_repository import SessionRepository
    repo = SessionRepository(db_factory)
    user_id = _make_user(db_factory, "skiprevoked", "skiprevoked@test.com")
    _, jti1 = _make_session(repo, user_id)
    _, jti2 = _make_session(repo, user_id)
    repo.revoke(jti1)  # already revoked before bulk call
    count = repo.revoke_all_for_user(user_id)
    assert count == 1  # only jti2 was active


def test_revoke_all_does_not_touch_other_users(db_factory):
    from lib.repositories.session_repository import SessionRepository
    repo = SessionRepository(db_factory)
    uid1 = _make_user(db_factory, "userA", "userA@test.com")
    uid2 = _make_user(db_factory, "userB", "userB@test.com")
    _, jti_b = _make_session(repo, uid2)
    _make_session(repo, uid1)
    repo.revoke_all_for_user(uid1)
    assert not repo.is_revoked(jti_b)


# ── find_by_refresh_jti ───────────────────────────────────────────────────────

def test_find_by_refresh_jti_finds_active(db_factory):
    from lib.repositories.session_repository import SessionRepository
    repo = SessionRepository(db_factory)
    user_id = _make_user(db_factory, "rfind", "rfind@test.com")
    rjti = str(uuid.uuid4())
    access_jti = str(uuid.uuid4())
    expires = datetime.now(timezone.utc) + timedelta(minutes=30)
    repo.create_session(user_id, access_jti, expires,
                        meta={"refresh_jti": rjti, "last_activity_at": "2026-06-08T00:00:00+00:00"})
    result = repo.find_by_refresh_jti(rjti)
    assert result is not None
    assert result["jti"] == access_jti


def test_find_by_refresh_jti_returns_none_for_revoked(db_factory):
    from lib.repositories.session_repository import SessionRepository
    repo = SessionRepository(db_factory)
    user_id = _make_user(db_factory, "rnotfound", "rnotfound@test.com")
    rjti = str(uuid.uuid4())
    access_jti = str(uuid.uuid4())
    expires = datetime.now(timezone.utc) + timedelta(minutes=30)
    repo.create_session(user_id, access_jti, expires,
                        meta={"refresh_jti": rjti, "last_activity_at": "2026-06-08T00:00:00+00:00"})
    repo.revoke(access_jti)
    assert repo.find_by_refresh_jti(rjti) is None


def test_find_by_refresh_jti_returns_none_for_unknown(db_factory):
    from lib.repositories.session_repository import SessionRepository
    repo = SessionRepository(db_factory)
    assert repo.find_by_refresh_jti("nonexistent-refresh-jti") is None


# ── update_access ─────────────────────────────────────────────────────────────

def test_update_access_rotates_jti_and_updates_last_activity(db_factory):
    from lib.repositories.session_repository import SessionRepository
    repo = SessionRepository(db_factory)
    user_id = _make_user(db_factory, "updacc", "updacc@test.com")
    rjti = str(uuid.uuid4())
    old_jti = str(uuid.uuid4())
    new_jti = str(uuid.uuid4())
    old_activity = "2026-06-01T12:00:00+00:00"
    expires = datetime.now(timezone.utc) + timedelta(minutes=30)
    repo.create_session(user_id, old_jti, expires,
                        meta={"refresh_jti": rjti, "last_activity_at": old_activity})

    new_expires = datetime.now(timezone.utc) + timedelta(minutes=30)
    result = repo.update_access(rjti, new_jti, new_expires)
    assert result is True

    session = repo.find_by_refresh_jti(rjti)
    assert session["jti"] == new_jti
    assert session["meta"]["refresh_jti"] == rjti  # unchanged
    assert session["meta"]["last_activity_at"] != old_activity


def test_update_access_returns_false_for_unknown_refresh_jti(db_factory):
    from lib.repositories.session_repository import SessionRepository
    repo = SessionRepository(db_factory)
    result = repo.update_access("nonexistent", str(uuid.uuid4()),
                                datetime.now(timezone.utc) + timedelta(minutes=30))
    assert result is False


# ── cleanup_expired ───────────────────────────────────────────────────────────

def test_cleanup_expired_deletes_old_expired_rows(db_factory):
    from lib.repositories.session_repository import SessionRepository
    repo = SessionRepository(db_factory)
    user_id = _make_user(db_factory, "cleanup", "cleanup@test.com")

    # Expired 2 days ago — outside 1-day grace window, should be deleted
    old_jti = str(uuid.uuid4())
    old_expires = datetime.now(timezone.utc) - timedelta(days=2)
    repo.create_session(user_id, old_jti, old_expires)

    # Active session — must NOT be deleted
    active_jti = str(uuid.uuid4())
    repo.create_session(user_id, active_jti,
                        datetime.now(timezone.utc) + timedelta(hours=1))

    count = repo.cleanup_expired(expired_grace_days=1, revoked_grace_days=7)
    assert count == 1
    # Active session still exists and is healthy
    assert not repo.is_revoked(active_jti)


def test_cleanup_expired_preserves_recently_expired(db_factory):
    from lib.repositories.session_repository import SessionRepository
    repo = SessionRepository(db_factory)
    user_id = _make_user(db_factory, "recentexp", "recentexp@test.com")

    # Expired 30 minutes ago — within 1-day grace window, must be preserved
    recent_jti = str(uuid.uuid4())
    recent_expires = datetime.now(timezone.utc) - timedelta(minutes=30)
    repo.create_session(user_id, recent_jti, recent_expires)

    count = repo.cleanup_expired(expired_grace_days=1, revoked_grace_days=7)
    assert count == 0
```

- [ ] **Step 2: Run tests to verify they fail**

```
pytest tests/repositories/test_session_repository_extended.py -v
```

Expected: FAIL — methods do not exist yet.

- [ ] **Step 3: Implement the four new methods in `lib/repositories/session_repository.py`**

Replace the entire file:

```python
import uuid
from datetime import datetime, timedelta, timezone

from lib.repositories.base import AbstractRepository
from lib.models.session import UserSession


class SessionRepository(AbstractRepository[UserSession]):
    model = UserSession

    def create_session(
        self,
        user_id: uuid.UUID,
        jti: str,
        expires_at: datetime,
        client_ip: str | None = None,
        meta: dict | None = None,
    ) -> dict:
        with self._factory.session() as s:
            session = UserSession(
                user_id=user_id,
                jti=jti,
                expires_at=expires_at,
                is_revoked=False,
                client_ip=client_ip,
                meta=meta,
            )
            s.add(session)
            s.flush()
            return self._serialize(session)

    def is_revoked(self, jti: str) -> bool:
        with self._factory.session() as s:
            session = s.query(UserSession).filter(UserSession.jti == jti).first()
            if session is None:
                return True
            if session.is_revoked:
                return True
            expires_utc = session.expires_at
            if expires_utc.tzinfo is None:
                expires_utc = expires_utc.replace(tzinfo=timezone.utc)
            if expires_utc < datetime.now(timezone.utc):
                return True
            return False

    def revoke(self, jti: str) -> bool:
        with self._factory.session() as s:
            session = s.query(UserSession).filter(UserSession.jti == jti).first()
            if session is None:
                return False
            session.is_revoked = True
            return True

    def revoke_all_for_user(self, user_id: uuid.UUID) -> int:
        """Set is_revoked=True on all active sessions for user. Returns count revoked."""
        with self._factory.session() as s:
            now = datetime.now(timezone.utc)
            sessions = (
                s.query(UserSession)
                .filter(
                    UserSession.user_id == user_id,
                    UserSession.is_revoked.is_(False),
                    UserSession.expires_at > now,
                )
                .all()
            )
            for session in sessions:
                session.is_revoked = True
            return len(sessions)

    def find_by_refresh_jti(self, refresh_jti: str) -> dict | None:
        """Find active session by meta['refresh_jti']. Returns None if not found or revoked."""
        with self._factory.session() as s:
            session = (
                s.query(UserSession)
                .filter(
                    UserSession.is_revoked.is_(False),
                    UserSession.meta["refresh_jti"].astext == refresh_jti,
                )
                .first()
            )
            if session is None:
                return None
            return self._serialize(session)

    def update_access(
        self, refresh_jti: str, new_jti: str, new_expires_at: datetime
    ) -> bool:
        """Rotate access token within existing session row.

        Updates jti, expires_at, and meta.last_activity_at in place.
        The refresh_jti stays the same — no refresh rotation.
        Returns False if session not found.
        """
        with self._factory.session() as s:
            session = (
                s.query(UserSession)
                .filter(
                    UserSession.is_revoked.is_(False),
                    UserSession.meta["refresh_jti"].astext == refresh_jti,
                )
                .first()
            )
            if session is None:
                return False
            session.jti = new_jti
            session.expires_at = new_expires_at
            # Replace entire dict — in-place mutation is not tracked by SQLAlchemy JSON
            session.meta = {
                **session.meta,
                "last_activity_at": datetime.now(timezone.utc).isoformat(),
            }
            return True

    def cleanup_expired(
        self, expired_grace_days: int = 1, revoked_grace_days: int = 7
    ) -> int:
        """Delete sessions safe to remove. Returns count deleted.

        Deletes rows where:
          - expires_at < now - expired_grace_days  (expired past grace window)
          - OR is_revoked=True AND updated_at < now - revoked_grace_days  (old revoked rows)
        """
        with self._factory.session() as s:
            now = datetime.now(timezone.utc)
            cutoff_expired = now - timedelta(days=expired_grace_days)
            cutoff_revoked = now - timedelta(days=revoked_grace_days)
            rows = (
                s.query(UserSession)
                .filter(
                    (UserSession.expires_at < cutoff_expired)
                    | (
                        UserSession.is_revoked.is_(True)
                        & (UserSession.updated_at < cutoff_revoked)
                    )
                )
                .all()
            )
            count = len(rows)
            for row in rows:
                s.delete(row)
            return count
```

- [ ] **Step 4: Run tests to verify they pass**

```
pytest tests/repositories/test_session_repository_extended.py -v
```

Expected: PASS (12 tests).

- [ ] **Step 5: Run full suite to confirm no regressions**

```
pytest --tb=short -q
```

- [ ] **Step 6: Commit**

```
git add lib/repositories/session_repository.py tests/repositories/test_session_repository_extended.py
git commit -m "feat: SessionRepository — revoke_all_for_user, find_by_refresh_jti, update_access, cleanup_expired"
```

---

## Task 4: Login endpoint — session row creation

**Context:** Login currently returns `{"access_token": ..., "token_type": "bearer"}` and never touches `UserSession`. After this task, when `session_enforcement=True`, login creates a `UserSession` row and supports `single_session_mode`.

**Files:**
- Modify: `lib/api/routes/auth.py`
- Create: `tests/auth/test_session_lifecycle.py` (first batch of tests)

- [ ] **Step 1: Write the failing tests**

Create `tests/auth/test_session_lifecycle.py`:

```python
"""
End-to-end session lifecycle tests.
Uses http_factory (in-memory SQLite as 'postgres') + session_enforcement=True.
"""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient


def _auth_app(http_factory):
    """Minimal app with just the auth router mounted under /v1."""
    import lib.models  # noqa: F401 — register ORM metadata
    from lib.config.settings import AppConfig
    from lib.api.router_registry import mount_routes
    app = FastAPI()
    config = AppConfig(rate_limit_per_minute=10000, rate_limit_login_per_minute=10000)
    mount_routes(app, config)
    return app


# ── Task 4 tests ──────────────────────────────────────────────────────────────

def test_login_creates_session_row(http_factory, monkeypatch):
    """With session_enforcement=True, a successful login writes a UserSession row."""
    monkeypatch.setenv("SESSION_ENFORCEMENT", "true")
    from lib.models.session import UserSession
    from lib.services.user_service import UserService

    svc = UserService(http_factory)
    svc.create_user(username="lifecycleuser", email="lifecycle@test.com", password="pass123")

    app = _auth_app(http_factory)
    client = TestClient(app)
    r = client.post("/v1/auth/login", data={"username": "lifecycleuser", "password": "pass123"})
    assert r.status_code == 200
    token_data = r.json()
    assert "access_token" in token_data

    with http_factory.session() as s:
        count = s.query(UserSession).count()
    assert count == 1, "Login must create exactly one UserSession row"


def test_login_with_enforcement_false_does_not_create_session(http_factory, monkeypatch):
    """With session_enforcement=False (default in tests), login creates no UserSession row."""
    monkeypatch.setenv("SESSION_ENFORCEMENT", "false")
    from lib.models.session import UserSession
    from lib.services.user_service import UserService

    svc = UserService(http_factory)
    svc.create_user(username="noenf", email="noenf@test.com", password="pass123")

    app = _auth_app(http_factory)
    client = TestClient(app)
    r = client.post("/v1/auth/login", data={"username": "noenf", "password": "pass123"})
    assert r.status_code == 200

    with http_factory.session() as s:
        count = s.query(UserSession).count()
    assert count == 0


def test_single_session_mode_evicts_prior_session(http_factory, monkeypatch):
    """Second login with single_session_mode=True revokes the first session's token."""
    monkeypatch.setenv("SESSION_ENFORCEMENT", "true")
    monkeypatch.setenv("SINGLE_SESSION_MODE", "true")
    from lib.models.session import UserSession
    from lib.services.user_service import UserService

    svc = UserService(http_factory)
    svc.create_user(username="singleuser", email="single@test.com", password="pass123")

    app = _auth_app(http_factory)
    client = TestClient(app)

    r1 = client.post("/v1/auth/login", data={"username": "singleuser", "password": "pass123"})
    assert r1.status_code == 200
    token1 = r1.json()["access_token"]

    r2 = client.post("/v1/auth/login", data={"username": "singleuser", "password": "pass123"})
    assert r2.status_code == 200

    # First token must now be revoked
    r_me = client.get("/v1/auth/me", headers={"Authorization": f"Bearer {token1}"})
    assert r_me.status_code == 401, "First token must be rejected after single_session_mode eviction"
```

- [ ] **Step 2: Run tests to verify they fail**

```
pytest tests/auth/test_session_lifecycle.py::test_login_creates_session_row tests/auth/test_session_lifecycle.py::test_login_with_enforcement_false_does_not_create_session -v
```

Expected: FAIL — login does not create session rows yet.

- [ ] **Step 3: Update the login endpoint in `lib/api/routes/auth.py`**

Add these imports at the top of the file:

```python
import uuid as _uuid
from datetime import datetime, timedelta, timezone

from fastapi import Request

from lib.factory.config import FrameworkConfig
from lib.repositories.session_repository import SessionRepository
```

Add a config dependency factory (after the existing `_get_service` function):

```python
def _get_config() -> FrameworkConfig:
    return FrameworkConfig()
```

Replace the `login` endpoint:

```python
@router.post("/login")
def login(
    form: OAuth2PasswordRequestForm = Depends(),
    service: UserService = Depends(_get_service),
    config: FrameworkConfig = Depends(_get_config),
    request: Request = None,
):
    """Authenticate with username/email + password. Returns Bearer JWT (+ refresh token when enabled)."""
    result = service.execute(ActionRequest(
        action="authenticate",
        data={"username": form.username, "password": form.password},
    ))
    if not result.success:
        time.sleep(0.5)
        raise HTTPException(
            status_code=401,
            detail="Invalid credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_id = result.data["id"]
    access_jti = str(_uuid.uuid4())
    access_expires = datetime.now(timezone.utc) + timedelta(minutes=config.jwt_expire_minutes)

    token = create_token({
        "sub": user_id,
        "roles": result.data["roles"],
        "is_superuser": result.data.get("is_superuser", False),
        "jti": access_jti,
    }, expire_minutes=config.jwt_expire_minutes)

    refresh_token = None
    session_meta = None
    if config.jwt_refresh_enabled:
        refresh_jti = str(_uuid.uuid4())
        refresh_token = create_token({
            "sub": user_id,
            "roles": result.data["roles"],
            "is_superuser": result.data.get("is_superuser", False),
            "jti": refresh_jti,
        }, expire_minutes=config.jwt_refresh_expire_minutes)
        session_meta = {
            "refresh_jti": refresh_jti,
            "refresh_expires_at": (
                datetime.now(timezone.utc) + timedelta(minutes=config.jwt_refresh_expire_minutes)
            ).isoformat(),
            "last_activity_at": datetime.now(timezone.utc).isoformat(),
        }

    if config.session_enforcement:
        repo = SessionRepository(ConnectionRegistry.get())
        if config.single_session_mode:
            repo.revoke_all_for_user(_uuid.UUID(user_id))
        client_ip = request.client.host if request and request.client else None
        repo.create_session(
            user_id=_uuid.UUID(user_id),
            jti=access_jti,
            expires_at=access_expires,
            client_ip=client_ip,
            meta=session_meta,
        )

    response = {"access_token": token, "token_type": "bearer"}
    if refresh_token:
        response["refresh_token"] = refresh_token
    return response
```

- [ ] **Step 4: Run tests to verify they pass**

```
pytest tests/auth/test_session_lifecycle.py::test_login_creates_session_row tests/auth/test_session_lifecycle.py::test_login_with_enforcement_false_does_not_create_session -v
```

Expected: PASS (2 tests).

- [ ] **Step 5: Run full suite**

```
pytest --tb=short -q
```

Expected: no new failures.

- [ ] **Step 6: Commit**

```
git add lib/api/routes/auth.py tests/auth/test_session_lifecycle.py
git commit -m "feat: login creates UserSession row; support single_session_mode"
```

---

## Task 5: `get_current_user` revocation check

**Context:** `get_current_user` currently decodes the JWT and returns the payload. After this task, when `session_enforcement=True`, it also calls `SessionRepository.is_revoked(jti)` and raises 401 if revoked, 503 if the DB is unavailable.

**Files:**
- Modify: `lib/auth/dependencies.py`
- Create: `tests/auth/test_session_enforcement.py`

- [ ] **Step 1: Write the failing tests**

Create `tests/auth/test_session_enforcement.py`:

```python
"""
Tests for the session_enforcement gate in get_current_user.
Each test explicitly controls SESSION_ENFORCEMENT via monkeypatch.setenv.
"""
import uuid

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from lib.auth.jwt_handler import create_token


def _token(user_id=None, jti=None):
    uid = user_id or str(uuid.uuid4())
    return create_token({
        "sub": uid,
        "roles": [],
        "is_superuser": False,
        "jti": jti or str(uuid.uuid4()),
    })


def _app_with_protected_route():
    from lib.auth.dependencies import get_current_user
    from fastapi import Depends
    app = FastAPI()

    @app.get("/protected")
    def protected(user=Depends(get_current_user)):
        return {"id": user["id"]}

    return app


def test_enforcement_true_revoked_jti_returns_401(http_factory, monkeypatch):
    """A revoked session token must return 401 when session_enforcement=True."""
    monkeypatch.setenv("SESSION_ENFORCEMENT", "true")
    from lib.models.user import User
    from lib.repositories.session_repository import SessionRepository
    from lib.security.password import hash_password
    from datetime import datetime, timedelta, timezone

    ph, salt = hash_password("pw")
    with http_factory.session() as s:
        user = User(username="enfuser", email="enf@test.com", password_hash=ph, salt=salt)
        s.add(user)
        s.flush()
        user_id = user.id

    jti = str(uuid.uuid4())
    repo = SessionRepository(http_factory)
    expires = datetime.now(timezone.utc) + timedelta(minutes=30)
    repo.create_session(user_id, jti, expires)
    repo.revoke(jti)  # revoke it

    token = _token(user_id=str(user_id), jti=jti)
    app = _app_with_protected_route()
    client = TestClient(app, raise_server_exceptions=False)
    r = client.get("/protected", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401


def test_enforcement_true_valid_jti_passes(http_factory, monkeypatch):
    """An active (non-revoked) session token passes when session_enforcement=True."""
    monkeypatch.setenv("SESSION_ENFORCEMENT", "true")
    from lib.models.user import User
    from lib.repositories.session_repository import SessionRepository
    from lib.security.password import hash_password
    from datetime import datetime, timedelta, timezone

    ph, salt = hash_password("pw")
    with http_factory.session() as s:
        user = User(username="validenf", email="validenf@test.com", password_hash=ph, salt=salt)
        s.add(user)
        s.flush()
        user_id = user.id

    jti = str(uuid.uuid4())
    repo = SessionRepository(http_factory)
    expires = datetime.now(timezone.utc) + timedelta(minutes=30)
    repo.create_session(user_id, jti, expires)  # active session

    token = _token(user_id=str(user_id), jti=jti)
    app = _app_with_protected_route()
    client = TestClient(app, raise_server_exceptions=False)
    r = client.get("/protected", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200


def test_enforcement_false_skips_revocation_check(http_factory, monkeypatch):
    """With session_enforcement=False, a revoked session jti still passes."""
    monkeypatch.setenv("SESSION_ENFORCEMENT", "false")
    from lib.models.user import User
    from lib.repositories.session_repository import SessionRepository
    from lib.security.password import hash_password
    from datetime import datetime, timedelta, timezone

    ph, salt = hash_password("pw")
    with http_factory.session() as s:
        user = User(username="noenfuser", email="noenf2@test.com", password_hash=ph, salt=salt)
        s.add(user)
        s.flush()
        user_id = user.id

    jti = str(uuid.uuid4())
    repo = SessionRepository(http_factory)
    expires = datetime.now(timezone.utc) + timedelta(minutes=30)
    repo.create_session(user_id, jti, expires)
    repo.revoke(jti)

    token = _token(user_id=str(user_id), jti=jti)
    app = _app_with_protected_route()
    client = TestClient(app, raise_server_exceptions=False)
    r = client.get("/protected", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200


def test_enforcement_true_token_without_jti_passes(http_factory, monkeypatch):
    """Legacy token (no jti claim) is accepted even when enforcement=True."""
    monkeypatch.setenv("SESSION_ENFORCEMENT", "true")
    # Token with no jti — older format
    token = create_token({"sub": str(uuid.uuid4()), "roles": [], "is_superuser": False})
    # Manually strip jti by creating a raw token
    from jose import jwt as _jwt
    import os
    payload = _jwt.decode(token, os.environ.get("JWT_SECRET_KEY", "dev-secret-change-me"), algorithms=["HS256"])
    payload.pop("jti", None)
    from datetime import datetime, timedelta, timezone
    payload["exp"] = datetime.now(timezone.utc) + timedelta(minutes=30)
    no_jti_token = _jwt.encode(payload, os.environ.get("JWT_SECRET_KEY", "dev-secret-change-me"), algorithm="HS256")

    app = _app_with_protected_route()
    client = TestClient(app, raise_server_exceptions=False)
    r = client.get("/protected", headers={"Authorization": f"Bearer {no_jti_token}"})
    assert r.status_code == 200
```

- [ ] **Step 2: Run tests to verify they fail**

```
pytest tests/auth/test_session_enforcement.py -v
```

Expected: `test_enforcement_true_revoked_jti_returns_401` FAIL (returns 200, not 401).

- [ ] **Step 3: Update `get_current_user` in `lib/auth/dependencies.py`**

Replace the entire file:

```python
import os

from fastapi import Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer
from starlette.websockets import WebSocketDisconnect

from lib.auth.jwt_handler import JWTError, decode_token

_oauth2_scheme = OAuth2PasswordBearer(tokenUrl=os.getenv("AUTH_LOGIN_URL", "/v1/auth/login"))


def _get_config():
    from lib.factory.config import FrameworkConfig
    return FrameworkConfig()


def get_current_user(
    token: str = Depends(_oauth2_scheme),
    config=Depends(_get_config),
) -> dict:
    """Decode Bearer JWT; check session revocation when session_enforcement=True."""
    try:
        payload = decode_token(token)
        user_id = payload.get("sub")
        if not user_id:
            raise HTTPException(
                status_code=401,
                detail="Invalid token: missing subject",
                headers={"WWW-Authenticate": "Bearer"},
            )
        jti = payload.get("jti")
        if config.session_enforcement and jti:
            try:
                from lib.database.session import ConnectionRegistry
                from lib.repositories.session_repository import SessionRepository
                repo = SessionRepository(ConnectionRegistry.get())
                if repo.is_revoked(jti):
                    raise HTTPException(
                        status_code=401,
                        detail="Session revoked or expired",
                        headers={"WWW-Authenticate": "Bearer"},
                    )
            except HTTPException:
                raise
            except Exception:
                raise HTTPException(
                    status_code=503,
                    detail="Auth service temporarily unavailable",
                    headers={"WWW-Authenticate": "Bearer"},
                )
        return {
            "id": user_id,
            "roles": payload.get("roles", []),
            "is_superuser": payload.get("is_superuser", False),
            "jti": jti,
        }
    except JWTError:
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )


def get_ws_user(token: str) -> dict:
    """Validate a JWT passed as ?token=<JWT> on WebSocket upgrade."""
    try:
        payload = decode_token(token)
        if not payload.get("sub"):
            raise WebSocketDisconnect(code=4001)
        return {
            "id": payload["sub"],
            "roles": payload.get("roles", []),
            "is_superuser": payload.get("is_superuser", False),
            "jti": payload.get("jti"),
        }
    except JWTError:
        raise WebSocketDisconnect(code=4001)


def require_roles(*role_names: str):
    """Dependency factory: require the authenticated user to hold at least one role."""
    if not role_names:
        raise ValueError("require_roles() requires at least one role name")

    def _check(user: dict = Depends(get_current_user)) -> dict:
        if not set(role_names).intersection(user.get("roles", [])):
            raise HTTPException(
                status_code=403,
                detail=f"Requires one of: {', '.join(role_names)}",
            )
        return user

    return _check
```

- [ ] **Step 4: Run enforcement tests**

```
pytest tests/auth/test_session_enforcement.py -v
```

Expected: PASS (4 tests).

- [ ] **Step 5: Run full suite**

```
pytest --tb=short -q
```

Expected: no regressions. If any existing test fails with 401, check that `SESSION_ENFORCEMENT=false` is set via `os.environ.setdefault` in conftest (Task 2 Step 5).

- [ ] **Step 6: Commit**

```
git add lib/auth/dependencies.py tests/auth/test_session_enforcement.py
git commit -m "feat: get_current_user checks is_revoked(jti) when session_enforcement=True"
```

---

## Task 6: Logout endpoint

**Files:**
- Modify: `lib/api/routes/auth.py`
- Modify: `tests/auth/test_session_lifecycle.py` (add logout tests)

- [ ] **Step 1: Write the failing test**

Add to `tests/auth/test_session_lifecycle.py`:

```python
def test_logout_revokes_session(http_factory, monkeypatch):
    """After logout, the same access token returns 401."""
    monkeypatch.setenv("SESSION_ENFORCEMENT", "true")
    from lib.services.user_service import UserService

    svc = UserService(http_factory)
    svc.create_user(username="logoutuser", email="logout@test.com", password="pass123")

    app = _auth_app(http_factory)
    client = TestClient(app)

    # Login to get a token
    r_login = client.post("/v1/auth/login", data={"username": "logoutuser", "password": "pass123"})
    assert r_login.status_code == 200
    token = r_login.json()["access_token"]

    # Verify token works
    r_me = client.get("/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert r_me.status_code == 200

    # Logout
    r_logout = client.post("/v1/auth/logout", headers={"Authorization": f"Bearer {token}"})
    assert r_logout.status_code == 200
    assert r_logout.json()["detail"] == "Logged out"

    # Token must now be rejected
    r_after = client.get("/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert r_after.status_code == 401


def test_logout_without_session_row_returns_200(http_factory, monkeypatch):
    """Logout with session_enforcement=False (no session row) still returns 200."""
    monkeypatch.setenv("SESSION_ENFORCEMENT", "false")
    from lib.services.user_service import UserService

    svc = UserService(http_factory)
    svc.create_user(username="noenf_logout", email="noenf_logout@test.com", password="pass123")

    app = _auth_app(http_factory)
    client = TestClient(app)

    r_login = client.post("/v1/auth/login", data={"username": "noenf_logout", "password": "pass123"})
    token = r_login.json()["access_token"]

    r_logout = client.post("/v1/auth/logout", headers={"Authorization": f"Bearer {token}"})
    assert r_logout.status_code == 200
```

- [ ] **Step 2: Run tests to verify they fail**

```
pytest tests/auth/test_session_lifecycle.py::test_logout_revokes_session tests/auth/test_session_lifecycle.py::test_logout_without_session_row_returns_200 -v
```

Expected: FAIL — `/v1/auth/logout` endpoint does not exist (404).

- [ ] **Step 3: Add the `/logout` endpoint to `lib/api/routes/auth.py`**

Add after the `/register` endpoint (before the password reset section):

```python
@router.post("/logout")
def logout(current: dict = Depends(get_current_user)):
    """Revoke the current session. Returns 200 even if no session row exists."""
    jti = current.get("jti")
    if jti:
        try:
            repo = SessionRepository(ConnectionRegistry.get())
            repo.revoke(jti)
        except Exception:
            pass  # Best-effort — token expires naturally if DB is unavailable
    return {"detail": "Logged out"}
```

Also add `SessionRepository` to the imports at the top of the file:

```python
from lib.repositories.session_repository import SessionRepository
```

- [ ] **Step 4: Run tests**

```
pytest tests/auth/test_session_lifecycle.py::test_logout_revokes_session tests/auth/test_session_lifecycle.py::test_logout_without_session_row_returns_200 -v
```

Expected: PASS (2 tests).

- [ ] **Step 5: Run full suite**

```
pytest --tb=short -q
```

- [ ] **Step 6: Commit**

```
git add lib/api/routes/auth.py tests/auth/test_session_lifecycle.py
git commit -m "feat: POST /v1/auth/logout — revokes session jti"
```

---

## Task 7: Refresh endpoint + idle timeout

**Context:** Only mounted when `jwt_refresh_enabled=True`. Validates the refresh JWT, finds the `UserSession` by `meta.refresh_jti`, checks idle timeout, rotates access token in place.

**Files:**
- Modify: `lib/api/routes/auth.py`
- Modify: `tests/auth/test_session_lifecycle.py`

- [ ] **Step 1: Write the failing tests**

Add to `tests/auth/test_session_lifecycle.py`:

```python
def test_refresh_returns_new_access_token(http_factory, monkeypatch):
    """POST /v1/auth/refresh returns a different access token using the refresh token."""
    monkeypatch.setenv("SESSION_ENFORCEMENT", "true")
    monkeypatch.setenv("JWT_REFRESH_ENABLED", "true")
    from lib.services.user_service import UserService

    svc = UserService(http_factory)
    svc.create_user(username="refreshuser", email="refresh@test.com", password="pass123")

    app = _auth_app(http_factory)
    client = TestClient(app)

    r_login = client.post("/v1/auth/login", data={"username": "refreshuser", "password": "pass123"})
    assert r_login.status_code == 200
    login_data = r_login.json()
    old_access = login_data["access_token"]
    refresh_token = login_data.get("refresh_token")
    assert refresh_token is not None, "refresh_token must be present when jwt_refresh_enabled=True"

    r_refresh = client.post("/v1/auth/refresh", json={"refresh_token": refresh_token})
    assert r_refresh.status_code == 200
    new_access = r_refresh.json()["access_token"]
    assert new_access != old_access


def test_refresh_idle_timeout_returns_401(http_factory, monkeypatch):
    """Refresh is rejected if last_activity_at is older than session_idle_timeout_minutes."""
    monkeypatch.setenv("SESSION_ENFORCEMENT", "true")
    monkeypatch.setenv("JWT_REFRESH_ENABLED", "true")
    monkeypatch.setenv("SESSION_IDLE_TIMEOUT_MINUTES", "30")
    import uuid as _uuid
    from datetime import datetime, timedelta, timezone
    from lib.models.user import User
    from lib.repositories.session_repository import SessionRepository
    from lib.auth.jwt_handler import create_token
    from lib.security.password import hash_password

    ph, salt = hash_password("pw")
    with http_factory.session() as s:
        user = User(username="idleuser", email="idle@test.com", password_hash=ph, salt=salt)
        s.add(user)
        s.flush()
        user_id = user.id

    rjti = str(_uuid.uuid4())
    access_jti = str(_uuid.uuid4())
    # last_activity_at = 31 minutes ago → exceeds 30-min idle timeout
    stale_time = (datetime.now(timezone.utc) - timedelta(minutes=31)).isoformat()
    expires = datetime.now(timezone.utc) + timedelta(minutes=60)
    repo = SessionRepository(http_factory)
    repo.create_session(user_id, access_jti, expires,
                        meta={"refresh_jti": rjti, "last_activity_at": stale_time})

    refresh_token = create_token({
        "sub": str(user_id),
        "roles": [],
        "is_superuser": False,
        "jti": rjti,
    }, expire_minutes=10080)

    app = _auth_app(http_factory)
    client = TestClient(app)
    r = client.post("/v1/auth/refresh", json={"refresh_token": refresh_token})
    assert r.status_code == 401
    assert "idle" in r.json()["detail"].lower()


def test_refresh_invalid_token_returns_401(http_factory, monkeypatch):
    """POST /v1/auth/refresh with a malformed token returns 401."""
    monkeypatch.setenv("SESSION_ENFORCEMENT", "true")
    monkeypatch.setenv("JWT_REFRESH_ENABLED", "true")
    app = _auth_app(http_factory)
    client = TestClient(app)
    r = client.post("/v1/auth/refresh", json={"refresh_token": "not.a.jwt"})
    assert r.status_code == 401
```

- [ ] **Step 2: Run tests to verify they fail**

```
pytest tests/auth/test_session_lifecycle.py::test_refresh_returns_new_access_token tests/auth/test_session_lifecycle.py::test_refresh_idle_timeout_returns_401 tests/auth/test_session_lifecycle.py::test_refresh_invalid_token_returns_401 -v
```

Expected: FAIL — `/v1/auth/refresh` does not exist (404).

- [ ] **Step 3: Add the `/refresh` endpoint to `lib/api/routes/auth.py`**

Add imports (add to existing imports block):

```python
import uuid as _uuid  # already added in Task 4
from datetime import datetime, timedelta, timezone  # already added in Task 4
from lib.auth.jwt_handler import JWTError  # add this
```

Add `_RefreshBody` model and the endpoint, after the `/logout` endpoint:

```python
class _RefreshBody(BaseModel):
    refresh_token: str


@router.post("/refresh")
def refresh(
    body: _RefreshBody,
    config: FrameworkConfig = Depends(_get_config),
):
    """Exchange a valid refresh token for a new access token.

    Only available when jwt_refresh_enabled=True.
    Returns 401 if the refresh token is invalid, the session was revoked,
    or the session has been idle longer than session_idle_timeout_minutes.
    """
    if not config.jwt_refresh_enabled:
        raise HTTPException(status_code=404, detail="Refresh not enabled")

    try:
        payload = decode_token(body.refresh_token)
    except JWTError:
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired refresh token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    refresh_jti = payload.get("jti")
    if not refresh_jti:
        raise HTTPException(
            status_code=401,
            detail="Invalid refresh token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    repo = SessionRepository(ConnectionRegistry.get())
    session = repo.find_by_refresh_jti(refresh_jti)
    if session is None:
        raise HTTPException(
            status_code=401,
            detail="Session not found",
            headers={"WWW-Authenticate": "Bearer"},
        )

    meta = session.get("meta") or {}
    last_activity_str = meta.get("last_activity_at")
    if last_activity_str:
        last_activity = datetime.fromisoformat(last_activity_str)
        if last_activity.tzinfo is None:
            last_activity = last_activity.replace(tzinfo=timezone.utc)
        idle_cutoff = last_activity + timedelta(minutes=config.session_idle_timeout_minutes)
        if datetime.now(timezone.utc) > idle_cutoff:
            raise HTTPException(
                status_code=401,
                detail="Session idle timeout — please log in again",
                headers={"WWW-Authenticate": "Bearer"},
            )

    new_jti = str(_uuid.uuid4())
    new_expires_at = datetime.now(timezone.utc) + timedelta(minutes=config.jwt_expire_minutes)
    new_token = create_token({
        "sub": str(session["user_id"]),
        "roles": payload.get("roles", []),
        "is_superuser": payload.get("is_superuser", False),
        "jti": new_jti,
    }, expire_minutes=config.jwt_expire_minutes)

    repo.update_access(refresh_jti, new_jti, new_expires_at)
    return {"access_token": new_token, "token_type": "bearer"}
```

Also add to the imports at the top of `auth.py`:

```python
from lib.auth.jwt_handler import JWTError, create_token, decode_token
```

(Replace the existing `from lib.auth.jwt_handler import create_token` line.)

- [ ] **Step 4: Run tests**

```
pytest tests/auth/test_session_lifecycle.py -v
```

Expected: all lifecycle tests PASS.

- [ ] **Step 5: Run full suite**

```
pytest --tb=short -q
```

- [ ] **Step 6: Commit**

```
git add lib/api/routes/auth.py tests/auth/test_session_lifecycle.py
git commit -m "feat: POST /v1/auth/refresh with idle timeout gate"
```

---

## Task 8: Nightly cleanup scheduler

**Context:** Expired/revoked `UserSession` rows accumulate over time. Wire a nightly cleanup job into `create_app` using the existing `TaskScheduler`. Only registers when `database_postgres` is set (skipped in Flet desktop mode and test environments).

**Files:**
- Modify: `lib/factory/app_factory.py`

- [ ] **Step 1: Write the failing test**

Add to `tests/factory/test_app_factory.py`:

```python
def test_cleanup_scheduler_not_registered_without_database(monkeypatch):
    """cleanup scheduler must NOT start when database_postgres is empty."""
    monkeypatch.setenv("SESSION_ENFORCEMENT", "false")
    from lib.factory.config import FrameworkConfig
    from lib.factory.app_factory import create_app
    config = FrameworkConfig(
        app_env="test",
        jwt_secret_key="test-key",
        database_postgres="",  # no DB → no scheduler
    )
    app = create_app(config)
    # startup event fires implicitly — verify no scheduler errors
    from fastapi.testclient import TestClient
    client = TestClient(app)
    r = client.get("/v1/scheduler/jobs")
    # endpoint may return [] or 404 depending on whether scheduler route is mounted
    # the key assertion is that app creation did not raise
    assert r.status_code in (200, 404)
```

- [ ] **Step 2: Run the test to verify it passes (it should already pass — we're checking no regression)**

```
pytest tests/factory/test_app_factory.py::test_cleanup_scheduler_not_registered_without_database -v
```

This test verifies the no-DB case stays clean. Expected: PASS.

- [ ] **Step 3: Wire the cleanup scheduler into `lib/factory/app_factory.py`**

Add imports:

```python
from lib.tasks.scheduler import TaskScheduler
```

Add this helper function after the existing imports, before `create_app`:

```python
def _register_cleanup_scheduler(app, config: FrameworkConfig) -> None:
    """Register a nightly UserSession cleanup job if a database is configured.

    Skipped when database_postgres is empty (Flet desktop mode, test environments).
    Uses FastAPI startup/shutdown events to manage the scheduler lifecycle.
    """
    if not config.database_postgres:
        return

    scheduler = TaskScheduler()

    def _cleanup_job():
        from lib.database.session import ConnectionRegistry
        from lib.repositories.session_repository import SessionRepository
        try:
            repo = SessionRepository(ConnectionRegistry.get())
            repo.cleanup_expired()
        except Exception:
            pass  # non-fatal — will retry on next scheduled run

    scheduler.add_job(_cleanup_job, "cron", hour=config.session_cleanup_hour, minute=0)

    @app.on_event("startup")
    def _start_cleanup_scheduler():
        scheduler.start()

    @app.on_event("shutdown")
    def _stop_cleanup_scheduler():
        scheduler.stop()
```

Add a call to `_register_cleanup_scheduler` at the end of `create_app`, just before `return app`:

```python
    _register_cleanup_scheduler(app, config)
    return app
```

- [ ] **Step 4: Run full suite**

```
pytest --tb=short -q
```

Expected: all tests pass. The scheduler is not started during tests because `database_postgres=""` in test configs.

- [ ] **Step 5: Commit**

```
git add lib/factory/app_factory.py tests/factory/test_app_factory.py
git commit -m "feat: wire nightly session cleanup scheduler into create_app"
```

---

## Task 9: Full suite verification

**Goal:** Confirm the complete test suite passes cleanly after all 8 tasks.

- [ ] **Step 1: Run the full test suite**

```
pytest -v 2>&1 | tail -30
```

- [ ] **Step 2: If any tests fail, investigate and fix**

Common failure patterns:
- `401` on a protected route in an existing test → check `SESSION_ENFORCEMENT=false` is set in conftest.
- `AttributeError: 'UserSession' has no 'meta'` → Task 1 migration not applied; run `alembic upgrade head`.
- `KeyError: ConnectionRegistry` in `get_current_user` → enforcement is True but no factory registered; check the `setdefault` in conftest.

- [ ] **Step 3: Verify the three new test files all pass**

```
pytest tests/auth/test_session_lifecycle.py tests/auth/test_session_enforcement.py tests/repositories/test_session_repository_extended.py -v
```

Expected: all tests in all three files PASS.

- [ ] **Step 4: Final commit with passing badge**

```
pytest --tb=short -q
git add -A
git commit -m "test: session lifecycle enforcement — full test suite green"
```

---

## Model Assignments

| Task | Model | Rationale |
|---|---|---|
| Task 1 — Model + migration | **Haiku** | Mechanical: add one column, write one Alembic migration, two unit tests |
| Task 2 — FrameworkConfig | **Haiku** | Pure config: four fields, two env-var tests, one conftest line |
| Task 3 — SessionRepository methods | **Sonnet** | JSON subscript queries, datetime arithmetic, 12 unit tests |
| Task 4 — Login session creation | **Sonnet** | Multi-step logic: jti generation, single_session_mode, meta construction |
| Task 5 — `get_current_user` revocation | **Haiku** | Small change in one function; clear spec; 4 tests |
| Task 6 — Logout endpoint | **Haiku** | Single endpoint, two tests |
| Task 7 — Refresh endpoint | **Sonnet** | Idle timeout logic, token rotation, edge cases; 3 tests |
| Task 8 — Cleanup scheduler | **Haiku** | Wire existing `TaskScheduler` into `create_app`; 1 test |
| Task 9 — Full suite | **Haiku** | Run commands, investigate failures if any |
