from collections import defaultdict, deque
from time import monotonic

from starlette import status

from .config import get_settings
from .errors import ApiError


class InProcessRateLimiter:
    """Sliding-window limiter. Single-process only; production would use Redis."""

    def __init__(self) -> None:
        self._hits: defaultdict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str, limit: int, window_seconds: int) -> None:
        if not get_settings().rate_limit_enabled:
            return
        now = monotonic()
        hits = self._hits[key]
        while hits and now - hits[0] >= window_seconds:
            hits.popleft()
        if len(hits) >= limit:
            raise ApiError(
                status.HTTP_429_TOO_MANY_REQUESTS,
                "RATE_LIMITED",
                "Too many requests. Please wait and try again.",
            )
        hits.append(now)

    def reset(self) -> None:
        self._hits.clear()


limiter = InProcessRateLimiter()
