"""Small thread-safe cache with a safe stale-data fallback.

The dashboard reads several public data sources.  A temporary provider outage
must not turn into a dashboard outage, so services keep their last successful
payload and label it as stale when a refresh fails.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from threading import RLock
from typing import Callable, Generic, TypeVar


Payload = TypeVar("Payload")


@dataclass(frozen=True)
class CacheRead(Generic[Payload]):
    """A cached payload plus enough state for an honest UI label."""

    value: Payload
    is_stale: bool
    cached_at: datetime
    last_error: str | None = None


class ResilientCache(Generic[Payload]):
    """Cache successful values and use them only as an explicit fallback."""

    def __init__(
        self,
        ttl_seconds: int,
        *,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self.ttl = timedelta(seconds=max(1, int(ttl_seconds)))
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._lock = RLock()
        self._value: Payload | None = None
        self._cached_at: datetime | None = None
        self._last_error: str | None = None

    def get_or_refresh(self, loader: Callable[[], Payload]) -> CacheRead[Payload]:
        """Return a fresh value, or the last good value marked as stale."""

        now = self._now()
        with self._lock:
            if self._value is not None and self._cached_at is not None:
                if now - self._cached_at <= self.ttl:
                    return CacheRead(
                        value=deepcopy(self._value),
                        is_stale=False,
                        cached_at=self._cached_at,
                        last_error=self._last_error,
                    )

        try:
            fresh_value = loader()
        except Exception as exc:  # Services translate provider failures to UI data.
            message = _safe_error_message(exc)
            with self._lock:
                self._last_error = message
                if self._value is not None and self._cached_at is not None:
                    return CacheRead(
                        value=deepcopy(self._value),
                        is_stale=True,
                        cached_at=self._cached_at,
                        last_error=message,
                    )
            raise

        with self._lock:
            self._value = deepcopy(fresh_value)
            self._cached_at = now
            self._last_error = None
            return CacheRead(
                value=deepcopy(fresh_value),
                is_stale=False,
                cached_at=now,
            )

    def health_state(self) -> str:
        """Return a compact component state without triggering an external call."""

        with self._lock:
            if self._value is None:
                return "unavailable" if self._last_error else "not_loaded"
            if self._cached_at is None:
                return "unavailable"
            if self._now() - self._cached_at > self.ttl:
                return "degraded"
            return "ok"


def _safe_error_message(error: Exception) -> str:
    """Keep a provider exception useful but bounded before exposing it to a UI."""

    message = " ".join(str(error).split())
    return message[:240] or error.__class__.__name__
