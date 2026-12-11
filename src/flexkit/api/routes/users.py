"""
REST endpoints for the User resource — demonstrates both operation styles.

The User resource is the canonical example of the framework's API architecture:

1. IMMEDIATE operations (POST/GET/DELETE on /users/{id})
   One-shot CRUD. The service commits straight away — no preview, no rollback.

2. STAGED operations (/users/with-roles/stage|confirm|cancel)
   For multi-step work that benefits from a preview. `stage` returns a diff and
   a `token`, keeping the unit-of-work open; `confirm`/`cancel` take that token
   and only the caller who staged it may use it (tokens expire after a TTL).

An approval-required style (second person approves) is not provided: the old
bulk-delete/request|approve routes had no approver check and were removed.

All endpoints go through UserService.execute(ActionRequest(...)). Errors come
back as ActionResult(success=False, error=...) and are translated to 4xx HTTP.
"""
from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException, Query

from flexkit.auth.caller import Caller, get_caller
from flexkit.auth.roles import roles
from flexkit.contracts.base import ActionRequest, PaginatedResult
from flexkit.database.session import ConnectionRegistry
from flexkit.services.user_service import UserService

router = APIRouter(prefix="/users", tags=["users"])


# UserService is a *StagingService* — it carries in-flight units-of-work in
# `self._pending` (keyed by token) between stage() and confirm()/cancel(). The
# staged flow only works if the same instance handles the whole stage→confirm
# pair, so we cache
# one instance per registered factory rather than building a fresh service on
# every request the way a stateless service (e.g. RoleService) could.
_service_cache: dict[int, UserService] = {}


def get_service() -> UserService:
    factory = ConnectionRegistry.get()
    key = id(factory)
    service = _service_cache.get(key)
    if service is None:
        service = UserService(factory)
        _service_cache[key] = service
    return service


# ===== IMMEDIATE OPERATIONS =====

@router.post("", tags=["immediate"])
@roles("admin")
def create_user(data: dict, service: UserService = Depends(get_service)):
    """Create a user immediately (no roles attached). Requires admin role."""
    result = service.execute(ActionRequest(action="create", data=data))
    if not result.success:
        raise HTTPException(400, detail=result.error)
    return result.data


@router.get("", response_model=PaginatedResult, tags=["immediate"])
@roles("admin")
def list_users(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    service: UserService = Depends(get_service),
):
    """List users with page/page_size pagination. Returns PaginatedResult shape."""
    result = service.execute(ActionRequest(
        action="list",
        data={"page": page, "page_size": page_size},
    ))
    if not result.success:
        raise HTTPException(400, detail=result.error)
    return result.data


@router.get("/{user_id}", tags=["immediate"])
def get_user(
    user_id: str,
    caller: Caller = Depends(get_caller),
    service: UserService = Depends(get_service),
):
    """Get a user (with roles) by id. Allowed for the user themself or an admin."""
    caller.guard(user_id, bypass_roles=("admin",))
    result = service.execute(ActionRequest(action="get", data={"id": user_id}))
    if not result.success:
        raise HTTPException(404, detail=result.error)
    return result.data


@router.delete("/{user_id}", tags=["immediate"])
@roles("admin")
def delete_user(
    user_id: str, service: UserService = Depends(get_service), caller: Caller = Depends(get_caller),
):
    """Delete a user by id. Requires admin role."""
    if user_id == str(caller.id):
        raise HTTPException(400, detail="Cannot delete your own account")
    result = service.execute(ActionRequest(action="delete", data={"id": user_id}))
    if not result.success:
        raise HTTPException(404, detail=result.error)
    return result.data


# ===== STAGED OPERATIONS (preview / confirm / cancel) =====

@router.post("/with-roles/stage", tags=["staged"])
@roles("admin")
def stage_user_with_roles(
    data: dict, service: UserService = Depends(get_service), caller: Caller = Depends(get_caller),
):
    """Stage creation of a user with roles. Returns a preview diff and a token."""
    return _staged(service, "stage", data, caller)


@router.post("/with-roles/confirm", tags=["staged"])
@roles("admin")
def confirm_user_with_roles(
    data: dict = Body(default={}), service: UserService = Depends(get_service),
    caller: Caller = Depends(get_caller),
):
    """Commit the staged user-with-roles creation named by data["token"]."""
    return _staged(service, "confirm", data, caller)


@router.post("/with-roles/cancel", tags=["staged"])
@roles("admin")
def cancel_user_with_roles(
    data: dict = Body(default={}), service: UserService = Depends(get_service),
    caller: Caller = Depends(get_caller),
):
    """Cancel the staged user-with-roles creation named by data["token"]."""
    return _staged(service, "cancel", data, caller)


def _staged(service: UserService, action: str, data: dict, caller: Caller) -> dict:
    # _caller_id always comes from the JWT; a client-supplied value is overwritten.
    result = service.execute(ActionRequest(action=action, data={**data, "_caller_id": caller.id}))
    if not result.success:
        raise HTTPException({"forbidden": 403, "not_found": 404}.get(result.error_code, 400), detail=result.error)
    return result.data
