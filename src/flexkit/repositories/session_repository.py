import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func
from sqlalchemy.orm import selectinload

from flexkit.models.session import UserSession
from flexkit.models.user import User
from flexkit.repositories.base import AbstractRepository


class SessionRepository(AbstractRepository[UserSession]):
    model = UserSession

    def create_session(
        self,
        user_id: uuid.UUID,
        jti: str,
        expires_at: datetime,
        client_ip: str | None = None,
        meta: dict | None = None,
        refresh_expires_at: datetime | None = None,
    ) -> dict:
        with self._factory.session() as s:
            session = UserSession(
                user_id=user_id,
                jti=jti,
                expires_at=expires_at,
                refresh_expires_at=refresh_expires_at,
                is_revoked=False,
                client_ip=client_ip,
                meta=meta,
                refresh_jti=(meta or {}).get("refresh_jti"),
            )
            s.add(session)
            s.flush()
            return self._serialize(session)

    def is_revoked(self, jti: str) -> bool:
        return self.live_user_id(jti) is None

    def live_user_id(self, jti: str) -> str | None:
        """Return the user id (str) of the live session holding jti; None if unknown, revoked or expired."""
        with self._factory.session() as s:
            session = s.query(UserSession).filter(UserSession.jti == jti).first()
            if session is None or session.is_revoked:
                return None
            # Normalize expires_at to UTC for comparison
            expires_utc = session.expires_at
            if expires_utc.tzinfo is None:
                expires_utc = expires_utc.replace(tzinfo=timezone.utc)
            if expires_utc < datetime.now(timezone.utc):
                return None
            return str(session.user_id)

    def live_auth_state(self, jti: str, user_id: str) -> dict | None:
        """One DB scope: None if the jti is unknown/revoked/expired or owned by another user; else the
        user's live {is_active, is_superuser, roles} (is_active False if the user row is gone)."""
        with self._factory.session() as s:
            session = s.query(UserSession).filter(UserSession.jti == jti).first()
            if session is None or session.is_revoked or str(session.user_id) != str(user_id):
                return None
            expires_utc = session.expires_at
            if expires_utc.tzinfo is None:
                expires_utc = expires_utc.replace(tzinfo=timezone.utc)
            if expires_utc < datetime.now(timezone.utc):
                return None
            user = s.get(User, uuid.UUID(str(user_id)), options=[selectinload(User.roles)])
            if user is None:
                return {"is_active": False, "is_superuser": False, "roles": []}
            return {"is_active": user.is_active, "is_superuser": user.is_superuser,
                    "roles": [r.name for r in user.roles]}

    def revoke(self, jti: str) -> bool:
        with self._factory.session() as s:
            session = s.query(UserSession).filter(UserSession.jti == jti).first()
            if session is None:
                return False
            session.is_revoked = True
            return True

    def revoke_all_for_user(self, user_id: uuid.UUID) -> int:
        """Set is_revoked=True on all live sessions for user (access or refresh still valid)."""
        with self._factory.session() as s:
            now = datetime.now(timezone.utc)
            sessions = (
                s.query(UserSession)
                .filter(
                    UserSession.user_id == user_id,
                    UserSession.is_revoked.is_(False),
                    _session_end() > now,
                )
                .all()
            )
            for session in sessions:
                session.is_revoked = True
            return len(sessions)

    def find_by_refresh_jti(self, refresh_jti: str) -> dict | None:
        """Find the live session whose current refresh jti matches (refresh not expired, not revoked)."""
        with self._factory.session() as s:
            session = self._live_by_refresh(s, refresh_jti)
            return self._serialize(session) if session else None

    def update_access(
        self,
        old_refresh_jti: str,
        new_jti: str,
        new_expires_at: datetime,
        new_refresh_jti: str,
        new_refresh_expires_at: datetime,
        user_id=None,
    ) -> bool:
        """Rotate access AND refresh token within the session row.

        Returns False if no live session holds old_refresh_jti. If old_refresh_jti
        was already rotated out, that is a token-theft signal: the whole session
        is revoked.
        """
        with self._factory.session() as s:
            session = self._live_by_refresh(s, old_refresh_jti)
            if session is None:
                self._revoke_if_rotated(s, old_refresh_jti, user_id)
                return False
            meta = session.meta or {}
            # Compare-and-swap on the access jti (changes every rotation): a concurrent
            # refresh with the same token that already won leaves rowcount 0 here.
            updated = (
                s.query(UserSession)
                .filter(
                    UserSession.id == session.id,
                    UserSession.jti == session.jti,
                    UserSession.is_revoked.is_(False),
                )
                .update(
                    {
                        UserSession.jti: new_jti,
                        UserSession.expires_at: new_expires_at,
                        UserSession.refresh_expires_at: new_refresh_expires_at,
                        UserSession.refresh_jti: new_refresh_jti,
                        UserSession.meta: {
                            **meta,
                            "refresh_jti": new_refresh_jti,
                            "rotated_refresh_jtis": [
                                *meta.get("rotated_refresh_jtis", []), old_refresh_jti
                            ][-_MAX_ROTATED:],  # bounded: replay detection covers recent rotations only
                            "last_activity_at": datetime.now(timezone.utc).isoformat(),
                        },
                    },
                    synchronize_session=False,
                )
            )
            if updated != 1:
                # Same refresh token used twice concurrently = reuse: revoke the session.
                s.query(UserSession).filter(UserSession.id == session.id).update(
                    {UserSession.is_revoked: True}, synchronize_session=False
                )
                return False
            return True

    def revoke_if_rotated(self, refresh_jti: str, user_id=None) -> bool:
        """Revoke the session that already rotated refresh_jti out. Returns True if one was found.

        Pass user_id (the token's sub) to scan only that user's sessions, not the whole table.
        """
        with self._factory.session() as s:
            return self._revoke_if_rotated(s, refresh_jti, user_id)

    def cleanup_expired(
        self, expired_grace_days: int = 1, revoked_grace_days: int = 7
    ) -> int:
        """Delete sessions safe to remove. Returns count deleted.

        Deletes rows where:
          - the session end (refresh_expires_at, else expires_at) < now - expired_grace_days
          - OR is_revoked=True AND updated_at < now - revoked_grace_days  (old revoked rows)
        """
        with self._factory.session() as s:
            now = datetime.now(timezone.utc)
            cutoff_expired = now - timedelta(days=expired_grace_days)
            cutoff_revoked = now - timedelta(days=revoked_grace_days)
            rows = (
                s.query(UserSession)
                .filter(
                    (_session_end() < cutoff_expired)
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

    @staticmethod
    def _live_by_refresh(s, refresh_jti: str):
        return (
            s.query(UserSession)
            .filter(
                UserSession.refresh_jti == refresh_jti,
                UserSession.is_revoked.is_(False),
                _session_end() > datetime.now(timezone.utc),
            )
            .first()
        )

    @staticmethod
    def _revoke_if_rotated(s, refresh_jti: str, user_id=None) -> bool:
        q = s.query(UserSession)
        if user_id is not None:
            q = q.filter(UserSession.user_id == uuid.UUID(str(user_id)))
        for session in q.all():
            if session.meta and refresh_jti in session.meta.get("rotated_refresh_jtis", []):
                session.is_revoked = True
                return True
        return False


_MAX_ROTATED = 5


def _session_end():
    """Refresh expiry when the row has one, else access expiry (legacy / no-refresh rows)."""
    return func.coalesce(UserSession.refresh_expires_at, UserSession.expires_at)
