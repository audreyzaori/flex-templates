"""FlexKit — Flet + FastAPI SDK with standardized contracts and DI."""
from flexkit.config.settings import AppConfig
from flexkit.contracts.base import ActionRequest, ActionResult, Event
from flexkit.core.events import EventBus
from flexkit.core.interfaces import IService, SimpleService, StagingService
from flexkit.database.session import ConnectionRegistry, SessionFactory
from flexkit.database.uow import UnitOfWork
from flexkit.repositories.base import AbstractRepository

__version__ = "3.0.1"

__all__ = [
    "__version__",
    "ActionRequest",
    "ActionResult",
    "Event",
    "IService",
    "SimpleService",
    "StagingService",
    "EventBus",
    "ConnectionRegistry",
    "SessionFactory",
    "UnitOfWork",
    "AbstractRepository",
    "AppConfig",
]
