"""x-civic-cli: Lightweight, rate-limit-aware Python CLI and SDK starter for X API v2."""

from .client import XApiClient, XApiError
from .rate_limit import RateLimitInfo, parse_rate_limit_headers

__all__ = [
    "XApiClient",
    "XApiError",
    "RateLimitInfo",
    "parse_rate_limit_headers",
]
__version__ = "0.1.0"
