import uuid
import pytest
from sqlalchemy import inspect as sa_inspect
from flexkit.models.client import Client
from flexkit.models.permission import Permission
from flexkit.models.user_permission import UserPermission
from flexkit.models.session import UserSession
from flexkit.models.api_key import ApiKey
from flexkit.models.user import User


def test_client_columns():
    cols = {c.key for c in sa_inspect(Client).mapper.column_attrs}
    assert cols >= {"id", "name", "slug", "is_active", "plan_tier", "created_at", "updated_at"}


def test_permission_columns():
    cols = {c.key for c in sa_inspect(Permission).mapper.column_attrs}
    assert cols >= {"id", "name", "resource", "action", "description", "created_at"}


def test_user_permission_unique_constraint(db_factory):
    from flexkit.models.user import User
    from flexkit.models.permission import Permission
    from flexkit.models.user_permission import UserPermission
    from flexkit.security.password import hash_password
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
    from flexkit.models.role import Role
    rels = {r.key for r in sa_inspect(Role).mapper.relationships}
    assert "permissions" in rels
