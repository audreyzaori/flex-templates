import bcrypt
from flexkit.repositories.base import AbstractRepository
from flexkit.models.api_key import ApiKey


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
