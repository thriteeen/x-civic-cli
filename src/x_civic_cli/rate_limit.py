"""Rate-limit header parsing utilities for X API v2."""

from dataclasses import dataclass
from typing import Mapping, Optional
from email.utils import parsedate_to_datetime
import time


def retry_delay(headers: Mapping[str, str], fallback: float) -> float:
    """Honor both server deadlines; never retry before either deadline."""
    lowered = {k.lower(): v for k, v in headers.items()}
    now = time.time()
    delays = [max(0.0, fallback)]
    reset = _to_int(lowered.get("x-rate-limit-reset"))
    if reset is not None:
        delays.append(max(0.0, reset - now) + 1)
    value = lowered.get("retry-after")
    if value:
        try:
            delays.append(max(0.0, float(value)))
        except ValueError:
            try:
                delays.append(max(0.0, parsedate_to_datetime(value).timestamp() - now))
            except (ValueError, TypeError, OverflowError):
                pass
    return max(delays)


@dataclass(frozen=True)
class RateLimitInfo:
    """Represents X API rate-limit status extracted from HTTP response headers."""

    limit: Optional[int] = None
    remaining: Optional[int] = None
    reset_epoch: Optional[int] = None

    @property
    def is_exhausted(self) -> bool:
        """Return True when remaining quota is explicitly zero."""
        return self.remaining is not None and self.remaining <= 0


def _to_int(value: Optional[str]) -> Optional[int]:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def parse_rate_limit_headers(headers: Mapping[str, str]) -> RateLimitInfo:
    """Parse standard X API v2 rate-limit headers (case-insensitive)."""
    lowered = {k.lower(): v for k, v in headers.items()}
    return RateLimitInfo(
        limit=_to_int(lowered.get("x-rate-limit-limit")),
        remaining=_to_int(lowered.get("x-rate-limit-remaining")),
        reset_epoch=_to_int(lowered.get("x-rate-limit-reset")),
    )
