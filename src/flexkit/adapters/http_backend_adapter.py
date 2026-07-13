"""HttpBackendAdapter — IBackendAdapter over HTTP.

Drop-in replacement for ServiceBackendAdapter. Swap one line in main.py:

    # In-process (current):
    backend = ServiceBackendAdapter(factory, user_service, scheduler)

    # HTTP (local or remote):
    backend = HttpBackendAdapter(base_url="http://localhost:8080")
    # backend = HttpBackendAdapter(base_url="https://api.example.com")

HTTPS is required for non-localhost URLs — ValueError at construction time.
JWT is stored in RAM only (_HttpSession._token), never logged or written to disk.

Pass _client (a TestClient or custom httpx.Client) to bypass URL validation
and use a test transport. Used by tests/conftest.py http_backend fixture.
"""
from __future__ import annotations

import httpx

from flexkit.adapters.auth_adapter import IAuthAdapter
from flexkit.adapters.backend_adapter import IBackendAdapter
from flexkit.adapters.http_auth_adapter import HttpAuthAdapter
from flexkit.adapters.http_roles_adapter import HttpRoleAdapter
from flexkit.adapters.http_scheduler_adapter import HttpSchedulerAdapter
from flexkit.adapters.http_session import _HttpSession
from flexkit.adapters.http_users_adapter import HttpUserAdapter
from flexkit.adapters.roles_adapter import IRoleAdapter
from flexkit.adapters.scheduler_adapter import ISchedulerAdapter
from flexkit.adapters.users_adapter import IUserAdapter


class HttpBackendAdapter(IBackendAdapter):
    def __init__(self, base_url: str, _client: httpx.Client | None = None):
        session          = _HttpSession(base_url, _client)
        self._auth       = HttpAuthAdapter(session)
        self._users      = HttpUserAdapter(session)
        self._roles      = HttpRoleAdapter(session)
        self._scheduler  = HttpSchedulerAdapter(session)

    @property
    def auth(self) -> IAuthAdapter:           return self._auth
    @property
    def users(self) -> IUserAdapter:          return self._users
    @property
    def roles(self) -> IRoleAdapter:          return self._roles
    @property
    def scheduler(self) -> ISchedulerAdapter: return self._scheduler
