import uuid

from fastapi import Depends, HTTPException

from flexkit.auth.dependencies import get_current_user
from flexkit.database.session import ConnectionRegistry
from flexkit.repositories.permission_repository import PermissionRepository


def _get_permission_repo() -> PermissionRepository:
    return PermissionRepository(ConnectionRegistry.get())


def requires(permission: str):
    """Dependency factory — enforces a named permission.

    Usage:
        @router.get("/reports", dependencies=[requires("read:reports")])
        def get_reports(): ...
    """
    async def check(
        current_user: dict = Depends(get_current_user),
        repo: PermissionRepository = Depends(_get_permission_repo),
    ) -> dict:
        if current_user.get("is_superuser"):
            return current_user
        effective = repo.get_effective_permissions(uuid.UUID(current_user["id"]))
        if permission not in effective:
            raise HTTPException(status_code=403, detail=f"Requires permission: {permission}")
        return current_user

    return Depends(check)
