"""REDIS_URL[_ID] / REDIS_PASSWORD[_ID] registration from a mapping (os.environ in containers)."""
import main
import pytest

from flexkit.services.cache_registry import CacheRegistry


@pytest.fixture
def calls(monkeypatch):
    built, registered = [], {}

    def builder(host, port, password):
        built.append((host, port, password))
        return object()

    monkeypatch.setitem(main._CACHE_BUILDERS, "REDIS", builder)
    monkeypatch.setattr(CacheRegistry, "register", staticmethod(lambda name, a: registered.update({name: a})))
    return built, registered


def test_url_password_is_used(calls):
    main._register_caches_from_vault({"REDIS_URL": "redis://:secret@cache:6380"})
    assert calls[0] == [("cache", 6380, "secret")]


def test_explicit_password_key_wins(calls):
    main._register_caches_from_vault({"REDIS_URL": "redis://:urlpw@cache:6379", "REDIS_PASSWORD": "explicit"})
    assert calls[0] == [("cache", 6379, "explicit")]


def test_url_without_port_or_password(calls):
    main._register_caches_from_vault({"REDIS_URL": "redis://cache"})
    assert calls[0] == [("cache", None, "")]
    assert list(calls[1]) == ["redis"]


def test_unrelated_url_keys_ignored(calls):
    main._register_caches_from_vault({"DATABASE_URL": "postgresql://x", "REDIS_URL_B": "redis://b:6379"})
    assert list(calls[1]) == ["redis_b"]


def test_url_password_is_percent_decoded(calls):
    main._register_caches_from_vault({"REDIS_URL": "redis://:p%40ss@cache:6379"})
    assert calls[0] == [("cache", 6379, "p@ss")]
