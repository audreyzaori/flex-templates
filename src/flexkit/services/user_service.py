from __future__ import annotations

import logging
import uuid

from sqlalchemy.exc import IntegrityError

from flexkit.contracts.base import ActionRequest
from flexkit.core.interfaces import StagingService
from flexkit.database.session import SessionFactory
from flexkit.repositories.password_reset_token_repository import (
    PasswordResetTokenRepository,
)
from flexkit.repositories.role_repository import RoleRepository
from flexkit.repositories.session_repository import SessionRepository
from flexkit.repositories.user_repository import UserRepository
from flexkit.security.password import hash_password, verify_password

_USER_LIST_FIELDS = frozenset({"id", "username", "email", "status", "is_active", "roles"})

MIN_PASSWORD_LENGTH = 10

# Verified against when the login is unknown, so a miss costs the same bcrypt time as a hit.
_DUMMY_HASH = hash_password("dummy-password-for-timing")[0]


def _check_password(plain: str) -> None:
    if len(plain or "") < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters")
    if len(plain.encode("utf-8")) > 72:  # bcrypt's hard input limit
        raise ValueError("Password must be at most 72 bytes")


class UserService(StagingService):
    """Supports both immediate and staged operations.

    Immediate (SimpleService-style): get, list, create, delete — one shot, no preview.
    Staged (StagingService-style): stage → confirm/cancel for multi-step operations
    that need a preview (e.g. creating a user and assigning roles in one transaction).
    """

    def __init__(self, factory: SessionFactory, email_sender=None):
        super().__init__(factory)
        if email_sender is None:
            from flexkit.email.console_sender import ConsoleSender
            email_sender = ConsoleSender()
        self._email_sender = email_sender

    # ===== IMMEDIATE OPERATIONS (SimpleService style) =====

    def get(self, data: dict) -> dict:
        repo = UserRepository(self._factory)
        user = repo.get(uuid.UUID(data["id"]))
        if user is None:
            raise ValueError(f"User {data['id']} not found")
        return {
            "id": str(user.id),
            "username": user.username,
            "email": user.email,
            "roles": [{"id": str(r.id), "name": r.name} for r in user.roles],
        }

    def list(self, data: dict) -> dict:
        repo = UserRepository(self._factory)
        page = data.get("page", 1)
        page_size = data.get("page_size", 20)
        result = repo.paginate(page=page, page_size=page_size)
        result["items"] = [
            {k: (str(v) if k == "id" else v) for k, v in item.items() if k in _USER_LIST_FIELDS}
            for item in result["items"]
        ]
        return result

    def create(self, data: dict) -> dict:
        """Immediate create. Plain 'password' is hashed internally — never accepts pre-hashed credentials."""
        plain = data.get("password", "")
        _check_password(plain)
        password_hash, salt = hash_password(plain)
        repo = UserRepository(self._factory)
        user = repo.create({
            "username": data["username"],
            "email": data["email"],
            "password_hash": password_hash,
            "salt": salt,
        })
        return {
            "id": str(user.id),
            "username": user.username,
            "email": user.email,
            "is_active": user.is_active,
        }

    def delete(self, data: dict) -> dict:
        repo = UserRepository(self._factory)
        deleted = repo.delete(uuid.UUID(data["id"]))
        if not deleted:
            raise ValueError(f"User {data['id']} not found")
        return {"deleted": True}

    def authenticate(self, data: dict) -> dict:
        """Verify login + password. Returns user dict on success, raises ValueError on failure."""
        login = data.get("username", "")
        password = data.get("password", "")
        repo = UserRepository(self._factory)
        user = repo.find_for_auth(login)
        stored = user["password_hash"] if user else _DUMMY_HASH
        if not verify_password(password, stored) or user is None:
            raise ValueError("Invalid credentials")
        if not user["is_active"]:
            raise ValueError("Account is disabled")
        return {
            "id": user["id"],
            "username": user["username"],
            "email": user["email"],
            "roles": user["roles"],
            "is_superuser": user.get("is_superuser", False),
        }

    # ===== STAGED OPERATION (StagingService style) =====

    def _stage_impl(self, uow, data: dict) -> dict:
        """Stage creation with roles — complex operation needs preview."""
        repo = uow.repo(UserRepository)
        role_repo = uow.repo(RoleRepository)

        plain = data.get("password", "")
        _check_password(plain)
        password_hash, salt = hash_password(plain)

        user = repo.create({
            "username": data["username"],
            "email": data["email"],
            "password_hash": password_hash,
            "salt": salt,
        })

        if role_ids := data.get("role_ids"):
            for role_id in role_ids:
                role = role_repo.get(uuid.UUID(role_id) if isinstance(role_id, str) else role_id)
                if role:
                    user.roles.append(role)

        return {"user_id": str(user.id), "role_count": len(user.roles)}

    # ===== CONVENIENCE WRAPPERS (no ActionRequest needed) =====

    def get_user(self, user_id: str | uuid.UUID) -> dict:
        user_id_str = str(user_id)
        return self.execute(ActionRequest(action="get", data={"id": user_id_str})).data

    def list_users(self) -> list[dict]:
        result = self.execute(ActionRequest(action="list", data={}))
        return result.data.get("items", [])

    def create_user(self, username: str, email: str, password: str) -> dict:
        result = self.execute(ActionRequest(action="create", data={
            "username": username,
            "email": email,
            "password": password,
        }))
        return result.data

    def delete_user(self, user_id: str | uuid.UUID) -> bool:
        user_id_str = str(user_id)
        result = self.execute(ActionRequest(action="delete", data={"id": user_id_str}))
        return result.success

    def stage_user_with_roles(
        self, username: str, email: str, password: str, role_ids: list[str | uuid.UUID]
    ) -> dict:
        """Stage user creation with roles; the returned dict carries the confirm/cancel token."""
        role_ids_str = [str(rid) for rid in role_ids]
        result = self.execute(ActionRequest(action="stage", data={
            "username": username,
            "email": email,
            "password": password,
            "role_ids": role_ids_str,
        }))
        return result.data

    def confirm_staged(self, token: str) -> bool:
        """Confirm the staged user creation named by the token from stage_user_with_roles."""
        result = self.execute(ActionRequest(action="confirm", data={"token": token}))
        return result.success

    def cancel_staged(self, token: str) -> bool:
        """Cancel the staged user creation named by the token from stage_user_with_roles."""
        result = self.execute(ActionRequest(action="cancel", data={"token": token}))
        return result.success

    def authenticate_user(self, username: str, password: str) -> dict:
        """Wrapper: raise ValueError on bad credentials, return user dict on success."""
        result = self.execute(ActionRequest(
            action="authenticate",
            data={"username": username, "password": password},
        ))
        if not result.success:
            raise ValueError(result.error)
        return result.data

    def register(self, data: dict) -> dict:
        """Public registration. Raises ValueError on duplicate username or email."""
        repo = UserRepository(self._factory)
        # Check username first so the error is deterministic regardless of which
        # DB constraint fires first (SQLite fires email before username when both
        # columns are simultaneously duplicated).
        if repo.filter_by(username=data["username"]):
            raise ValueError("Username already registered")
        try:
            return self.create(data)
        except IntegrityError as exc:
            # Use orig (the raw DB error) for precise column detection; the full
            # SQLAlchemy message always includes the INSERT column list, which
            # makes "username" appear even for email-constraint violations.
            orig = str(exc.orig).lower()
            if "email" in orig:
                raise ValueError("Email already registered") from exc
            if "username" in orig:
                raise ValueError("Username already registered") from exc
            raise

    def request_reset(self, data: dict) -> dict:
        """Request a password reset token. Sends email (console in dev, SMTP in prod)."""
        email = data.get("email", "")
        if not email:
            raise ValueError("email is required")

        repo = UserRepository(self._factory)
        token_repo = PasswordResetTokenRepository(self._factory)

        users = repo.filter_by(email=email)
        if not users:
            return {
                "message": "If that email is registered, a reset email has been sent",
                "expires_in": 900,
            }

        user_id = users[0]["id"]   # uuid.UUID directly from _serialize — do NOT wrap in uuid.UUID()
        token_str = token_repo.create_for_user(user_id)

        # shortcut: DB-write timing still differs for known emails; pad/queue if timing attacks matter
        try:
            self._email_sender.send(
                to=email,
                subject="Password reset request",
                body=(
                    f"You requested a password reset.\n\n"
                    f"Your reset token: {token_str}\n\n"
                    f"This token expires in 15 minutes.\n"
                    f"If you did not request this, ignore this message."
                ),
            )
        except Exception:
            logging.getLogger(__name__).exception("password reset email failed")

        return {
            "message": "If that email is registered, a reset email has been sent",
            "expires_in": 900,
        }

    def reset_password(self, data: dict) -> dict:
        """Reset a user's password using a valid reset token. Raises ValueError if invalid/expired.

        Token consume, password change and revoking all the user's sessions commit together.
        """
        _check_password(data.get("new_password", ""))
        password_hash, salt = hash_password(data["new_password"])
        with self._factory.unit_of_work() as uow:
            user_id = uow.repo(PasswordResetTokenRepository).consume(data["token"])
            if user_id is None:
                raise ValueError("Invalid or expired reset token")
            uow.repo(UserRepository).update(user_id, {"password_hash": password_hash, "salt": salt})
            uow.repo(SessionRepository).revoke_all_for_user(user_id)
            uow.commit()
        return {"success": True}
