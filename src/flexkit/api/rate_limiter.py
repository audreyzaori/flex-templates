"""
RateLimiter — sliding-window rate limiter as a FastAPI dependency.

Uses Redis via CacheRegistry when available; falls back to an in-process
dict (safe for single-process / test deployments).

Usage:
    limiter = RateLimiter(limit=60, window=60)

    @router.get("/")
    def endpoint(_: None = Depends(limiter)):
        ...
"""
from __future__ import annotations

import threading
import time
from typing import Callable

from fastapi import HTTPException, Request


def client_key(request: Request, trusted_proxy: bool = False) -> str:
    """Identify the caller for rate limiting.

    X-Forwarded-For is client-controlled, so it is ignored unless the app sits
    behind a trusted proxy. Then the right-most entry is used: it is the one
    our proxy appended; anything to its left may be spoofed.
    shortcut: assumes exactly one trusted proxy hop, add a hop count if you chain proxies.
    """
    if trusted_proxy:
        hops = [h.strip() for h in request.headers.get("x-forwarded-for", "").split(",")]
        if hops[-1]:
            return hops[-1]
    return request.client.host if request.client else "unknown"


class RateLimiter:
    def __init__(
        self,
        limit: int,
        window: int = 60,
        trusted_proxy: bool = False,
        clock: Callable[[], float] = time.time,
        redis_retry_seconds: int = 30,
    ):
        self._redis_retry_seconds = redis_retry_seconds
        self._limit = limit
        self._window = window
        self._trusted_proxy = trusted_proxy
        self._clock = clock
        self._local: dict[str, list[float]] = {}
        self._next_prune = 0.0
        self._redis_retry_at = 0.0  # after an outage, stay local until this time
        self._lock = threading.Lock()  # sync routes run in a thread pool

    def __call__(self, request: Request) -> None:
        # limiter identity in the key: login and general limiters share one Redis
        self.hit(f"{client_key(request, self._trusted_proxy)}")

    def hit(self, subject: str) -> None:
        """Count one hit for `subject` (an IP, a username...); raise 429 past the limit."""
        key = f"rl:{self._limit}:{self._window}:{subject}"
        if self._clock() >= self._redis_retry_at and self._redis_available():
            if self._redis_retry_at:  # recovering: claim the probe so concurrent requests stay local
                self._redis_retry_at = self._clock() + self._redis_retry_seconds
            self._check_redis(key)
        else:
            self._check_local(key)

    def _redis_available(self) -> bool:
        try:
            from flexkit.services.cache_registry import CacheRegistry
            CacheRegistry.get("redis")
            return True
        except Exception:
            return False

    def _check_redis(self, key: str) -> None:
        from flexkit.services.cache_registry import CacheRegistry
        redis = CacheRegistry.get("redis")
        try:
            count = redis.hit_window({"key": key, "window": self._window})["count"]
        except Exception:  # outage: degrade to per-process limiting rather than 500
            self._redis_retry_at = self._clock() + self._redis_retry_seconds
            return self._check_local(key)
        self._redis_retry_at = 0.0
        if count > self._limit:
            raise HTTPException(status_code=429, detail="Too many requests")

    def _check_local(self, key: str) -> None:
        with self._lock:
            now = self._clock()
            cutoff = now - self._window
            if now >= self._next_prune:  # sweep idle clients at most once per window
                self._local = {k: ts for k, ts in self._local.items() if ts[-1] > cutoff}
                self._next_prune = now + self._window
            timestamps = self._local.get(key, [])
            timestamps = [t for t in timestamps if t > cutoff]
            timestamps.append(now)
            self._local[key] = timestamps
            if len(timestamps) > self._limit:
                raise HTTPException(status_code=429, detail="Too many requests")
