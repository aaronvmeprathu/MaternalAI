"""Small process-local login limiter for development and single-instance deployments."""

from __future__ import annotations

import os
import threading
import time
from collections import defaultdict, deque


class LoginRateLimiter:
    def __init__(self) -> None:
        self._attempts: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    @property
    def max_attempts(self) -> int:
        return int(os.getenv("MATERNALAI_LOGIN_MAX_ATTEMPTS", "5"))

    @property
    def window_seconds(self) -> int:
        return int(os.getenv("MATERNALAI_LOGIN_WINDOW_SECONDS", "300"))

    def allowed(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            attempts = self._attempts[key]
            while attempts and now - attempts[0] >= self.window_seconds:
                attempts.popleft()
            return len(attempts) < self.max_attempts

    def record_failure(self, key: str) -> None:
        with self._lock:
            self._attempts[key].append(time.monotonic())

    def reset(self, key: str) -> None:
        with self._lock:
            self._attempts.pop(key, None)


login_rate_limiter = LoginRateLimiter()
