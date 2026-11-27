"""Config fallbacks must be loud: logged in dev, fatal in production."""
import builtins
import logging

import pytest

from flexkit.config.fallbacks import loud_fallback
from flexkit.config.settings import AppConfig
from flexkit.factory.config import FrameworkConfig


def test_missing_env_file_logs_debug_not_warning(tmp_path, monkeypatch, caplog):
    monkeypatch.chdir(tmp_path)  # no .secrets/.env here
    with caplog.at_level(logging.DEBUG, logger="flexkit.config.settings"):
        AppConfig()
    recs = [r for r in caplog.records if r.name == "flexkit.config.settings"]
    assert any(r.levelno == logging.DEBUG for r in recs)
    assert not any(r.levelno >= logging.WARNING for r in recs)


def test_dotenv_import_error_warns(monkeypatch, caplog):
    real = builtins.__import__

    def fake(name, *a, **k):
        if name == "dotenv":
            raise ImportError("no dotenv")
        return real(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", fake)
    with caplog.at_level(logging.WARNING, logger="flexkit.config.settings"):
        AppConfig()
    assert any(r.levelno == logging.WARNING and "dotenv" in r.message for r in caplog.records)


def test_fallback_warns_in_dev(caplog):
    with caplog.at_level(logging.WARNING):
        loud_fallback(AppConfig(app_env="development"), "SQLite dev.db fallback")
    assert any("SQLite dev.db fallback" in r.message for r in caplog.records)


@pytest.mark.parametrize("what", ["SQLite dev.db fallback", "create_tables fallback"])
def test_fallback_raises_in_production(what):
    with pytest.raises(RuntimeError, match=what):
        loud_fallback(AppConfig(app_env="production"), what)


def test_app_env_read_from_environment(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    with pytest.raises(RuntimeError):
        loud_fallback(AppConfig(), "x")


def test_dev_nav_default_false_and_configurable(monkeypatch):
    monkeypatch.delenv("DEV_NAV", raising=False)
    assert AppConfig().dev_nav is False
    monkeypatch.setenv("DEV_NAV", "true")
    assert AppConfig().dev_nav is True


def test_login_limit_defaults_aligned():
    assert AppConfig().rate_limit_login_per_minute == 5
    assert FrameworkConfig().rate_limit_login_per_minute == 5
