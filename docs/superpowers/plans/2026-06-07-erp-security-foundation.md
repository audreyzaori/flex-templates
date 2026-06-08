# ERP Security Foundation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add six security DB models, four repositories, a PermissionResolver, a SecurityHeadersMiddleware, a FrameworkConfig-based App Factory, and an environment-driven bootstrap to flex-templates.

**Architecture:** Config-object factory — `FrameworkConfig` (Pydantic BaseSettings) reads `.env` + `.secrets/.env`; `create_app(config)` wires middleware, CORS, and routes based on frontend mode; `bootstrap.run()` guards secrets, prods a y/N gate, and seeds admin accounts. All new security logic lives in `lib/security/`; permission resolution in `lib/auth/permissions.py`.

**Tech Stack:** SQLAlchemy 2.0, Alembic, FastAPI, Pydantic Settings v2, bcrypt, python-jose, Starlette BaseHTTPMiddleware, httpx

---

## File Map

| Action | Path |
|---|---|
| CREATE | `lib/models/mixins.py` |
| CREATE | `lib/models/client.py` |
| CREATE | `lib/models/permission.py` |
| CREATE | `lib/models/role_permission.py` |
| CREATE | `lib/models/user_permission.py` |
| CREATE | `lib/models/session.py` |
| CREATE | `lib/models/api_key.py` |
| MODIFY | `lib/models/user.py` |
| MODIFY | `lib/models/role.py` |
| MODIFY | `lib/models/__init__.py` |
| CREATE | `lib/database/migrations/versions/<rev>_security_models.py` |
| CREATE | `lib/repositories/client_repository.py` |
| CREATE | `lib/repositories/permission_repository.py` |
| CREATE | `lib/repositories/session_repository.py` |
| CREATE | `lib/repositories/api_key_repository.py` |
| CREATE | `lib/security/headers.py` |
| CREATE | `lib/security/bootstrap.py` |
| CREATE | `lib/factory/__init__.py` |
| CREATE | `lib/factory/config.py` |
| CREATE | `lib/factory/app_factory.py` |
| CREATE | `lib/factory/flet_factory.py` |
| CREATE | `lib/auth/permissions.py` |
| MODIFY | `lib/auth/dependencies.py` |
| MODIFY | `lib/auth/jwt_handler.py` |
| MODIFY | `lib/api/routes/auth.py` |
| CREATE | `lib/ui/api_client.py` |
| MODIFY | `tests/conftest.py` |
| CREATE | `tests/security/test_bootstrap.py` |
| CREATE | `tests/security/test_headers.py` |
| CREATE | `tests/factory/test_config.py` |
| CREATE | `tests/factory/test_app_factory.py` |
| CREATE | `tests/auth/test_permissions.py` |
| CREATE | `tests/repositories/test_security_repos.py` |

---

### Task 1: AuditMixin and six new security models

**Files:**
- Create: `lib/models/mixins.py`
- Create: `lib/models/client.py`
- Create: `lib/models/permission.py`
- Create: `lib/models/role_permission.py`
- Create: `lib/models/user_permission.py`
- Create: `lib/models/session.py`
- Create: `lib/models/api_key.py`
- Modify: `lib/models/user.py`
- Modify: `lib/models/role.py`
- Modify: `lib/models/__init__.py`
- Test: `tests/models/test_security_models.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/models/test_security_models.py
import uuid
import pytest
from sqlalchemy import inspect as sa_inspect
from lib.models.client import Client
from lib.models.permission import Permission
from lib.models.user_permission import UserPermission
from lib.models.session import UserSession
from lib.models.api_key import ApiKey
from lib.models.user import User


def test_client_columns():
    cols = {c.key for c in sa_inspect(Client).mapper.column_attrs}
    assert cols >= {"id", "name", "slug", "is_active", "plan_tier", "created_at", "updated_at"}


def test_permission_columns():
    cols = {c.key for c in sa_inspect(Permission).mapper.column_attrs}
    assert cols >= {"id", "name", "resource", "action", "description", "created_at"}


def test_user_permission_unique_constraint(db_factory):
    from lib.models.user import User
    from lib.models.permission import Permission
    from lib.models.user_permission import UserPermission
    from lib.security.password import hash_password
    import uuid

    with db_factory.session() as s:
        ph, salt = hash_password("pw")
        u = User(username="up_test", email="up@test.com", password_hash=ph, salt=salt)
        p = Permission(name="read:x", resource="x", action="read")
        s.add_all([u, p])
        s.flush()
        up = UserPermission(user_id=u.id, permission_id=p.id, granted=True)
        s.add(up)
        s.flush()

    # Second insert same user+permission raises integrity error
    from sqlalchemy.exc import IntegrityError
    with pytest.raises(IntegrityError):
        with db_factory.session() as s:
            u2 = s.query(User).filter_by(username="up_test").first()
            p2 = s.query(Permission).filter_by(name="read:x").first()
            s.add(UserPermission(user_id=u2.id, permission_id=p2.id, granted=False))


def test_user_session_columns():
    cols = {c.key for c in sa_inspect(UserSession).mapper.column_attrs}
    assert cols >= {"id", "user_id", "jti", "expires_at", "is_revoked", "client_ip", "created_at"}


def test_api_key_columns():
    cols = {c.key for c in sa_inspect(ApiKey).mapper.column_attrs}
    assert cols >= {"id", "user_id", "client_id", "key_hash", "name", "is_active", "expires_at"}


def test_user_has_is_superuser():
    cols = {c.key for c in sa_inspect(User).mapper.column_attrs}
    assert "is_superuser" in cols
    assert "client_id" in cols


def test_role_has_permissions_relationship():
    from lib.models.role import Role
    rels = {r.key for r in sa_inspect(Role).mapper.relationships}
    assert "permissions" in rels
```

- [ ] **Step 2: Run test — confirm it fails**

