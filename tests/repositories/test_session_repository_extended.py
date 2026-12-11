"""
Unit tests for SessionRepository methods added by the session lifecycle spec:
  revoke_all_for_user, find_by_refresh_jti, update_access, cleanup_expired.
Also tests the updated create_session(meta=...) signature.
"""
import uuid
from datetime import datetime, timedelta, timezone

# ── Helpers ───────────────────────────────────────────────────────────────────

def _make_user(factory, username, email):
    from flexkit.models.user import User
    from flexkit.security.password import hash_password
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
    from flexkit.repositories.session_repository import SessionRepository
    repo = SessionRepository(db_factory)
    user_id = _make_user(db_factory, "csmeta", "csmeta@test.com")
    rjti = str(uuid.uuid4())
    row, jti = _make_session(repo, user_id, meta={"refresh_jti": rjti, "last_activity_at": "2026-06-08T00:00:00+00:00"})
    assert row["meta"]["refresh_jti"] == rjti


# ── revoke_all_for_user ───────────────────────────────────────────────────────

def test_revoke_all_for_user_returns_count(db_factory):
    from flexkit.repositories.session_repository import SessionRepository
    repo = SessionRepository(db_factory)
    user_id = _make_user(db_factory, "revokeall", "revokeall@test.com")
    _make_session(repo, user_id)
    _make_session(repo, user_id)
    _make_session(repo, user_id)
    count = repo.revoke_all_for_user(user_id)
    assert count == 3


def test_revoke_all_skips_already_revoked(db_factory):
    from flexkit.repositories.session_repository import SessionRepository
    repo = SessionRepository(db_factory)
    user_id = _make_user(db_factory, "skiprevoked", "skiprevoked@test.com")
    _, jti1 = _make_session(repo, user_id)
    _, jti2 = _make_session(repo, user_id)
    repo.revoke(jti1)  # already revoked before bulk call
    count = repo.revoke_all_for_user(user_id)
    assert count == 1  # only jti2 was active


def test_revoke_all_does_not_touch_other_users(db_factory):
    from flexkit.repositories.session_repository import SessionRepository
    repo = SessionRepository(db_factory)
    uid1 = _make_user(db_factory, "userA", "userA@test.com")
    uid2 = _make_user(db_factory, "userB", "userB@test.com")
    _, jti_b = _make_session(repo, uid2)
    _make_session(repo, uid1)
    repo.revoke_all_for_user(uid1)
    assert not repo.is_revoked(jti_b)


# ── find_by_refresh_jti ───────────────────────────────────────────────────────

def test_find_by_refresh_jti_finds_active(db_factory):
    from flexkit.repositories.session_repository import SessionRepository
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
    from flexkit.repositories.session_repository import SessionRepository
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
    from flexkit.repositories.session_repository import SessionRepository
    repo = SessionRepository(db_factory)
    assert repo.find_by_refresh_jti("nonexistent-refresh-jti") is None


# ── update_access ─────────────────────────────────────────────────────────────

def test_update_access_rotates_jti_and_updates_last_activity(db_factory):
    from flexkit.repositories.session_repository import SessionRepository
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
    new_rjti = str(uuid.uuid4())
    result = repo.update_access(rjti, new_jti, new_expires,
                                new_rjti, datetime.now(timezone.utc) + timedelta(days=7))
    assert result is True

    assert repo.find_by_refresh_jti(rjti) is None  # refresh rotated out
    session = repo.find_by_refresh_jti(new_rjti)
    assert session is not None
    assert session["jti"] == new_jti
    assert session["meta"]["last_activity_at"] != old_activity


def test_update_access_returns_false_for_unknown_refresh_jti(db_factory):
    from flexkit.repositories.session_repository import SessionRepository
    repo = SessionRepository(db_factory)
    later = datetime.now(timezone.utc) + timedelta(minutes=30)
    result = repo.update_access("nonexistent", str(uuid.uuid4()), later,
                                str(uuid.uuid4()), later)
    assert result is False


# ── cleanup_expired ───────────────────────────────────────────────────────────

def test_cleanup_expired_deletes_old_expired_rows(db_factory):
    from flexkit.repositories.session_repository import SessionRepository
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
    from flexkit.repositories.session_repository import SessionRepository
    repo = SessionRepository(db_factory)
    user_id = _make_user(db_factory, "recentexp", "recentexp@test.com")

    # Expired 30 minutes ago — within 1-day grace window, must be preserved
    recent_jti = str(uuid.uuid4())
    recent_expires = datetime.now(timezone.utc) - timedelta(minutes=30)
    repo.create_session(user_id, recent_jti, recent_expires)

    count = repo.cleanup_expired(expired_grace_days=1, revoked_grace_days=7)
    assert count == 0


def test_cleanup_expired_deletes_old_revoked_rows(db_factory):
    from flexkit.repositories.session_repository import SessionRepository
    repo = SessionRepository(db_factory)
    user_id = _make_user(db_factory, "oldrevoked", "oldrevoked@test.com")

    # Create a session that expires in the future (so it won't be cleaned by the expired branch)
    # but manually set updated_at to a very old date so the revoked branch catches it
    future_jti = str(uuid.uuid4())
    future_expires = datetime.now(timezone.utc) + timedelta(days=30)
    repo.create_session(user_id, future_jti, future_expires)
    repo.revoke(future_jti)

    # cleanup_expired with revoked_grace_days=0 means any revoked session qualifies
    # (updated_at < now - 0 days == updated_at < now, which is always true)
    count = repo.cleanup_expired(expired_grace_days=999, revoked_grace_days=0)
    assert count >= 1


def test_find_by_refresh_jti_uses_column(db_factory):
    from sqlalchemy import event

    from flexkit.repositories.session_repository import SessionRepository
    repo = SessionRepository(db_factory)
    user_id = _make_user(db_factory, "colq", "colq@test.com")
    for _ in range(50):
        _make_session(repo, user_id, meta={"refresh_jti": str(uuid.uuid4())})
    target = str(uuid.uuid4())
    row, _ = _make_session(repo, user_id, meta={"refresh_jti": target})
    assert row["refresh_jti"] == target

    seen = []
    engine = db_factory._engine
    event.listen(engine, "before_cursor_execute", lambda *a: seen.append(a[2]))
    found = repo.find_by_refresh_jti(target)
    assert found["id"] == row["id"]
    assert len(seen) == 1
    assert "refresh_jti" in seen[0]
