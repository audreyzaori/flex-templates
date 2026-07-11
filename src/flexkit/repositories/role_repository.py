from flexkit.models.role import Role
from flexkit.repositories.base import AbstractRepository


class RoleRepository(AbstractRepository[Role]):
    model = Role
