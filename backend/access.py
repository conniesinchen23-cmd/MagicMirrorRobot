"""Small standard-library access-code gate for temporary shared deployments.

The access code stays in an environment variable. Browsers receive only a
signed, time-limited, HttpOnly session token; the original code is never sent
back to the client or embedded in static assets.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from collections.abc import Callable


ACCESS_COOKIE_NAME = "magic_mirror_access"
DEFAULT_SESSION_TTL_SECONDS = 12 * 60 * 60


class AccessCodeGate:
    """Verify a shared invitation code and issue signed, expiring cookies."""

    def __init__(
        self,
        access_code: str | None,
        *,
        session_secret: str | None = None,
        session_ttl_seconds: int = DEFAULT_SESSION_TTL_SECONDS,
        time_source: Callable[[], float] = time.time,
    ) -> None:
        self._access_code = _clean_secret(access_code)
        self._session_secret = _clean_secret(session_secret) or secrets.token_urlsafe(32)
        self._session_ttl_seconds = max(60, int(session_ttl_seconds))
        self._time_source = time_source

    @property
    def enabled(self) -> bool:
        """Return whether requests should require an access-code session."""

        return self._access_code is not None

    @property
    def session_ttl_seconds(self) -> int:
        """Return the cookie lifetime for the response configuration."""

        return self._session_ttl_seconds

    def verify_code(self, submitted_code: str | None) -> bool:
        """Compare an untrusted submitted code without timing leaks."""

        if not self.enabled or not isinstance(submitted_code, str):
            return False
        return secrets.compare_digest(submitted_code.strip(), self._access_code)

    def issue_token(self) -> str:
        """Create a signed opaque token that proves a successful login."""

        now = int(self._time_source())
        payload = {
            "access": True,
            "issued_at": now,
            "expires_at": now + self._session_ttl_seconds,
            "nonce": secrets.token_urlsafe(12),
        }
        encoded_payload = _urlsafe_encode(
            json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
        )
        signature = hmac.new(
            self._session_secret.encode("utf-8"),
            encoded_payload.encode("ascii"),
            hashlib.sha256,
        ).digest()
        return f"{encoded_payload}.{_urlsafe_encode(signature)}"

    def is_authorized(self, token: str | None) -> bool:
        """Validate the cookie signature and expiry without retaining sessions."""

        if not self.enabled or not isinstance(token, str):
            return False
        try:
            encoded_payload, encoded_signature = token.split(".", maxsplit=1)
            expected_signature = hmac.new(
                self._session_secret.encode("utf-8"),
                encoded_payload.encode("ascii"),
                hashlib.sha256,
            ).digest()
            supplied_signature = _urlsafe_decode(encoded_signature)
            if not hmac.compare_digest(expected_signature, supplied_signature):
                return False
            payload = json.loads(_urlsafe_decode(encoded_payload).decode("utf-8"))
        except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
            return False

        if not isinstance(payload, dict) or payload.get("access") is not True:
            return False
        expires_at = payload.get("expires_at")
        return isinstance(expires_at, int) and int(self._time_source()) < expires_at


def _clean_secret(value: str | None) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    return cleaned or None


def _urlsafe_encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _urlsafe_decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + padding)
