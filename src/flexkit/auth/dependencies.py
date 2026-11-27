from fastapi import Depends

from flexkit.auth.caller import Caller, get_caller


def get_current_user(caller: Caller = Depends(get_caller)) -> dict:
    """Backward-compat alias: return Caller fields as a plain dict."""
    return {
        "id": caller.id,
        "roles": caller.roles,
        "is_superuser": caller.is_superuser,
        "jti": caller.jti,
    }
