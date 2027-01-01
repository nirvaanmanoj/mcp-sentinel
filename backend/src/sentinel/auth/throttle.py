"""Limits password guessing.

Counts attempts per account over a short sliding window. Per account rather than per IP,
because client IPs behind a proxy can be forged. The short window caps guessing while limiting
how long an attacker can keep the real owner out.

State is in memory: it resets on restart and is per process, which suits the single-instance
deployment. Running several instances would need a shared store.
"""

import time
from collections import deque
from collections.abc import Callable


class TooManyAttemptsError(Exception):
    def __init__(self, retry_after_seconds: int) -> None:
        super().__init__("too many attempts")
        self.retry_after_seconds = retry_after_seconds


class AttemptThrottle:
    def __init__(
        self,
        max_attempts: int = 5,
        window_seconds: float = 60,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._max_attempts = max_attempts
        self._window = window_seconds
        self._clock = clock
        self._attempts: dict[str, deque[float]] = {}

    def register(self, key: str) -> None:
        """Count an attempt *before* checking it, so parallel guesses cannot slip through."""
        now = self._clock()
        self._discard_expired(now)
        attempts = self._attempts.setdefault(key, deque())
        if len(attempts) >= self._max_attempts:
            raise TooManyAttemptsError(int(attempts[0] + self._window - now) + 1)
        attempts.append(now)

    def reset(self, key: str) -> None:
        self._attempts.pop(key, None)

    def _discard_expired(self, now: float) -> None:
        for key, attempts in list(self._attempts.items()):
            while attempts and attempts[0] <= now - self._window:
                attempts.popleft()
            if not attempts:
                del self._attempts[key]