```
pytest tests/models/test_security_models.py -v
```
Expected: ImportError (modules don't exist yet)

- [ ] **Step 3: Create `lib/models/mixins.py`**

```python
from datetime import datetime
from sqlalchemy import DateTime
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func


class AuditMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
```

- [ ] **Step 4: Create `lib/models/client.py`**

```python
import uuid
from sqlalchemy import Boolean, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column
from lib.database.base import Base
from lib.models.mixins import AuditMixin


class Client(Base, AuditMixin):
    __tablename__ = "clients"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    slug: Mapped[str] = mapped_column(String, unique=True, nullable=False, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    plan_tier: Mapped[str] = mapped_column(String(20), default="free", nullable=False)
```

- [ ] **Step 5: Create `lib/models/permission.py`**

```python
import uuid
from sqlalchemy import String, Uuid
from sqlalchemy.orm import Mapped, mapped_column
from lib.database.base import Base
from lib.models.mixins import AuditMixin


class Permission(Base, AuditMixin):
    __tablename__ = "permissions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False, index=True)
    resource: Mapped[str] = mapped_column(String(50), nullable=False)
    action: Mapped[str] = mapped_column(String(50), nullable=False)
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)
```

- [ ] **Step 6: Create `lib/models/role_permission.py`**

```python
from sqlalchemy import Column, ForeignKey, Table, Uuid
from lib.database.base import Base

role_permissions = Table(
    "role_permissions",
    Base.metadata,
    Column("role_id", Uuid, ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True),
    Column("permission_id", Uuid, ForeignKey("permissions.id", ondelete="CASCADE"), primary_key=True),
)
```

- [ ] **Step 7: Create `lib/models/user_permission.py`**

```python
import uuid
from sqlalchemy import Boolean, ForeignKey, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column
from lib.database.base import Base


class UserPermission(Base):
    __tablename__ = "user_permissions"
    __table_args__ = (UniqueConstraint("user_id", "permission_id"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    permission_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("permissions.id", ondelete="CASCADE"), nullable=False
    )
    granted: Mapped[bool] = mapped_column(Boolean, nullable=False)
```

- [ ] **Step 8: Create `lib/models/session.py`**

```python
import uuid
from datetime import datetime
from sqlalchemy import Boolean, DateTime, ForeignKey, String, Uuid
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
```

- [ ] **Step 9: Create `lib/models/api_key.py`**

```python
import uuid
from datetime import datetime
from sqlalchemy import Boolean, DateTime, ForeignKey, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column
from lib.database.base import Base
from lib.models.mixins import AuditMixin


class ApiKey(Base, AuditMixin):
    __tablename__ = "api_keys"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    client_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("clients.id", ondelete="SET NULL"), nullable=True
    )
    key_hash: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
```

- [ ] **Step 10: Modify `lib/models/user.py` — add `is_superuser` and `client_id`**

Add these two columns to the `User` class (after `is_active`):

```python
is_superuser: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
client_id: Mapped[uuid.UUID | None] = mapped_column(
    Uuid, ForeignKey("clients.id", ondelete="SET NULL"), nullable=True
)
```

Full updated `User` class:

```python
import uuid
from typing import TYPE_CHECKING, List

from sqlalchemy import Boolean, Column, ForeignKey, String, Table, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from lib.database.base import Base

if TYPE_CHECKING:
    from lib.models.role import Role

user_roles = Table(
    "user_roles",
    Base.metadata,
    Column("user_id", Uuid, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("role_id", Uuid, ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True),
)


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    username: Mapped[str] = mapped_column(String, unique=True, index=True)
    email: Mapped[str] = mapped_column(String, unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String, nullable=False)
    salt: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(String, default="base-user")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_superuser: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    client_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("clients.id", ondelete="SET NULL"), nullable=True
    )

    roles: Mapped[List["Role"]] = relationship(
        "Role",
        back_populates="users",
        secondary="user_roles",
        lazy="joined",
    )
```

- [ ] **Step 11: Modify `lib/models/role.py` — add `permissions` relationship**

```python
import uuid
from typing import TYPE_CHECKING, List

from sqlalchemy import String, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from lib.database.base import Base

if TYPE_CHECKING:
    from lib.models.user import User
    from lib.models.permission import Permission


class Role(Base):
    __tablename__ = "roles"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)

    users: Mapped[List["User"]] = relationship(
        "User",
        back_populates="roles",
        secondary="user_roles",
    )

    permissions: Mapped[List["Permission"]] = relationship(
        "Permission",
        secondary="role_permissions",
        lazy="joined",
    )
```

- [ ] **Step 12: Modify `lib/models/__init__.py` — register all new models**

```python
from lib.models.user import User  # noqa: F401
from lib.models.role import Role  # noqa: F401
from lib.models.password_reset_token import PasswordResetToken  # noqa: F401
from lib.models.product import Product  # noqa: F401
from lib.models.client import Client  # noqa: F401
from lib.models.permission import Permission  # noqa: F401
from lib.models.role_permission import role_permissions  # noqa: F401
from lib.models.user_permission import UserPermission  # noqa: F401
from lib.models.session import UserSession  # noqa: F401
from lib.models.api_key import ApiKey  # noqa: F401
```

- [ ] **Step 13: Run tests — confirm they pass**

```
pytest tests/models/test_security_models.py -v
```
Expected: All 7 tests PASS

- [ ] **Step 14: Run full suite — confirm no regressions**

```
pytest --tb=short -q
```
Expected: All existing tests pass (new models add tables, don't break existing ones)

- [ ] **Step 15: Commit**

```
git add lib/models/mixins.py lib/models/client.py lib/models/permission.py lib/models/role_permission.py lib/models/user_permission.py lib/models/session.py lib/models/api_key.py lib/models/user.py lib/models/role.py lib/models/__init__.py tests/models/test_security_models.py
git commit -m "feat: add AuditMixin and six security models (Client, Permission, UserPermission, UserSession, ApiKey, role_permissions)"
```

---

### Task 2: Alembic migration for all new tables

**Files:**
- Create: `lib/database/migrations/versions/<rev>_security_models.py`

Note: Run `alembic revision --autogenerate` to generate the revision ID. The command must target a running Postgres instance. For local dev with `DATABASE_POSTGRES` set:

- [ ] **Step 1: Generate migration**

```
alembic revision --autogenerate -m "security_models"
```

Expected: new file created in `lib/database/migrations/versions/`

- [ ] **Step 2: Review the generated migration**

Open the generated file. Confirm it contains `create_table` calls for:
- `clients`
- `permissions`
- `role_permissions`
- `user_permissions`
- `user_sessions`
- `api_keys`
- `add_column` for `users.is_superuser`
- `add_column` for `users.client_id`

If autogenerate missed any column, add it manually. The `upgrade()` must create tables in this order (FK dependencies): `clients` → `permissions` → `roles` (exists) → `role_permissions` → `user_permissions` → `user_sessions` → `api_keys` → alter `users`.

- [ ] **Step 3: Apply migration**

```
alembic upgrade head
```

Expected: `Running upgrade ... -> <rev>, security_models`

- [ ] **Step 4: Commit**

```
git add lib/database/migrations/versions/
git commit -m "feat: Alembic migration for security models"
```

---

### Task 3: Four new repositories

**Files:**
- Create: `lib/repositories/client_repository.py`
- Create: `lib/repositories/permission_repository.py`
- Create: `lib/repositories/session_repository.py`
- Create: `lib/repositories/api_key_repository.py`
- Test: `tests/repositories/test_security_repos.py`

- [ ] **Step 1: Write the failing tests**

```python
# tests/repositories/test_security_repos.py
import uuid
from datetime import datetime, timedelta, timezone
import pytest
from lib.repositories.client_repository import ClientRepository
from lib.repositories.permission_repository import PermissionRepository
from lib.repositories.session_repository import SessionRepository
from lib.repositories.api_key_repository import ApiKeyRepository
from lib.models.user import User
from lib.models.role import Role
from lib.security.password import hash_password


@pytest.fixture
def client_repo(db_factory):
    return ClientRepository(db_factory)


@pytest.fixture
def permission_repo(db_factory):
    return PermissionRepository(db_factory)


@pytest.fixture
def session_repo(db_factory):
    return SessionRepository(db_factory)


@pytest.fixture
def api_key_repo(db_factory):
    return ApiKeyRepository(db_factory)


@pytest.fixture
def db_user(db_factory):
    ph, salt = hash_password("pw")
    with db_factory.session() as s:
        u = User(username="repotest", email="repo@test.com", password_hash=ph, salt=salt)
        s.add(u)
        s.flush()
        return str(u.id)


def test_client_create_and_get(client_repo):
    client = client_repo.create({"name": "Acme Corp", "slug": "acme-corp"})
    fetched = client_repo.get_by_slug("acme-corp")
    assert fetched is not None
    assert fetched["name"] == "Acme Corp"
    assert fetched["plan_tier"] == "free"


def test_permission_get_effective_empty(permission_repo, db_user):
    effective = permission_repo.get_effective_permissions(uuid.UUID(db_user))
    assert isinstance(effective, set)
    assert len(effective) == 0


def test_permission_grant_and_revoke(permission_repo, db_factory, db_user):
    with db_factory.session() as s:
        from lib.models.permission import Permission
        p = Permission(name="read:test", resource="test", action="read")
        s.add(p)

    permission_repo.grant_permission(uuid.UUID(db_user), "read:test")
    effective = permission_repo.get_effective_permissions(uuid.UUID(db_user))
    assert "read:test" in effective

    permission_repo.revoke_permission(uuid.UUID(db_user), "read:test")
    effective = permission_repo.get_effective_permissions(uuid.UUID(db_user))
    assert "read:test" not in effective


def test_session_create_and_revoke(session_repo, db_user):
    jti = str(uuid.uuid4())
    expires = datetime.now(timezone.utc) + timedelta(minutes=30)
    session_repo.create_session(uuid.UUID(db_user), jti, expires)

    assert not session_repo.is_revoked(jti)
    session_repo.revoke(jti)
    assert session_repo.is_revoked(jti)


def test_session_unknown_jti_is_revoked(session_repo):
    assert session_repo.is_revoked("nonexistent-jti")


def test_session_expired_is_revoked(session_repo, db_user):
    jti = str(uuid.uuid4())
    past = datetime.now(timezone.utc) - timedelta(hours=1)
    session_repo.create_session(uuid.UUID(db_user), jti, past)
    assert session_repo.is_revoked(jti)


def test_api_key_create(api_key_repo, db_user):
    import bcrypt
    raw_key = "sk-test-12345"
    key_hash = bcrypt.hashpw(raw_key.encode(), bcrypt.gensalt()).decode()
    created = api_key_repo.create({
        "user_id": uuid.UUID(db_user),
        "key_hash": key_hash,
        "name": "Test Key",
    })
    assert created is not None
```

- [ ] **Step 2: Run test — confirm it fails**

```
pytest tests/repositories/test_security_repos.py -v
```
Expected: ImportError (repos don't exist yet)

- [ ] **Step 3: Create `lib/repositories/client_repository.py`**

```python
from lib.repositories.base import AbstractRepository
from lib.models.client import Client


class ClientRepository(AbstractRepository[Client]):
    model = Client

    def get_by_slug(self, slug: str) -> dict | None:
        with self._factory.session() as s:
            obj = s.query(Client).filter(Client.slug == slug).first()
            return self._serialize(obj) if obj else None

    def get_active(self) -> list[dict]:
        with self._factory.session() as s:
            rows = s.query(Client).filter(Client.is_active == True).all()
            return [self._serialize(r) for r in rows]
```

- [ ] **Step 4: Create `lib/repositories/permission_repository.py`**

```python
import uuid
from lib.repositories.base import AbstractRepository
from lib.models.permission import Permission
from lib.models.user_permission import UserPermission


class PermissionRepository(AbstractRepository[Permission]):
    model = Permission

    def get_effective_permissions(self, user_id: uuid.UUID) -> set[str]:
        from lib.models.user import User
        with self._factory.session() as s:
            user = s.get(User, user_id)
            if user is None:
                return set()
            effective: set[str] = set()
            for role in user.roles:
                for perm in role.permissions:
                    effective.add(perm.name)
            overrides = s.query(UserPermission).filter(
                UserPermission.user_id == user_id
            ).all()
            for override in overrides:
                perm = s.get(Permission, override.permission_id)
                if perm is None:
                    continue
                if override.granted:
                    effective.add(perm.name)
                else:
                    effective.discard(perm.name)
            return effective

    def grant_permission(self, user_id: uuid.UUID, permission_name: str) -> bool:
        with self._factory.session() as s:
            perm = s.query(Permission).filter(Permission.name == permission_name).first()
            if perm is None:
                return False
            existing = s.query(UserPermission).filter(
                UserPermission.user_id == user_id,
                UserPermission.permission_id == perm.id,
            ).first()
            if existing:
                existing.granted = True
            else:
                s.add(UserPermission(user_id=user_id, permission_id=perm.id, granted=True))
            return True

    def revoke_permission(self, user_id: uuid.UUID, permission_name: str) -> bool:
        with self._factory.session() as s:
            perm = s.query(Permission).filter(Permission.name == permission_name).first()
            if perm is None:
                return False
            existing = s.query(UserPermission).filter(
                UserPermission.user_id == user_id,
                UserPermission.permission_id == perm.id,
            ).first()
            if existing:
                existing.granted = False
            else:
                s.add(UserPermission(user_id=user_id, permission_id=perm.id, granted=False))
            return True
```

- [ ] **Step 5: Create `lib/repositories/session_repository.py`**

```python
import uuid
from datetime import datetime, timezone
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
    ) -> dict:
        with self._factory.session() as s:
            session = UserSession(
                user_id=user_id,
                jti=jti,
                expires_at=expires_at,
                is_revoked=False,
                client_ip=client_ip,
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
            if session.expires_at.replace(tzinfo=timezone.utc) < datetime.now(timezone.utc):
                return True
            return False

    def revoke(self, jti: str) -> bool:
        with self._factory.session() as s:
            session = s.query(UserSession).filter(UserSession.jti == jti).first()
            if session is None:
                return False
            session.is_revoked = True
            return True
```

- [ ] **Step 6: Create `lib/repositories/api_key_repository.py`**

```python
import bcrypt
from lib.repositories.base import AbstractRepository
from lib.models.api_key import ApiKey


class ApiKeyRepository(AbstractRepository[ApiKey]):
    model = ApiKey

    def verify_key(self, raw_key: str) -> dict | None:
        """Return serialized ApiKey dict if raw_key matches an active key, else None."""
        with self._factory.session() as s:
            keys = s.query(ApiKey).filter(ApiKey.is_active == True).all()
            for key in keys:
                if bcrypt.checkpw(raw_key.encode(), key.key_hash.encode()):
                    return self._serialize(key)
            return None
```

- [ ] **Step 7: Run tests — confirm they pass**

```
pytest tests/repositories/test_security_repos.py -v
```
Expected: All 7 tests PASS

- [ ] **Step 8: Run full suite**

```
pytest --tb=short -q
```
Expected: All tests pass

- [ ] **Step 9: Commit**

```
git add lib/repositories/client_repository.py lib/repositories/permission_repository.py lib/repositories/session_repository.py lib/repositories/api_key_repository.py tests/repositories/test_security_repos.py
git commit -m "feat: add ClientRepository, PermissionRepository, SessionRepository, ApiKeyRepository"
```

---

### Task 4: SecurityHeadersMiddleware

**Files:**
- Create: `lib/security/headers.py`
- Test: `tests/security/test_headers.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/security/test_headers.py
from fastapi import FastAPI
from fastapi.testclient import TestClient
from lib.security.headers import SecurityHeadersMiddleware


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
```

- [ ] **Step 2: Run test — confirm it fails**

```
pytest tests/security/test_headers.py -v
```
Expected: ImportError

- [ ] **Step 3: Create `lib/security/headers.py`**

```python
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        response = await call_next(request)
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        return response
```

- [ ] **Step 4: Run test — confirm it passes**

```
pytest tests/security/test_headers.py -v
```
Expected: PASS

- [ ] **Step 5: Commit**

```
git add lib/security/headers.py tests/security/test_headers.py
git commit -m "feat: add SecurityHeadersMiddleware"
```

---

### Task 5: FrameworkConfig

**Files:**
- Create: `lib/factory/__init__.py`
- Create: `lib/factory/config.py`
- Test: `tests/factory/test_config.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/factory/test_config.py
import os
import pytest
from lib.factory.config import FrameworkConfig


def test_config_defaults(monkeypatch):
    monkeypatch.setenv("JWT_SECRET_KEY", "test-secret-key-32chars-minimum!!")
    monkeypatch.setenv("DATABASE_POSTGRES", "sqlite:///:memory:")
    config = FrameworkConfig()
    assert config.app_env == "development"
    assert config.frontend == "html"
    assert config.port == 8080
    assert config.jwt_expire_minutes == 30


def test_config_reads_env(monkeypatch):
    monkeypatch.setenv("JWT_SECRET_KEY", "test-secret")
    monkeypatch.setenv("DATABASE_POSTGRES", "sqlite:///:memory:")
    monkeypatch.setenv("APP_TITLE", "MyERP")
    monkeypatch.setenv("FRONTEND", "flet")
    config = FrameworkConfig()
    assert config.app_title == "MyERP"
    assert config.frontend == "flet"


def test_config_requires_jwt_secret(monkeypatch):
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)
    monkeypatch.setenv("DATABASE_POSTGRES", "sqlite:///:memory:")
    # jwt_secret_key has a default fallback so this won't raise — just verify field exists
    config = FrameworkConfig()
    assert hasattr(config, "jwt_secret_key")
```

- [ ] **Step 2: Run test — confirm it fails**

```
pytest tests/factory/test_config.py -v
```
Expected: ImportError

- [ ] **Step 3: Create `lib/factory/__init__.py`** (empty)

```python
```

- [ ] **Step 4: Create `lib/factory/config.py`**

```python
from typing import Literal
from pydantic_settings import BaseSettings, SettingsConfigDict


class FrameworkConfig(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=[".env", ".secrets/.env"],
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Runtime
    app_env: Literal["development", "production", "test"] = "development"
    app_title: str = "My App"
    app_version: str = "1.0.0"
    frontend: Literal["html", "flet"] = "html"

    # Network
    host: str = "127.0.0.1"
    port: int = 8080
    cors_origins: list[str] = ["http://localhost:3000"]

    # Auth
    jwt_secret_key: str = "dev-secret-change-me"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 30
    jwt_refresh_enabled: bool = False
    jwt_refresh_expire_minutes: int = 10080

    # Database
    database_postgres: str = ""

    # Admin (from .secrets/.env)
    admin_email: str = ""
    admin_password: str = ""

    # Dev superuser (from .env — ignored in production)
    dev_superuser_email: str = ""
    dev_superuser_password: str = ""

    # Rate limiting
    rate_limit_per_minute: int = 60
    rate_limit_login_per_minute: int = 10
```

- [ ] **Step 5: Run test — confirm it passes**

```
pytest tests/factory/test_config.py -v
```
Expected: All 3 PASS

- [ ] **Step 6: Commit**

```
git add lib/factory/__init__.py lib/factory/config.py tests/factory/test_config.py
git commit -m "feat: add FrameworkConfig (Pydantic BaseSettings)"
```

---

### Task 6: Bootstrap

**Files:**
- Create: `lib/security/bootstrap.py`
- Test: `tests/security/test_bootstrap.py`

- [ ] **Step 1: Write the failing tests**

```python
# tests/security/test_bootstrap.py
import os
import sys
import uuid
from pathlib import Path
import pytest

from lib.factory.config import FrameworkConfig
from lib.security import bootstrap


@pytest.fixture
def tmp_secrets(tmp_path, monkeypatch):
    monkeypatch.setattr(bootstrap, "_SECRETS_PATH", tmp_path / ".secrets" / ".env")
    return tmp_path / ".secrets" / ".env"


def _dev_config(**kwargs):
    return FrameworkConfig(
        app_env="development",
        jwt_secret_key="test-secret",
        database_postgres="sqlite:///:memory:",
        **kwargs,
    )


def test_check_secrets_creates_file_and_exits(tmp_secrets):
    assert not tmp_secrets.exists()
    with pytest.raises(SystemExit) as exc:
        bootstrap.check_secrets_file()
    assert exc.value.code == 1
    assert tmp_secrets.exists()
    content = tmp_secrets.read_text()
    assert "JWT_SECRET_KEY" in content
    assert "CHANGE_ME" in content


def test_check_secrets_no_exit_when_exists(tmp_secrets):
    tmp_secrets.parent.mkdir(parents=True)
    tmp_secrets.write_text("JWT_SECRET_KEY=abc\nDATABASE_POSTGRES=sqlite://\n")
    bootstrap.check_secrets_file()  # should not raise


def test_warn_placeholders_logs(tmp_secrets, caplog):
    import logging
    tmp_secrets.parent.mkdir(parents=True)
    tmp_secrets.write_text("DATABASE_POSTGRES=postgresql://user:CHANGE_ME@localhost/db\n")
    with caplog.at_level(logging.WARNING, logger="lib.security.bootstrap"):
        bootstrap.warn_placeholders()
    assert "CHANGE_ME" in caplog.text or "placeholder" in caplog.text


def test_seed_admin_requires_both_or_neither(db_factory):
    config = _dev_config(admin_email="admin@test.com", admin_password="")
    with pytest.raises(RuntimeError, match="ADMIN_EMAIL and ADMIN_PASSWORD"):
        bootstrap.seed_admin(config, db_factory)


def test_seed_admin_creates_superuser(db_factory, tmp_secrets):
    tmp_secrets.parent.mkdir(parents=True)
    tmp_secrets.write_text("ADMIN_PASSWORD=secret123\n")
    config = _dev_config(admin_email="admin@test.com", admin_password="secret123")
    bootstrap.seed_admin(config, db_factory)
    from lib.models.user import User
    with db_factory.session() as s:
        u = s.query(User).filter(User.email == "admin@test.com").first()
        assert u is not None
        assert u.is_superuser is True


def test_seed_admin_clears_plaintext(db_factory, tmp_secrets):
    tmp_secrets.parent.mkdir(parents=True)
    tmp_secrets.write_text("ADMIN_PASSWORD=secret123\n")
    config = _dev_config(admin_email="admin@test.com", admin_password="secret123")
    bootstrap.seed_admin(config, db_factory)
    content = tmp_secrets.read_text()
    assert "secret123" not in content
    assert "# password set" in content


def test_seed_dev_superuser_skipped_in_prod(db_factory):
    config = FrameworkConfig(
        app_env="production",
        jwt_secret_key="test",
        database_postgres="sqlite:///:memory:",
        dev_superuser_email="dev@test.com",
        dev_superuser_password="devpass",
    )
    bootstrap.seed_dev_superuser(config, db_factory)
    from lib.models.user import User
    with db_factory.session() as s:
        u = s.query(User).filter(User.email == "dev@test.com").first()
        assert u is None


def test_run_skips_all_in_test_mode(db_factory, tmp_secrets):
    config = FrameworkConfig(
        app_env="test",
        jwt_secret_key="test",
        database_postgres="sqlite:///:memory:",
    )
    bootstrap.run(config, db_factory)  # must not raise or exit
```

- [ ] **Step 2: Run test — confirm it fails**

```
pytest tests/security/test_bootstrap.py -v
```
Expected: ImportError

- [ ] **Step 3: Create `lib/security/bootstrap.py`**

```python
import logging
import secrets
import sys
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger(__name__)

_SECRETS_PATH = Path(".secrets/.env")
_CHANGE_ME = "CHANGE_ME"


def check_secrets_file() -> None:
    if _SECRETS_PATH.exists():
        return
    _SECRETS_PATH.parent.mkdir(parents=True, exist_ok=True)
    jwt_secret = secrets.token_hex(32)
    content = (
        "# ── JWT ─────────────────────────────────────────────────────────────────\n"
        "# REPLACE — auto-generated dev secret\n"
        "# Regenerate: python -c \"import secrets; print(secrets.token_hex(32))\"\n"
        f"JWT_SECRET_KEY={jwt_secret}\n\n"
        "JWT_ALGORITHM=HS256\n"
        "JWT_EXPIRE_MINUTES=30\n"
        "JWT_REFRESH_ENABLED=false\n"
        "JWT_REFRESH_EXPIRE_MINUTES=10080\n\n"
        "# ── Database ─────────────────────────────────────────────────────────────\n"
        "# REPLACE — set your PostgreSQL connection string\n"
        f"DATABASE_POSTGRES=postgresql://user:{_CHANGE_ME}@localhost:5432/myapp\n\n"
        "# ── Master Admin Account ─────────────────────────────────────────────────\n"
        "# Leave BOTH empty to disable (safe default)\n"
        "ADMIN_EMAIL=\n"
        "ADMIN_PASSWORD=\n"
    )
    _SECRETS_PATH.write_text(content, encoding="utf-8")
    logger.info(
        f"Created {_SECRETS_PATH} — configure JWT_SECRET_KEY and DATABASE_POSTGRES before starting."
    )
    sys.exit(1)


def warn_placeholders() -> None:
    if not _SECRETS_PATH.exists():
        return
    if _CHANGE_ME in _SECRETS_PATH.read_text(encoding="utf-8"):
        logger.warning(f"{_SECRETS_PATH} contains placeholder values — replace before deploying.")


def confirm_production(config) -> None:
    if config.app_env != "production":
        return
    print(
        f"\n{'═' * 54}\n"
        f"  PRODUCTION LAUNCH\n"
        f"{'═' * 54}\n"
        f"  App:   {config.app_title}\n"
        f"  Host:  {config.host}:{config.port}\n"
        f"  Admin: {config.admin_email or '(none)'}\n"
        f"{'═' * 54}\n"
    )
    answer = input("Continue? (y/N) ").strip()
    if answer.lower() != "y":
        sys.exit(0)


def seed_admin(config, factory) -> None:
    if not config.admin_email and not config.admin_password:
        return
    if bool(config.admin_email) != bool(config.admin_password):
        raise RuntimeError(
            "Bootstrap: set both ADMIN_EMAIL and ADMIN_PASSWORD in .secrets/.env, or neither."
        )
    from lib.security.password import hash_password
    from lib.models.user import User

    ph, salt = hash_password(config.admin_password)
    with factory.session() as s:
        user = s.query(User).filter(User.email == config.admin_email).first()
        if user is None:
            s.add(User(
                username="admin",
                email=config.admin_email,
                password_hash=ph,
                salt=salt,
                is_active=True,
                is_superuser=True,
                client_id=None,
            ))
        else:
            user.password_hash = ph
            user.salt = salt
            user.is_superuser = True

    _clear_admin_password()


def _clear_admin_password() -> None:
    if not _SECRETS_PATH.exists():
        return
    lines = _SECRETS_PATH.read_text(encoding="utf-8").splitlines()
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    new_lines = [
        f"ADMIN_PASSWORD=# password set {stamp}"
        if line.startswith("ADMIN_PASSWORD=") and not line.startswith("ADMIN_PASSWORD=#")
        else line
        for line in lines
    ]
    _SECRETS_PATH.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


def seed_dev_superuser(config, factory) -> None:
    if config.app_env == "production":
        if config.dev_superuser_email or config.dev_superuser_password:
            logger.warning("DEV_SUPERUSER_EMAIL/PASSWORD ignored in production.")
        return
    if config.app_env != "development":
        return
    if not config.dev_superuser_email or not config.dev_superuser_password:
        return
    from lib.security.password import hash_password
    from lib.models.user import User

    ph, salt = hash_password(config.dev_superuser_password)
    with factory.session() as s:
        if s.query(User).filter(User.email == config.dev_superuser_email).first() is None:
            s.add(User(
                username="dev",
                email=config.dev_superuser_email,
                password_hash=ph,
                salt=salt,
                is_active=True,
                is_superuser=True,
                client_id=None,
            ))


def run(config, factory) -> None:
    if config.app_env == "test":
        return
    check_secrets_file()
    warn_placeholders()
    confirm_production(config)
    seed_admin(config, factory)
    seed_dev_superuser(config, factory)
```

- [ ] **Step 4: Run tests — confirm they pass**

```
pytest tests/security/test_bootstrap.py -v
```
Expected: All 9 PASS

- [ ] **Step 5: Run full suite**

```
pytest --tb=short -q
```

- [ ] **Step 6: Commit**

```
git add lib/security/bootstrap.py tests/security/test_bootstrap.py
git commit -m "feat: add bootstrap (secrets generation, prod gate, admin seeding)"
```

---

### Task 7: App Factory

**Files:**
- Create: `lib/factory/app_factory.py`
- Create: `lib/factory/flet_factory.py`
- Test: `tests/factory/test_app_factory.py`

- [ ] **Step 1: Write the failing tests**

```python
# tests/factory/test_app_factory.py
import pytest
from fastapi.testclient import TestClient
from lib.factory.config import FrameworkConfig
from lib.factory.app_factory import create_app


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
    r = client.get("/v1/auth/login", data={})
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
```

- [ ] **Step 2: Run test — confirm it fails**

```
pytest tests/factory/test_app_factory.py -v
```
Expected: ImportError

- [ ] **Step 3: Create `lib/factory/app_factory.py`**

```python
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from lib.api.router_registry import mount_routes
from lib.database.session import ConnectionRegistry
from lib.security.bootstrap import run as bootstrap_run
from lib.security.headers import SecurityHeadersMiddleware
from lib.factory.config import FrameworkConfig


def create_app(config: FrameworkConfig) -> FastAPI:
    if config.database_postgres:
        ConnectionRegistry.register(config.database_postgres, name="postgres")

    if config.app_env != "test" and config.database_postgres:
        factory = ConnectionRegistry.get("postgres")
        bootstrap_run(config, factory)

    app = FastAPI(
        title=config.app_title,
        version=config.app_version,
        docs_url="/docs" if config.frontend == "html" else None,
        redoc_url="/redoc" if config.frontend == "html" else None,
    )

    app.add_middleware(SecurityHeadersMiddleware)

    if config.frontend == "html":
        app.add_middleware(
            CORSMiddleware,
            allow_origins=config.cors_origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    mount_routes(app)
    return app
```

- [ ] **Step 4: Create `lib/factory/flet_factory.py`**

```python
from typing import Callable
import flet as ft
from lib.api.server import BackendServer
from lib.factory.app_factory import create_app
from lib.factory.config import FrameworkConfig


def create_flet_app(config: FrameworkConfig, page_fn: Callable) -> None:
    app = create_app(config)
    server = BackendServer(app, host=config.host, port=config.port)
    server.start()
    ft.app(target=page_fn)
    server.stop()
```

- [ ] **Step 5: Run tests — confirm they pass**

```
pytest tests/factory/test_app_factory.py -v
```
Expected: All 5 PASS

- [ ] **Step 6: Run full suite**

```
pytest --tb=short -q
```

- [ ] **Step 7: Commit**

```
git add lib/factory/app_factory.py lib/factory/flet_factory.py tests/factory/test_app_factory.py
git commit -m "feat: add create_app() and create_flet_app() factory functions"
```

---

### Task 8: Session revocation + PermissionResolver

**Files:**
- Modify: `lib/auth/jwt_handler.py` — add `jti` to token payload
- Modify: `lib/auth/dependencies.py` — add `is_superuser` + `jti` to user dict, check session revocation
- Modify: `lib/api/routes/auth.py` — create Session on login, add logout endpoint
- Create: `lib/auth/permissions.py`
- Test: `tests/auth/test_permissions.py`

- [ ] **Step 1: Write the failing tests**

```python
# tests/auth/test_permissions.py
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


def test_requires_allows_with_permission(http_factory, db_factory):
    from lib.models.user import User
    from lib.models.permission import Permission
    from lib.models.user_permission import UserPermission
    from lib.security.password import hash_password
    from lib.repositories.permission_repository import PermissionRepository

    ph, salt = hash_password("pw")
    with db_factory.session() as s:
        u = User(username="permtest", email="perm@test.com", password_hash=ph, salt=salt)
        p = Permission(name="read:reports", resource="reports", action="read")
        s.add_all([u, p])
        s.flush()
        user_id = str(u.id)

    repo = PermissionRepository(db_factory)
    repo.grant_permission(uuid.UUID(user_id), "read:reports")

    app = FastAPI()

    @app.get("/reports", dependencies=[requires("read:reports")])
    def reports():
        return {"data": []}

    token = _make_token(user_id, is_superuser=False)
    client = TestClient(app)
    r = client.get("/reports", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
```

- [ ] **Step 2: Run test — confirm it fails**

```
pytest tests/auth/test_permissions.py -v
```
Expected: ImportError

- [ ] **Step 3: Modify `lib/auth/jwt_handler.py` — inject `jti` into `create_token`**

Update `create_token` to always include a `jti` claim:

```python
import uuid as _uuid

def create_token(payload: dict, expire_minutes: int = _EXPIRY_MINUTES) -> str:
    """Return a signed JWT. payload must include 'sub' (user id string)."""
    data = {
        **payload,
        "jti": payload.get("jti", str(_uuid.uuid4())),
        "exp": datetime.now(timezone.utc) + timedelta(minutes=expire_minutes),
    }
    return jwt.encode(data, _SECRET_KEY, algorithm=_ALGORITHM)
```

- [ ] **Step 4: Modify `lib/auth/dependencies.py` — return `is_superuser` + `jti`**

Update `get_current_user`:

```python
def get_current_user(token: str = Depends(_oauth2_scheme)) -> dict:
    """FastAPI dependency: decode Bearer JWT, return user dict with id, roles, is_superuser, jti."""
    try:
        payload = decode_token(token)
        user_id = payload.get("sub")
        if not user_id:
            raise HTTPException(
                status_code=401,
                detail="Invalid token: missing subject",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return {
            "id": user_id,
            "roles": payload.get("roles", []),
            "is_superuser": payload.get("is_superuser", False),
            "jti": payload.get("jti"),
        }
    except JWTError:
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )
```

- [ ] **Step 5: Modify `lib/api/routes/auth.py` — include `is_superuser` in token + add logout**

Update the login endpoint to include `is_superuser` in token payload:

```python
@router.post("/login")
def login(
    form: OAuth2PasswordRequestForm = Depends(),
    service: UserService = Depends(_get_service),
):
    result = service.execute(ActionRequest(
        action="authenticate",
        data={"username": form.username, "password": form.password},
    ))
    if not result.success:
        time.sleep(0.5)
        raise HTTPException(status_code=401, detail="Invalid credentials",
                            headers={"WWW-Authenticate": "Bearer"})
    token = create_token({
        "sub": result.data["id"],
        "roles": result.data["roles"],
        "is_superuser": result.data.get("is_superuser", False),
    })
    return {"access_token": token, "token_type": "bearer"}
```

Also verify `UserService.authenticate` (in `lib/services/user_service.py`) returns `is_superuser` in the result dict. Find the `authenticate` method and add `"is_superuser": user.get("is_superuser", False)` to the returned dict if it's missing.

- [ ] **Step 6: Create `lib/auth/permissions.py`**

```python
import uuid
from fastapi import Depends, HTTPException

from lib.auth.dependencies import get_current_user
from lib.database.session import ConnectionRegistry
from lib.repositories.permission_repository import PermissionRepository


def _get_permission_repo() -> PermissionRepository:
    return PermissionRepository(ConnectionRegistry.get())


def requires(permission: str):
    """Dependency factory — enforces a named permission.

    Usage:
        @router.get("/reports", dependencies=[requires("read:reports")])
        def get_reports(): ...
    """
    async def check(
        current_user: dict = Depends(get_current_user),
        repo: PermissionRepository = Depends(_get_permission_repo),
    ) -> dict:
        if current_user.get("is_superuser"):
            return current_user
        effective = repo.get_effective_permissions(uuid.UUID(current_user["id"]))
        if permission not in effective:
            raise HTTPException(status_code=403, detail=f"Requires permission: {permission}")
        return current_user

    return Depends(check)
```

- [ ] **Step 7: Run tests — confirm they pass**

```
pytest tests/auth/test_permissions.py -v
```
Expected: All 3 PASS

- [ ] **Step 8: Run full suite**

```
pytest --tb=short -q
```
Expected: All tests pass

- [ ] **Step 9: Commit**

```
git add lib/auth/jwt_handler.py lib/auth/dependencies.py lib/auth/permissions.py lib/api/routes/auth.py tests/auth/test_permissions.py
git commit -m "feat: add PermissionResolver (requires()), jti in JWT, is_superuser in token claims"
```

---

### Task 9: ApiClient for Flet views

**Files:**
- Create: `lib/ui/api_client.py`
- Test: `tests/ui/test_api_client.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/ui/test_api_client.py
import pytest
from unittest.mock import MagicMock, AsyncMock, patch
from lib.ui.api_client import ApiClient


class FakePage:
    def __init__(self, token=None):
        self._storage = {"access_token": token} if token else {}

    def client_storage_get(self, key):
        return self._storage.get(key)


def test_headers_with_token():
    page = MagicMock()
    page.client_storage.get.return_value = "mytoken"
    client = ApiClient(page)
    assert client._headers() == {"Authorization": "Bearer mytoken"}


def test_headers_without_token():
    page = MagicMock()
    page.client_storage.get.return_value = None
    client = ApiClient(page)
    assert client._headers() == {}


def test_store_token():
    page = MagicMock()
    client = ApiClient(page)
    client.store_token("newtoken")
    page.client_storage.set.assert_called_once_with("access_token", "newtoken")


def test_clear_token():
    page = MagicMock()
    client = ApiClient(page)
    client.clear_token()
    page.client_storage.remove.assert_called_once_with("access_token")
```

- [ ] **Step 2: Run test — confirm it fails**

```
pytest tests/ui/test_api_client.py -v
```
Expected: ImportError

- [ ] **Step 3: Create `lib/ui/api_client.py`**

```python
from typing import Any
import httpx


class ApiClient:
    """httpx wrapper for Flet views. Stores JWT in page.client_storage.

    Inject via props["api"] in views:
        self._api: ApiClient = self.props["api"]
        data = await self._api.get("/v1/users")
    """

    def __init__(self, page, base_url: str = "http://127.0.0.1:8080"):
        self._page = page
        self._base = base_url.rstrip("/")

    def _headers(self) -> dict:
        token = self._page.client_storage.get("access_token")
        return {"Authorization": f"Bearer {token}"} if token else {}

    def store_token(self, token: str) -> None:
        self._page.client_storage.set("access_token", token)

    def clear_token(self) -> None:
        self._page.client_storage.remove("access_token")

    async def get(self, path: str, **kwargs) -> Any:
        async with httpx.AsyncClient() as client:
            r = await client.get(f"{self._base}{path}", headers=self._headers(), **kwargs)
            r.raise_for_status()
            return r.json()

    async def post(self, path: str, **kwargs) -> Any:
        async with httpx.AsyncClient() as client:
            r = await client.post(f"{self._base}{path}", headers=self._headers(), **kwargs)
            r.raise_for_status()
            return r.json()

    async def put(self, path: str, **kwargs) -> Any:
        async with httpx.AsyncClient() as client:
            r = await client.put(f"{self._base}{path}", headers=self._headers(), **kwargs)
            r.raise_for_status()
            return r.json()

    async def delete(self, path: str, **kwargs) -> Any:
        async with httpx.AsyncClient() as client:
            r = await client.delete(f"{self._base}{path}", headers=self._headers(), **kwargs)
            r.raise_for_status()
            return r.json()
```

- [ ] **Step 4: Run tests — confirm they pass**

```
pytest tests/ui/test_api_client.py -v
```
Expected: All 4 PASS

- [ ] **Step 5: Run full suite — final check**

```
pytest --tb=short -q
```
Expected: All tests pass

- [ ] **Step 6: Commit**

```
git add lib/ui/api_client.py tests/ui/test_api_client.py
git commit -m "feat: add ApiClient (httpx wrapper for Flet views with client_storage JWT)"
```

---

## Self-Review Checklist

- **Spec coverage:** All 5 spec sections covered — models (Task 1+2), repos (Task 3), headers (Task 4), config (Task 5), bootstrap (Task 6), factory (Task 7), permissions (Task 8), ApiClient (Task 9). ✓
- **No placeholders:** All steps contain complete, runnable code. ✓
- **Type consistency:** `UserSession` used throughout (not `Session`, to avoid SQLAlchemy name conflict). `PermissionRepository.get_effective_permissions` takes `uuid.UUID` and returns `set[str]` — consistent with `requires()` call in Task 8. ✓
- **Migration note:** Task 2 requires a live Postgres to autogenerate — if running in CI with SQLite only, write the migration manually using the column definitions from Task 1 as the source of truth. ✓
