"""First-time setup service — writes config to .secrets/.env and delegates vault ops."""
from __future__ import annotations

import secrets as _secrets_mod
from pathlib import Path

from flexkit.contracts.base import ActionRequest, ActionResult
from flexkit.core.interfaces import SimpleService


class SetupService(SimpleService):
    """Orchestrate first-time app setup.

    All step state is persisted as _SETUP_<STEP>=done|skipped lines in the
    env file so it survives restarts. The vault is touched only via
    vault_service.execute() — never directly.
    """

    def __init__(self, env_path: str, vault_service, events=None):
        self._env_path = Path(env_path)
        self._vault_service = vault_service
        self._events = events

    # ── Public helper (used by run.py via direct call, not ActionRequest) ──

    def is_complete(self) -> bool:
        """Return True if SETUP_COMPLETE=true is present in the env file."""
        if not self._env_path.exists():
            return False
        return "SETUP_COMPLETE=true" in self._env_path.read_text(encoding="utf-8")

    # ── Private .env helpers ───────────────────────────────────────────────

    def _read_env(self) -> dict[str, str]:
        """Parse KEY=VALUE lines. Ignores blank lines and comments."""
        if not self._env_path.exists():
            return {}
        result: dict[str, str] = {}
        for raw in self._env_path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            result[key.strip()] = value.strip()
        return result

    def _write_env(self, updates: dict[str, str]) -> None:
        """Merge updates into the env file. Creates file + parent dirs if missing."""
        self._env_path.parent.mkdir(parents=True, exist_ok=True)
        current = self._read_env()
        current.update(updates)
        self._env_path.write_text(
            "\n".join(f"{k}={v}" for k, v in current.items()) + "\n",
            encoding="utf-8",
        )

    # ── Actions ────────────────────────────────────────────────────────────

    def status(self, data: dict) -> dict:
        current = self._read_env()

        def _step(key: str) -> str:
            return current.get(f"_SETUP_{key.upper()}", "pending")

        vault_done = _step("vault") == "done"
        steps = {
            "app_identity": _step("app_identity"),
            "vault":        _step("vault"),
            "database":     "locked" if not vault_done else _step("database"),
            "admin":        _step("admin"),
            "auth":         _step("auth"),
            "network":      _step("network"),
            "rate_limits":  _step("rate_limits"),
        }
        required = ["app_identity", "vault", "database", "admin"]
        required_done = all(steps[s] == "done" for s in required)
        return {
            "complete":      current.get("SETUP_COMPLETE") == "true",
            "required_done": required_done,
            "steps":         steps,
        }

    def save_app_identity(self, data: dict) -> dict:
        updates = {
            "APP_TITLE":   data.get("app_title", "My App"),
            "APP_VERSION": data.get("app_version", "1.0.0"),
            "APP_ENV":     data.get("app_env", "development"),
            "_SETUP_APP_IDENTITY": "done",
        }
        if not self._read_env().get("JWT_SECRET_KEY"):
            updates["JWT_SECRET_KEY"] = _secrets_mod.token_hex(32)
        self._write_env(updates)
        return {"step": "app_identity", "status": "done"}

    def save_admin(self, data: dict) -> dict:
        email    = data.get("admin_email", "")
        password = data.get("admin_password", "")
        if not email or not password:
            raise ValueError("admin_email and admin_password are required")
        self._write_env({
            "ADMIN_EMAIL":    email,
            "ADMIN_PASSWORD": password,
            "_SETUP_ADMIN":   "done",
        })
        return {"step": "admin", "status": "done"}

    def save_auth(self, data: dict) -> dict:
        self._write_env({
            "JWT_EXPIRE_MINUTES":          str(data.get("jwt_expire_minutes", 30)),
            "JWT_REFRESH_ENABLED":         str(data.get("jwt_refresh_enabled", False)).lower(),
            "SESSION_IDLE_TIMEOUT_MINUTES": str(data.get("session_idle_timeout_minutes", 30)),
            "SESSION_ENFORCEMENT":          str(data.get("session_enforcement", True)).lower(),
            "_SETUP_AUTH": "done",
        })
        return {"step": "auth", "status": "done"}

    def save_network(self, data: dict) -> dict:
        self._write_env({
            "HOST":         data.get("host", "127.0.0.1"),
            "PORT":         str(data.get("port", 8080)),
            "CORS_ORIGINS": data.get("cors_origins", "http://localhost:3000"),
            "_SETUP_NETWORK": "done",
        })
        return {"step": "network", "status": "done"}

    def save_rate_limits(self, data: dict) -> dict:
        self._write_env({
            "RATE_LIMIT_PER_MINUTE":       str(data.get("rate_limit_per_minute", 60)),
            "RATE_LIMIT_LOGIN_PER_MINUTE": str(data.get("rate_limit_login_per_minute", 10)),
            "_SETUP_RATE_LIMITS": "done",
        })
        return {"step": "rate_limits", "status": "done"}

    def skip_auth(self, data: dict) -> dict:
        self._write_env({"_SETUP_AUTH": "skipped"})
        return {"step": "auth", "status": "skipped"}

    def skip_network(self, data: dict) -> dict:
        self._write_env({"_SETUP_NETWORK": "skipped"})
        return {"step": "network", "status": "skipped"}

    def skip_rate_limits(self, data: dict) -> dict:
        self._write_env({"_SETUP_RATE_LIMITS": "skipped"})
        return {"step": "rate_limits", "status": "skipped"}

    def bootstrap_vault(self, data: dict) -> dict:
        result = self._vault_service.execute(ActionRequest(action="bootstrap"))
        if not result.success:
            raise RuntimeError(result.error)
        master_key = result.data["master_key"]
        unlock = self._vault_service.execute(
            ActionRequest(action="unlock", data={"key": master_key})
        )
        if not unlock.success:
            raise RuntimeError(f"Auto-unlock after bootstrap failed: {unlock.error}")
        self._write_env({"_SETUP_VAULT": "done"})
        return {
            "step":        "vault",
            "status":      "done",
            "master_key":  master_key,
            "confirm_key": result.data["confirm_key"],
        }

    def save_database(self, data: dict) -> dict:
        status = self._vault_service.execute(ActionRequest(action="status"))
        if not status.success or not status.data.get("unlocked"):
            raise RuntimeError("Vault must be unlocked before saving the database URL")
        url = data.get("database_postgres", "")
        if not url:
            raise ValueError("database_postgres is required")
        set_r = self._vault_service.execute(
            ActionRequest(action="set", data={"key": "DATABASE_POSTGRES", "value": url})
        )
        if not set_r.success:
            raise RuntimeError(set_r.error)
        save_r = self._vault_service.execute(ActionRequest(action="save", data={}))
        if not save_r.success:
            raise RuntimeError(save_r.error)
        self._write_env({"_SETUP_DATABASE": "done"})
        return {"step": "database", "status": "done"}

    def complete(self, data: dict) -> dict:
        s = self.status({})
        if not s["required_done"]:
            raise RuntimeError(
                "All 4 required steps (app_identity, vault, database, admin) must be done"
            )
        self._write_env({"SETUP_COMPLETE": "true"})
        if self._events:
            self._events.emit("setup.complete", {})
        self._vault_service.execute(ActionRequest(action="lock"))
        return {"complete": True}
