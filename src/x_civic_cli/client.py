"""Minimal, compliant X API v2 client."""

import os
import time
import re
from uuid import uuid4
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import requests
from dotenv import load_dotenv
from requests_oauthlib import OAuth1

from .audit import DEFAULT_LOG_PATH, record_audit_event
from .rate_limit import RateLimitInfo, parse_rate_limit_headers, retry_delay

DEFAULT_BASE_URL = "https://api.x.com/2"
MAX_TWEET_LENGTH = 280


class XApiError(Exception):
    """Raised when X API returns an error response or credentials are missing."""

    def __init__(
        self,
        message: str,
        status_code: Optional[int] = None,
        rate_limit: Optional[RateLimitInfo] = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.rate_limit = rate_limit


class ThreadPublishError(XApiError):
    """A partial thread; completed results must not be sent again."""

    def __init__(self, message, completed, failed_index):
        super().__init__(message)
        self.completed = completed
        self.failed_index = failed_index


class XApiClient:
    """Lightweight X API v2 client supporting OAuth 1.0a (write) and Bearer (read)."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        api_secret: Optional[str] = None,
        access_token: Optional[str] = None,
        access_token_secret: Optional[str] = None,
        bearer_token: Optional[str] = None,
        base_url: str = DEFAULT_BASE_URL,
        timeout: int = 15,
        max_retries: int = 2,
        backoff_seconds: float = 1.0,
        audit_log_path: Optional[Path] = DEFAULT_LOG_PATH,
        max_wait_seconds: float = 60.0,
    ) -> None:
        self.api_key = api_key
        self.api_secret = api_secret
        self.access_token = access_token
        self.access_token_secret = access_token_secret
        self.bearer_token = bearer_token
        self.base_url = base_url.rstrip("/")
        if self.base_url != DEFAULT_BASE_URL:
            raise ValueError("Credentials may only be sent to the official https://api.x.com/2 endpoint")
        self.timeout = timeout
        self.max_retries = max_retries
        self.backoff_seconds = backoff_seconds
        self.audit_log_path = audit_log_path
        self.last_rate_limit: Optional[RateLimitInfo] = None
        self.max_wait_seconds = max_wait_seconds
        if timeout <= 0 or max_retries < 0 or backoff_seconds < 0 or max_wait_seconds < 0:
            raise ValueError("Invalid timeout, retry count or wait configuration")

    def _audit(self, **event):
        if self.audit_log_path is None:
            return None
        try:
            record_audit_event(log_path=self.audit_log_path, **event)
        except (OSError, ValueError) as exc:
            # A successful remote write remains successful if local logging fails.
            return f"Audit log failed ({type(exc).__name__}); retain the returned post ID."
        return None

    @classmethod
    def from_env(cls, env_file: Optional[str] = None) -> "XApiClient":
        """Create a client instance from environment variables (optionally loading .env)."""
        load_dotenv(dotenv_path=env_file)
        return cls(
            api_key=os.getenv("X_API_KEY"),
            api_secret=os.getenv("X_API_SECRET"),
            access_token=os.getenv("X_ACCESS_TOKEN"),
            access_token_secret=os.getenv("X_ACCESS_TOKEN_SECRET"),
            bearer_token=os.getenv("X_BEARER_TOKEN"),
        )

    def _oauth1(self) -> OAuth1:
        missing = [
            name
            for name, val in (
                ("X_API_KEY", self.api_key),
                ("X_API_SECRET", self.api_secret),
                ("X_ACCESS_TOKEN", self.access_token),
                ("X_ACCESS_TOKEN_SECRET", self.access_token_secret),
            )
            if not val
        ]
        if missing:
            raise XApiError(
                f"Missing OAuth 1.0a credentials: {', '.join(missing)}. "
                "Please configure them in your .env file."
            )
        return OAuth1(
            self.api_key,
            self.api_secret,
            self.access_token,
            self.access_token_secret,
        )

    def _request_with_retry(
        self, request_fn: Callable[[], requests.Response], write: bool = False
    ) -> Dict[str, Any]:
        """Execute an HTTP request with exponential backoff on 429 and 5xx responses."""
        attempt = 0
        while True:
            try:
                response = request_fn()
            except requests.RequestException as exc:
                raise XApiError("Network failure. " + (
                    "Write outcome is unknown; check the account before resending."
                    if write else "Read request failed."
                )) from exc
            self.last_rate_limit = parse_rate_limit_headers(response.headers)
            if response.ok:
                try:
                    data = response.json()
                    if not isinstance(data, dict):
                        raise ValueError("Expected JSON object")
                    return data
                except ValueError as exc:
                    raise XApiError("Invalid API response; check the account before resending a write.") from exc

            if write and 500 <= response.status_code < 600:
                raise XApiError("Server error: write outcome is unknown; no automatic resend. Check the account first.", response.status_code, self.last_rate_limit)
            retryable = response.status_code == 429 or (not write and 500 <= response.status_code < 600)
            if retryable and attempt < self.max_retries:
                delay = self.backoff_seconds * (2**attempt)
                delay = retry_delay(response.headers, delay)
                if delay > self.max_wait_seconds:
                    raise XApiError(f"Server requires waiting {delay:.0f}s; exceeds configured wait budget. Retry later.", response.status_code, self.last_rate_limit)
                time.sleep(delay)
                attempt += 1
                continue

            raise XApiError(
                f"X API request failed ({response.status_code}). Check permissions, quota and request parameters.",
                status_code=response.status_code,
                rate_limit=self.last_rate_limit,
            )

    def post_tweet(
        self,
        text: str,
        reply_to_id: Optional[str] = None,
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        """Publish a single post (or preview payload when dry_run=True)."""
        from .formatter import validate_text
        cleaned = validate_text(text)
        if reply_to_id and not re.fullmatch(r"[0-9]+|dry-run-id-[0-9]+", reply_to_id):
            raise ValueError("Reply ID must be numeric")

        payload: Dict[str, Any] = {"text": cleaned}
        if reply_to_id:
            payload["reply"] = {"in_reply_to_tweet_id": reply_to_id}

        if dry_run:
            warning = self._audit(action="post_tweet", payload=payload, dry_run=True, status="preview")
            result = {"dry_run": True, "payload": payload}
            if warning:
                result["audit_warning"] = warning
            return result

        operation_id = uuid4().hex
        auth = self._oauth1()
        try:
            data = self._request_with_retry(lambda: requests.post(
                f"{self.base_url}/tweets",
                auth=auth,
                json=payload,
                timeout=self.timeout,
                allow_redirects=False,
            ), write=True)
            if not isinstance(data.get("data"), dict) or not data["data"].get("id"):
                raise XApiError("Missing post ID; write outcome unknown. Check account before resending.")
        except XApiError:
            self._audit(action="post_tweet", payload=payload, dry_run=False,
                        status="failed_or_unknown", operation_id=operation_id)
            raise
        warning = self._audit(action="post_tweet", payload=payload, dry_run=False,
                             tweet_id=data["data"]["id"], operation_id=operation_id)
        if warning:
            data["audit_warning"] = warning
        return data

    def post_thread(
        self,
        posts: List[str],
        dry_run: bool = False,
    ) -> List[Dict[str, Any]]:
        """Publish a sequence of connected posts as a thread."""
        if not posts:
            raise ValueError("Thread must contain at least one post.")
        from .formatter import validate_text
        posts = [validate_text(text) for text in posts]

        results: List[Dict[str, Any]] = []
        reply_to_id: Optional[str] = None
        for idx, text in enumerate(posts):
            try:
                res = self.post_tweet(text=text, reply_to_id=reply_to_id, dry_run=dry_run)
            except (XApiError, OSError) as exc:
                ids = [r.get("data", {}).get("id") for r in results]
                raise ThreadPublishError(f"Thread stopped at item {idx + 1}; completed IDs: {ids}. {exc}", results, idx) from exc
            results.append(res)
            if dry_run:
                reply_to_id = f"dry-run-id-{idx + 1}"
            else:
                reply_to_id = res.get("data", {}).get("id")
        return results

    def get_user_by_username(self, username: str) -> Dict[str, Any]:
        """Fetch public user profile by username (requires Bearer Token)."""
        handle = username.lstrip("@").strip()
        if not re.fullmatch(r"[A-Za-z0-9_]{1,15}", handle):
            raise ValueError("Username must contain 1–15 ASCII letters, digits or underscores.")
        if not self.bearer_token:
            raise XApiError(
                "Missing X_BEARER_TOKEN. Please configure it in your .env file."
            )

        return self._request_with_retry(
            lambda: requests.get(
                f"{self.base_url}/users/by/username/{handle}",
                headers={"Authorization": f"Bearer {self.bearer_token}"},
                timeout=self.timeout,
                allow_redirects=False,
            )
        )
