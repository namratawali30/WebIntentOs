import os
import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, status


class SlidingWindowRateLimiter:
    """Thread-safe in-memory sliding-window rate limiter."""

    def __init__(self) -> None:
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(
        self,
        key: str,
        limit: int,
        window_seconds: int,
    ) -> tuple[bool, int]:
        """
        Check whether a request for `key` is within `limit` over `window_seconds`.

        Returns (allowed, retry_after_seconds).
        """
        if limit <= 0 or window_seconds <= 0:
            return True, 0

        now = time.monotonic()
        cutoff = now - window_seconds

        with self._lock:
            bucket = self._events[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

            if len(bucket) >= limit:
                retry_after = max(1, int(bucket[0] + window_seconds - now) + 1)
                return False, retry_after

            bucket.append(now)
            return True, 0

    def reset(self) -> None:
        """Clear all tracked rate-limit buckets."""
        with self._lock:
            self._events.clear()


auth_rate_limiter = SlidingWindowRateLimiter()


def enforce_rate_limit(
    key: str,
    env_var: str,
    default_limit: int,
    window_seconds: int = 60,
) -> None:
    """Enforce a sliding-window rate limit configured via environment variable."""
    raw_limit = os.getenv(env_var)
    try:
        limit = int(raw_limit) if raw_limit is not None else default_limit
    except ValueError:
        limit = default_limit

    raw_window = os.getenv("AUTH_RATE_WINDOW_SECONDS")
    try:
        window = int(raw_window) if raw_window is not None else window_seconds
    except ValueError:
        window = window_seconds

    allowed, retry_after = auth_rate_limiter.allow(key, limit, window)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded. Please try again later.",
            headers={"Retry-After": str(retry_after)},
        )
