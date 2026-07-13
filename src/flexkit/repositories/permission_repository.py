import uuid

from flexkit.models.permission import Permission
from flexkit.models.user_permission import UserPermission
from flexkit.repositories.base import AbstractRepository


class PermissionRepository(AbstractRepository[Permission]):
    model = Permission

    def get_effective_permissions(self, user_id: uuid.UUID) -> set[str]:
        from flexkit.models.user import User
        with self._factory.session() as s:
            user = s.get(User, user_id)
            if user is None:
                return set()
            effective: set[str] = set()
            for role in user.roles:
                for perm in role.permissions:
                    effective.add(perm.name)
            overrides = s.query(UserPermission).filter(
                UserPermission.user_id == user_id
            ).all()
            for override in overrides:
                perm = s.get(Permission, override.permission_id)
                if perm is None:
                    continue
                if override.granted:
                    effective.add(perm.name)
                else:
                    effective.discard(perm.name)
            return effective

    def grant_permission(self, user_id: uuid.UUID, permission_name: str) -> bool:
        with self._factory.session() as s:
            perm = s.query(Permission).filter(Permission.name == permission_name).first()
            if perm is None:
                return False
            existing = s.query(UserPermission).filter(
                UserPermission.user_id == user_id,
                UserPermission.permission_id == perm.id,
            ).first()
            if existing:
                existing.granted = True
            else:
                s.add(UserPermission(user_id=user_id, permission_id=perm.id, granted=True))
            return True

    def revoke_permission(self, user_id: uuid.UUID, permission_name: str) -> bool:
        with self._factory.session() as s:
            perm = s.query(Permission).filter(Permission.name == permission_name).first()
            if perm is None:
                return False
            existing = s.query(UserPermission).filter(
                UserPermission.user_id == user_id,
                UserPermission.permission_id == perm.id,
            ).first()
            if existing:
                existing.granted = False
            else:
                s.add(UserPermission(user_id=user_id, permission_id=perm.id, granted=False))
            return True
