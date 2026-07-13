# Import all models so they register on Base.metadata; order is not
# significant — SQLAlchemy resolves FK dependencies itself.
from flexkit.models.api_key import ApiKey  # noqa: F401
from flexkit.models.client import Client  # noqa: F401
from flexkit.models.password_reset_token import PasswordResetToken  # noqa: F401
from flexkit.models.permission import Permission  # noqa: F401
from flexkit.models.product import Product  # noqa: F401
from flexkit.models.role import Role  # noqa: F401
from flexkit.models.role_permission import role_permissions  # noqa: F401
from flexkit.models.session import UserSession  # noqa: F401
from flexkit.models.user import User  # noqa: F401
from flexkit.models.user_permission import UserPermission  # noqa: F401
