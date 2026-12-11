from __future__ import annotations

import logging
import secrets
import threading
import time
from abc import ABC, abstractmethod

from flexkit.contracts.base import ActionRequest, ActionResult


class IService(ABC):
    @abstractmethod
    def execute(self, request: ActionRequest) -> ActionResult: ...


class SimpleService(IService):
    """Route ActionRequests to same-named methods automatically.

    Define one method per action. Return a plain dict (auto-wrapped into
    ActionResult) or an ActionResult directly. Any exception becomes a
    failed ActionResult so callers never see raw tracebacks.

    Example:
        class OrderService(SimpleService):
            def create(self, data: dict) -> dict:
                return {"order_id": db.insert(data)}

            def cancel(self, data: dict) -> dict:
                db.delete(data["order_id"])
                return {}

        # Called exactly like any other IService:
        service.execute(ActionRequest(action="create", data={...}))
    """

    def execute(self, request: ActionRequest) -> ActionResult:
        if not request.action or request.action.startswith("_"):
            return ActionResult(success=False, error=f"Unknown action: {request.action}")

        handler = getattr(self, request.action, None)
        if not callable(handler):
            return ActionResult(success=False, error=f"Unknown action: {request.action}")

        try:
            result = handler(request.data)
            if isinstance(result, ActionResult):
                return result
            if isinstance(result, dict):
                return ActionResult(success=True, data=result)
            return ActionResult(success=True)
        except Exception as exc:
            code = "forbidden" if isinstance(exc, PermissionError) else "not_found" if isinstance(exc, LookupError) else None
            return ActionResult(success=False, error=str(exc), error_code=code)


