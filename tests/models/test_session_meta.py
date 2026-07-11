import uuid
from datetime import datetime, timedelta, timezone
import pytest


def test_user_session_meta_stores_and_retrieves(db_factory):
    """meta column persists a dict and round-trips through SQLAlchemy."""
    from flexkit.models.user import User
    from flexkit.models.session import UserSession
    from flexkit.security.password import hash_password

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
    from flexkit.models.user import User
    from flexkit.models.session import UserSession
    from flexkit.security.password import hash_password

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
