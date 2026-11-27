"""flexkit/__init__.py — the curated public re-export surface stays importable.

This is the one file in the migration with no other test touching it:
tests exercise flexkit.core.interfaces.SimpleService etc. directly via
submodule imports, so a typo in the top-level __init__.py re-export list
would otherwise pass the whole suite and only break for an actual consumer.
"""
import flexkit


def test_all_declared_exports_are_present():
    for name in flexkit.__all__:
        assert hasattr(flexkit, name), f"flexkit.{name} is in __all__ but missing"


def test_version_is_the_expected_string():
    assert flexkit.__version__ == "3.0.0"


def test_contracts_are_exported():
    from flexkit.contracts.base import ActionRequest, ActionResult, Event
    assert flexkit.ActionRequest is ActionRequest
    assert flexkit.ActionResult is ActionResult
    assert flexkit.Event is Event


def test_core_service_types_are_exported():
    from flexkit.core.interfaces import IService, SimpleService, StagingService
    assert flexkit.IService is IService
    assert flexkit.SimpleService is SimpleService
    assert flexkit.StagingService is StagingService


def test_event_bus_is_exported():
    from flexkit.core.events import EventBus
    assert flexkit.EventBus is EventBus


def test_database_and_repository_types_are_exported():
    from flexkit.database.session import ConnectionRegistry, SessionFactory
    from flexkit.database.uow import UnitOfWork
    from flexkit.repositories.base import AbstractRepository
    assert flexkit.ConnectionRegistry is ConnectionRegistry
    assert flexkit.SessionFactory is SessionFactory
    assert flexkit.UnitOfWork is UnitOfWork
    assert flexkit.AbstractRepository is AbstractRepository


def test_app_config_is_exported():
    from flexkit.config.settings import AppConfig
    assert flexkit.AppConfig is AppConfig
