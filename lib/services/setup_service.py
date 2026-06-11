"""First-time setup service — writes config to .secrets/.env and delegates vault ops."""
from __future__ import annotations

import secrets as _secrets_mod
from pathlib import Path

from lib.contracts.base import ActionRequest, ActionResult
from lib.core.interfaces import SimpleService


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
