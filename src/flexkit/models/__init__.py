# Import all ORM models here so Base.metadata is fully populated
# whenever anything from flexkit.models is imported.
#
# ORDER MATTERS for FK resolution:
#   - Client must come before User (users.client_id -> clients.id)
#   - Permission must come before role_permission (role_permissions.permission_id -> permissions.id)
#   - role_permission (association table) must come after both Role and Permission
from flexkit.models.api_key import ApiKey  # noqa: F401
from flexkit.models.client import Client  # noqa: F401  — must precede User
from flexkit.models.password_reset_token import PasswordResetToken  # noqa: F401
from flexkit.models.permission import (
    Permission,  # noqa: F401  — must precede role_permission
)
from flexkit.models.product import Product  # noqa: F401
from flexkit.models.role import Role  # noqa: F401
from flexkit.models.role_permission import (
    role_permissions,  # noqa: F401  — after Role + Permission
)
from flexkit.models.session import UserSession  # noqa: F401
from flexkit.models.user import User  # noqa: F401
from flexkit.models.user_permission import UserPermission  # noqa: F401
