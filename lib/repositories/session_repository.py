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
