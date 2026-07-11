from flexkit.repositories.base import AbstractRepository
from flexkit.models.client import Client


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