class StagingService(SimpleService):
    """Base for services that need preview-before-commit (multi-step forms, order confirmations).

    Views always call the same three actions regardless of which service:
        action="stage"   → stages changes, returns {"token": str, "preview": diff, **custom_data}
        action="confirm" → commits; data must carry {"token": <token from stage>}
        action="cancel"  → rolls back; data must carry the token (idempotent)

    Every stage() gets its own token, so concurrent callers never clobber each
    other. The token is bound to data["_caller_id"] at stage time and only that
    caller may confirm/cancel it. Routes set `_caller_id` from the authenticated
    caller and must overwrite any client-supplied value. Tokens expire after
    `ttl_seconds`; expired work is rolled back.

    Services only override _stage_impl(uow, data) which returns a dict.

    Example:
        class UserService(StagingService):
            def _stage_impl(self, uow, data):
                repo = uow.repo(UserRepository)
                user = repo.create(data)
                return {"user": {"id": user.id}}

    All exceptions raised by _stage_impl, commit(), or rollback() become
    ActionResult(success=False, error=...) automatically.
    """

    def __init__(self, factory, ttl_seconds: float | None = None, clock=time.monotonic,
                 max_pending: int = 20):
        self._factory = factory
        self._max_pending = max_pending  # each pending stage holds an open DB transaction
        if ttl_seconds is None:
            # shortcut: a stage holds a write transaction; SQLite has one writer, so keep it short.
            # Upgrade: stage in memory and write on confirm if Postgres lock contention shows up.
            sqlite = getattr(getattr(getattr(factory, "_engine", None), "dialect", None), "name", "") == "sqlite"
            ttl_seconds = 30 if sqlite else 300
        self._ttl = ttl_seconds
        self._clock = clock
        self._pending: dict[str, tuple] = {}  # token -> (uow, caller_id, expires_at)
        self._lock = threading.Lock()  # sync routes run in a thread pool

    def _stage_impl(self, uow, data: dict) -> dict:
        """Override this. Use uow.repo(MyRepo) to stage work.
        Returned dict is merged into ActionResult.data."""
        raise NotImplementedError

    @staticmethod
    def _release(uow) -> None:
        uow.rollback()
        uow.close()

    def _pop_expired(self, now: float) -> list:
        """Remove expired entries and return their UoWs. Caller holds self._lock."""
        stale = [t for t, (_, _, exp) in self._pending.items() if exp <= now]
        return [self._pending.pop(t)[0] for t in stale]

    def _arm_timer(self) -> None:
        timer = threading.Timer(self._ttl + 0.01, self._sweep)
        timer.daemon = True
        timer.start()

    def _sweep(self) -> None:
        with self._lock:
            expired = self._pop_expired(self._clock())
            pending = bool(self._pending)
        if pending:  # timer may fire just before expiry on coarse clocks (Windows): check again
            self._arm_timer()
        for uow in expired:
            try:
                self._release(uow)
            except Exception:
                logging.getLogger(__name__).exception("releasing expired stage failed")

    def _claim(self, data: dict):
        """Atomically remove and return the caller's live UoW; None if unknown/expired.

        Raises if the token is missing or belongs to another caller (entry kept).
        """
        token = data.get("token")
        if not token:
            raise ValueError("Missing staging token — pass the token returned by stage")
        now = self._clock()
        with self._lock:
            expired = self._pop_expired(now)
            entry = self._pending.get(token)
            if entry is not None and entry[1] != data.get("_caller_id"):
                raise PermissionError("Staging token belongs to another caller")
            if entry is not None:
                del self._pending[token]
        for uow in expired:  # DB work outside the lock
            self._release(uow)
        return entry[0] if entry else None

    def stage(self, data: dict) -> dict:
        caller_id = data.get("_caller_id")
        payload = {k: v for k, v in data.items() if k != "_caller_id"}
        self._sweep()
        with self._lock:
            if len(self._pending) >= self._max_pending:
                raise RuntimeError("Too many pending staged operations")
        uow = self._factory.unit_of_work()
        try:
            result = self._stage_impl(uow, payload)
            diff = uow.stage()
        except Exception:
            self._release(uow)
            raise
        token = secrets.token_urlsafe(16)
        now = self._clock()
        with self._lock:
            expired = self._pop_expired(now)  # abandoned stages must not hold UoWs forever
            self._pending[token] = (uow, caller_id, now + self._ttl)
        for stale_uow in expired:  # DB work outside the lock
            self._release(stale_uow)
        # Nobody may call again: free the write lock on our own once the TTL passes.
        self._arm_timer()
        return {"token": token, "preview": diff, **result}

    def confirm(self, data: dict) -> dict:
        uow = self._claim(data)
        if uow is None:
            raise LookupError("Nothing to confirm — token unknown or expired, call stage again")
        try:
            uow.commit()
            return {"confirmed": True}
        except Exception as e:
            uow.rollback()
            raise RuntimeError(f"Commit failed: {e}") from e
        finally:
            uow.close()

    def cancel(self, data: dict) -> dict:
        uow = self._claim(data)
        if uow is not None:
            self._release(uow)
        return {"cancelled": True}


class IRepository(ABC):
    @abstractmethod
    def get(self, id): ...

    @abstractmethod
    def list(self, **filters): ...

    @abstractmethod
    def create(self, data: dict): ...

    @abstractmethod
    def update(self, id, data: dict): ...

    @abstractmethod
    def delete(self, id) -> bool: ...

    @abstractmethod
    def paginate(self, page: int = 1, page_size: int = 20, **filters) -> dict: ...

    @abstractmethod
    def filter_by(self, **specs) -> list: ...


class INavigationAdapter(ABC):
    @abstractmethod
    def navigate_to(self, url: str) -> None: ...

    @abstractmethod
    def get_current_route(self) -> str: ...


class IErrorAdapter(ABC):
    @abstractmethod
    def show_error(self, message: str, fatal: bool = False) -> None: ...


class IFlexComponent(ABC):
    @abstractmethod
    def build(self) -> object: ...


class IEmailSender(ABC):
    """Send a single email message. Implementations: ConsoleSender (dev), SmtpSender (prod)."""

    @abstractmethod
    def send(self, *, to: str, subject: str, body: str) -> None: ...
