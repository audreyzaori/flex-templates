"""Unit tests for RateLimiter — in-memory fallback only (no Redis required)."""
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from flexkit.api.rate_limiter import RateLimiter


def _req(host: str = "127.0.0.1") -> MagicMock:
    req = MagicMock()
    req.client.host = host
    return req


def test_allows_requests_under_limit():
    """Requests up to the limit succeed without raising."""
    limiter = RateLimiter(limit=3, window=60)
    req = _req()
    for _ in range(3):
        limiter(req)  # no exception


def test_raises_429_when_limit_exceeded():
    """The request immediately after the limit raises HTTP 429."""
    limiter = RateLimiter(limit=3, window=60)
    req = _req()
    for _ in range(3):
        limiter(req)
    with pytest.raises(HTTPException) as exc:
        limiter(req)
    assert exc.value.status_code == 429
    assert exc.value.detail == "Too many requests"


def test_tracks_clients_independently():
    """Filling one client's bucket does not affect a different client."""
    limiter = RateLimiter(limit=2, window=60)
    for _ in range(2):
        limiter(_req("10.0.0.1"))
    limiter(_req("10.0.0.2"))  # different client — no exception


def test_expired_timestamps_are_evicted():
    """Timestamps older than window are discarded; bucket refills after window."""
    import time
    limiter = RateLimiter(limit=2, window=1)  # 1-second window
    req = _req()
    for _ in range(2):
        limiter(req)
    time.sleep(1.05)
    limiter(req)  # window expired — no exception


def _xff_req(host: str, xff: str) -> MagicMock:
    req = _req(host)
    req.headers = {"x-forwarded-for": xff}
    return req


def test_no_client_host_does_not_500():
    """request.client is None (e.g. some ASGI transports) -> keyed as 'unknown'."""
    from flexkit.api.rate_limiter import client_key
    req = MagicMock()
    req.client = None
    req.headers = {}
    assert client_key(req) == "unknown"
    RateLimiter(limit=1)(req)  # no exception


def test_forwarded_ip_ignored_unless_trusted():
    """A spoofed X-Forwarded-For must not give a fresh bucket by default."""
    limiter = RateLimiter(limit=1, window=60)
    limiter(_xff_req("10.0.0.9", "1.1.1.1"))
    with pytest.raises(HTTPException) as exc:
        limiter(_xff_req("10.0.0.9", "2.2.2.2"))
    assert exc.value.status_code == 429


def test_forwarded_ip_honored_when_trusted():
    """Behind a trusted proxy, the hop the proxy appended identifies the client."""
    from flexkit.api.rate_limiter import client_key
    req = _xff_req("10.0.0.9", "6.6.6.6, 1.1.1.1")
    assert client_key(req, trusted_proxy=True) == "1.1.1.1"
    assert client_key(req) == "10.0.0.9"
    limiter = RateLimiter(limit=1, window=60, trusted_proxy=True)
    limiter(_xff_req("10.0.0.9", "1.1.1.1"))
    limiter(_xff_req("10.0.0.9", "2.2.2.2"))  # different real client
    with pytest.raises(HTTPException):
        limiter(_xff_req("10.0.0.9", "spoof, 1.1.1.1"))  # left-most part is ignored


def test_local_store_prunes_old_keys():
    """Idle clients are dropped from _local once their window has passed."""
    now = [1000.0]
    limiter = RateLimiter(limit=5, window=60, clock=lambda: now[0])
    for i in range(50):
        limiter(_req(f"10.0.1.{i}"))
    assert len(limiter._local) == 50
    now[0] += 61
    limiter(_req("10.0.2.1"))
    assert list(limiter._local) == ["rl:5:60:10.0.2.1"]


def test_redis_path_uses_public_adapter_method(monkeypatch):
    """Redis path goes through the adapter's dict API, not its private client."""
    from flexkit.services.cache_registry import CacheRegistry
    adapter = MagicMock(spec=["hit_window"])
    adapter.hit_window.return_value = {"count": 3}
    monkeypatch.setattr(CacheRegistry, "get", staticmethod(lambda name: adapter))
    limiter = RateLimiter(limit=2, window=60)
    with pytest.raises(HTTPException) as exc:
        limiter(_req("10.0.0.1"))
    assert exc.value.status_code == 429
    adapter.hit_window.assert_called_once()
    assert adapter.hit_window.call_args.args[0]["key"] == "rl:2:60:10.0.0.1"


