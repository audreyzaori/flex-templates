from __future__ import annotations

import time
from collections import deque


class MessageRate:
    """Sliding-window counter: allow() is True while under `limit` hits in the last `window` seconds."""

    def __init__(self, limit: int, window: float = 1.0, clock=time.monotonic):
        self.limit = limit
        self.window = window
        self.clock = clock
        self.timestamps: deque[float] = deque()

    def allow(self) -> bool:
        now = self.clock()
        while self.timestamps and self.timestamps[0] <= now - self.window:
            self.timestamps.popleft()
        if len(self.timestamps) >= self.limit:
            return False
        self.timestamps.append(now)
        return True
