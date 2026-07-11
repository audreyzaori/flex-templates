import uuid
from datetime import datetime, timedelta, timezone

from flexkit.repositories.base import AbstractRepository
from flexkit.models.session import UserSession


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
            # Normalize expires_at to UTC for comparison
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
            now = datetime.now(timezone.utc)
            sessions = (
                s.query(UserSession)
                .filter(
                    UserSession.is_revoked.is_(False),
                    UserSession.expires_at > now,
                )
                .all()
            )
            # Python-side filter: SQLAlchemy JSON subscript (.astext) has SQLite dialect edge cases
            for session in sessions:
                if session.meta and session.meta.get("refresh_jti") == refresh_jti:
                    return self._serialize(session)
            return None

    def update_access(
        self, refresh_jti: str, new_jti: str, new_expires_at: datetime
    ) -> bool:
        """Rotate access token within existing session row.

        Updates jti, expires_at, and meta.last_activity_at in place.
        The refresh_jti stays the same — no refresh rotation.
        Returns False if session not found.
        """
        with self._factory.session() as s:
            session = None
            sessions = (
                s.query(UserSession)
                .filter(UserSession.is_revoked.is_(False))
                .all()
            )
            # Python-side filter: SQLAlchemy JSON subscript (.astext) has SQLite dialect edge cases
            for candidate in sessions:
                if candidate.meta and candidate.meta.get("refresh_jti") == refresh_jti:
                    session = candidate
                    break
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
