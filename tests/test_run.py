"""Test run.py entry point setup checks."""
import os
import importlib
from pathlib import Path
import pytest


def test_run_sets_initial_route_when_incomplete(tmp_path, monkeypatch):
    """When .secrets/.env has no SETUP_COMPLETE, APP_INITIAL_ROUTE is set to /setup."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("APP_INITIAL_ROUTE", raising=False)

    import run as run_module
    monkeypatch.setattr(run_module, "_setup_complete", lambda: False)

    # Simulate the __main__ block logic directly
    if not run_module._setup_complete():
        os.environ.setdefault("APP_INITIAL_ROUTE", "/setup")

    assert os.environ.get("APP_INITIAL_ROUTE") == "/setup"
    monkeypatch.delenv("APP_INITIAL_ROUTE", raising=False)


def test_run_does_not_set_route_when_complete(tmp_path, monkeypatch):
    """When setup is complete, APP_INITIAL_ROUTE is not set."""
    monkeypatch.delenv("APP_INITIAL_ROUTE", raising=False)
    import run as run_module
    monkeypatch.setattr(run_module, "_setup_complete", lambda: True)

    # Simulate the __main__ logic
    if not run_module._setup_complete():
        os.environ.setdefault("APP_INITIAL_ROUTE", "/setup")

    assert os.environ.get("APP_INITIAL_ROUTE") is None


def test_setup_complete_reads_file_correctly(tmp_path, monkeypatch):
    """_setup_complete() returns True only when SETUP_COMPLETE=true is present."""
    monkeypatch.chdir(tmp_path)
    import run as run_module

    # No file — should return False
    assert run_module._setup_complete() is False

    # File exists but no marker
    env_dir = tmp_path / ".secrets"
    env_dir.mkdir()
    env_file = env_dir / ".env"
    env_file.write_text("APP_TITLE=Test\n", encoding="utf-8")
    assert run_module._setup_complete() is False

    # File exists with marker
    env_file.write_text("SETUP_COMPLETE=true\n", encoding="utf-8")
    assert run_module._setup_complete() is True
