import secrets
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
            return ActionResult(success=False, error=str(exc))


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

    def __init__(self, factory, ttl_seconds: float = 300, clock=time.monotonic):
        self._factory = factory
        self._ttl = ttl_seconds
        self._clock = clock
        self._pending: dict[str, tuple] = {}  # token -> (uow, caller_id, expires_at)

    def _stage_impl(self, uow, data: dict) -> dict:
        """Override this. Use uow.repo(MyRepo) to stage work.
        Returned dict is merged into ActionResult.data."""
        raise NotImplementedError

    def _discard(self, token: str) -> None:
        uow = self._pending.pop(token)[0]
        uow.rollback()
        uow.close()

    def _owned(self, data: dict) -> str | None:
        """Return the caller's live token, None if unknown/expired; raise if not theirs."""
        now = self._clock()
        for stale in [t for t, (_, _, exp) in self._pending.items() if exp <= now]:
            self._discard(stale)
        token = data.get("token")
        if not token:
            raise ValueError("Missing staging token — pass the token returned by stage")
        entry = self._pending.get(token)
        if entry is None:
            return None
        if entry[1] != data.get("_caller_id"):
            raise PermissionError("Staging token belongs to another caller")
        return token

    def stage(self, data: dict) -> dict:
        caller_id = data.get("_caller_id")
        payload = {k: v for k, v in data.items() if k != "_caller_id"}
        uow = self._factory.unit_of_work()
        try:
            result = self._stage_impl(uow, payload)
            diff = uow.stage()
        except Exception:
            uow.rollback()
            uow.close()
            raise
        token = secrets.token_urlsafe(16)
        self._pending[token] = (uow, caller_id, self._clock() + self._ttl)
        return {"token": token, "preview": diff, **result}

    def confirm(self, data: dict) -> dict:
        token = self._owned(data)
        if token is None:
            raise RuntimeError("Nothing to confirm — token unknown or expired, call stage again")
        uow = self._pending.pop(token)[0]
        try:
            uow.commit()
            return {"confirmed": True}
        except Exception as e:
            uow.rollback()
            raise RuntimeError(f"Commit failed: {e}") from e
        finally:
            uow.close()

    def cancel(self, data: dict) -> dict:
        token = self._owned(data)
        if token is not None:
            self._discard(token)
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