def test_limiters_with_different_limits_do_not_share_redis_counts(monkeypatch):
    """Login (5/min) and general (60/min) limiters on one Redis keep separate counters."""
    from flexkit.services.cache_registry import CacheRegistry
    counts: dict[str, int] = {}

    class FakeRedis:
        def hit_window(self, data):
            counts[data["key"]] = counts.get(data["key"], 0) + 1
            return {"count": counts[data["key"]]}

    fake = FakeRedis()
    monkeypatch.setattr(CacheRegistry, "get", staticmethod(lambda name: fake))
    login, general = RateLimiter(limit=5, window=60), RateLimiter(limit=60, window=60)
    for _ in range(10):
        general(_req("10.0.0.9"))
    for _ in range(5):
        login(_req("10.0.0.9"))  # general traffic must not eat the login budget
    with pytest.raises(HTTPException):
        login(_req("10.0.0.9"))


def test_redis_outage_falls_back_to_local(monkeypatch):
    """A registered but unreachable Redis must not turn into a 500."""
    from flexkit.services.cache_registry import CacheRegistry
    adapter = MagicMock(spec=["hit_window"])
    adapter.hit_window.side_effect = ConnectionError("redis down")
    monkeypatch.setattr(CacheRegistry, "get", staticmethod(lambda name: adapter))
    limiter = RateLimiter(limit=1)
    req = _req("10.0.0.9")
    limiter(req)  # falls back to the local store instead of raising
    with pytest.raises(HTTPException) as exc:
        limiter(req)
    assert exc.value.status_code == 429


def test_redis_outage_is_not_retried_every_request(monkeypatch):
    from flexkit.services.cache_registry import CacheRegistry
    adapter = MagicMock(spec=["hit_window"])
    adapter.hit_window.side_effect = ConnectionError("redis down")
    monkeypatch.setattr(CacheRegistry, "get", staticmethod(lambda name: adapter))
    limiter = RateLimiter(limit=10)
    for _ in range(3):
        limiter(_req("10.0.0.8"))
    assert adapter.hit_window.call_count == 1


def test_redis_retry_seconds_is_configurable(monkeypatch):
    from flexkit.services.cache_registry import CacheRegistry
    adapter = MagicMock(spec=["hit_window"])
    adapter.hit_window.side_effect = ConnectionError("redis down")
    monkeypatch.setattr(CacheRegistry, "get", staticmethod(lambda name: adapter))
    now = [0.0]
    limiter = RateLimiter(limit=10, clock=lambda: now[0], redis_retry_seconds=5)
    limiter(_req("10.0.0.7"))
    now[0] = 6
    limiter(_req("10.0.0.7"))  # past the cooldown: Redis is tried again
    assert adapter.hit_window.call_count == 2


def test_only_one_request_probes_redis_after_outage(monkeypatch):
    from flexkit.services.cache_registry import CacheRegistry
    now = [1000.0]
    limiter = RateLimiter(limit=10, clock=lambda: now[0])
    adapter = MagicMock(spec=["hit_window"])

    def down(_):
        if now[0] > 1100:  # during the probe, a second request arrives
            limiter(_req("10.0.0.10"))
        raise ConnectionError("redis down")

    adapter.hit_window.side_effect = down
    monkeypatch.setattr(CacheRegistry, "get", staticmethod(lambda name: adapter))
    limiter(_req("10.0.0.9"))  # trips the outage
    now[0] = 1200.0
    limiter(_req("10.0.0.9"))  # the probe; the nested request must stay local
    assert adapter.hit_window.call_count == 2


def test_redis_recovers_after_successful_probe(monkeypatch):
    from flexkit.services.cache_registry import CacheRegistry
    now = [1000.0]
    limiter = RateLimiter(limit=10, clock=lambda: now[0])
    adapter = MagicMock(spec=["hit_window"])
    adapter.hit_window.side_effect = [ConnectionError("down"), {"count": 1}, {"count": 1}]
    monkeypatch.setattr(CacheRegistry, "get", staticmethod(lambda name: adapter))
    limiter(_req())  # outage
    now[0] = 1200.0
    limiter(_req())  # probe succeeds
    limiter(_req())  # same instant: must use Redis again, not stay local
    assert adapter.hit_window.call_count == 3


def test_local_limiter_counts_exactly_under_threads():
    import threading
    limiter = RateLimiter(limit=100)
    request = MagicMock()
    request.client.host = "1.1.1.1"
    request.headers = {}
    blocked = []

    def worker():
        for _ in range(50):
            try:
                limiter(request)
            except HTTPException:
                blocked.append(1)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(blocked) == 300
