import uuid
from datetime import datetime, timedelta, timezone
import pytest
from flexkit.repositories.client_repository import ClientRepository
from flexkit.repositories.permission_repository import PermissionRepository
from flexkit.repositories.session_repository import SessionRepository
from flexkit.repositories.api_key_repository import ApiKeyRepository
from flexkit.models.user import User
from flexkit.models.role import Role
from flexkit.security.password import hash_password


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
        from flexkit.models.permission import Permission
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
