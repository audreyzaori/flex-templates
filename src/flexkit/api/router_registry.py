"""
mount_routes — auto-discover and mount every router in the given packages
(default: flexkit.api.routes). Pass packages=["flexkit.api.routes", "myapp.routes"]
to add your own; a later package's same-named module overrides an earlier one's.

Each route module is mounted through the v1 contract router:
  - Modules with _PUBLIC_ROUTER = True  → public sub-router (rate limited, no auth)
  - All other modules                   → protected sub-router (rate limited + Bearer JWT)

Role inheritance:
  - Modules with _REQUIRED_ROLES = ["admin"]   → every endpoint in that file requires "admin"
  - Per-endpoint @roles("superuser")           → overrides the module default
  - Per-endpoint @roles()                      → clears the module default (any auth user)

Drop a new file in routes/ that defines `router = APIRouter(...)` and it is
protected automatically — no manual registration, no forgotten auth.
"""
from __future__ import annotations

import importlib
import pkgutil

from fastapi import FastAPI

# Sentinel distinguishes "no @roles() decorator" from "@roles() with empty list"
_UNSET = object()


def _apply_role_dependencies(router, module) -> None:
    """Wire role requirements onto each route in *router* before it is included.

    For each APIRoute:
      - If the endpoint has @roles(*r)  → use r  (empty list = clear, no role check)
      - Elif module has _REQUIRED_ROLES → inherit it
      - Else                            → no role dep added (JWT auth only)

    Must be called BEFORE include_router so the route copies pick up the added deps.
    """
    from fastapi import Depends
    from fastapi.routing import APIRoute

    from flexkit.auth.caller import Caller, get_caller

    def _role_check(*roles: str):
        def _check(caller: Caller = Depends(get_caller)) -> None:
            caller.require(*roles)
        _check._flex_role_check = True
        return _check

    module_roles = getattr(module, "_REQUIRED_ROLES", None)
    for route in router.routes:
        if not isinstance(route, APIRoute):
            continue
        # Idempotent: routers are shared module objects, so drop deps from an earlier call.
        route.dependencies[:] = [d for d in route.dependencies
                                 if not getattr(d.dependency, "_flex_role_check", False)]
        endpoint_roles = getattr(route.endpoint, "__required_roles__", _UNSET)
        if endpoint_roles is not _UNSET:
            # Explicit @roles() decorator — use it (empty list = cleared, no dep)
            if endpoint_roles:
                route.dependencies.append(Depends(_role_check(*endpoint_roles)))
        elif module_roles:
            # Inherit module default
            route.dependencies.append(Depends(_role_check(*module_roles)))


def mount_routes(app: FastAPI, config=None, packages: list[str] | None = None) -> None:
    if config is None:
        from flexkit.config.settings import AppConfig
        config = AppConfig()
    if packages is None:
        packages = ["flexkit.api.routes"]
    from flexkit.api.v1 import make_v1_router
    v1_router, public, protected = make_v1_router(config)

    _owner: dict[str, str] = {}  # module basename -> package that claimed it
    for package in reversed(packages):
        mod = importlib.import_module(package)
        for _, name, _ in pkgutil.iter_modules(mod.__path__):
            existing_owner = _owner.get(name)
            if existing_owner is not None:
                print(
                    f"Route module '{name}' in '{package}' is overridden "
                    f"by '{existing_owner}' — skipping."
                )
                continue
            _owner[name] = package
            sub = importlib.import_module(f"{package}.{name}")
            if hasattr(sub, "public_router"):
                public.include_router(sub.public_router)
            if hasattr(sub, "router"):
                target = public if getattr(sub, "_PUBLIC_ROUTER", False) else protected
                _apply_role_dependencies(sub.router, sub)
                target.include_router(sub.router)
            if hasattr(sub, "ws_router"):
                app.include_router(sub.ws_router, prefix="/ws")

    v1_router.include_router(public)
    v1_router.include_router(protected)
    app.include_router(v1_router)
