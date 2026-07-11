"""Per-endpoint role override decorator.

Works with _REQUIRED_ROLES at module level (read by router_registry._apply_role_dependencies).

Usage:
    # module default — all endpoints require "admin"
    _REQUIRED_ROLES = ["admin"]

    @router.get("/list")
    def list_items(): ...           # inherits "admin"

    @router.delete("/{id}")
    @roles("superuser")             # overrides — requires "superuser" only
    def delete_item(id: str): ...

    @router.get("/stats")
    @roles()                        # clears module default — any authenticated user
    def stats(): ...
"""


def roles(*required_roles: str):
    """Decorator to override the module-level _REQUIRED_ROLES for a specific endpoint.

    @roles("admin", "editor")  — requires at least one of these roles
    @roles()                   — clears any module default; any authenticated user can access
    """
    def decorator(func):
        func.__required_roles__ = list(required_roles)
        return func
    return decorator
