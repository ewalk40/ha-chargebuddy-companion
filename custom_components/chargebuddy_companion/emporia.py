"""Read-only Emporia account and charger discovery."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from time import monotonic
from typing import TYPE_CHECKING, Any

from .sessions import ChargeEvent, InvalidHistory, history_params, parse_history

if TYPE_CHECKING:
    from aiohttp import ClientSession

COGNITO = "https://cognito-idp.us-east-2.amazonaws.com/"
DEVICES = "https://c-api.emporiaenergy.com/v1/customers/devices"
SESSIONS = "https://c-api.emporiaenergy.com/v1/devices/evses/sessions"
CLIENT_ID = "4qte47jbstod8apnfic0bunmrq"


class EmporiaError(Exception):
    """Unexpected service response."""


class AuthenticationError(EmporiaError):
    """Emporia rejected the account credentials or session."""


class _ExpiredToken(AuthenticationError):
    """The service explicitly reported token expiration."""


class _RejectedCredentials(AuthenticationError):
    """Cognito rejected the supplied login or refresh token."""


class ConnectionFailure(EmporiaError):
    """Temporary network or service failure."""


class RateLimited(EmporiaError):
    """Requests must pause before trying again."""

    def __init__(self, retry_after: str | None) -> None:
        super().__init__("Emporia rate limit reached")
        self.retry_after = _retry_seconds(retry_after)


def _retry_seconds(value: str | None) -> float:
    if value:
        try:
            value = value.strip()
            if value.isascii() and value.isdecimal():
                return float(int(value))
            date = parsedate_to_datetime(value)
            return max(0, (date - datetime.now(timezone.utc)).total_seconds())
        except (ValueError, TypeError, OverflowError):
            pass
    return 60


@dataclass(frozen=True)
class Charger:
    device_id: str
    name: str


class EmporiaClient:
    """Use a caller-owned HA HTTP session and keep tokens in memory."""

    def __init__(self, session: ClientSession, email: str, password: str) -> None:
        self._session = session
        self._email = email
        self._password = password
        self._lock = asyncio.Lock()
        self._token = ""
        self._refresh = ""
        self._expires = 0.0
        self._blocked_until = 0.0

    async def _request(self, method: str, url: str, **kwargs: Any) -> dict:
        from aiohttp import ClientError

        remaining = self._blocked_until - monotonic()
        if remaining > 0:
            raise RateLimited(str(int(remaining) + 1))
        try:
            async with asyncio.timeout(20), self._session.request(
                method, url, allow_redirects=False, **kwargs
            ) as response:
                status = response.status
                retry = response.headers.get("Retry-After")
                throttled = status == 429 or (status == 503 and bool(retry))
                if status >= 500 and not throttled:
                    raise ConnectionFailure("Emporia service unavailable")
                challenge = response.headers.get("WWW-Authenticate", "").lower()
                if status == 401 and "invalid_token" in challenge and "expired" in challenge:
                    raise _ExpiredToken("Session expired")
                if status in (401, 403):
                    raise AuthenticationError("Access denied")
                data = {} if throttled else await response.json(content_type=None)
        except (TimeoutError, ClientError, OSError):
            raise ConnectionFailure("Unable to reach Emporia") from None
        except ValueError:
            raise EmporiaError("Invalid JSON response") from None

        if not isinstance(data, dict):
            raise EmporiaError("Invalid response")
        code = str(data.get("__type", "")).split("#")[-1]
        if throttled or code in ("TooManyRequestsException", "LimitExceededException"):
            error = RateLimited(retry)
            self._blocked_until = monotonic() + error.retry_after
            raise error
        if code == "NotAuthorizedException":
            raise _RejectedCredentials("Sign-in rejected")
        if code == "UserNotFoundException":
            raise AuthenticationError("Sign-in rejected")
        if status != 200 or code:
            raise EmporiaError(f"Unexpected service response (HTTP {status})")
        return data

    async def _authenticate(self, *, recover_refresh: bool = True) -> None:
        if self._token and monotonic() < self._expires:
            return
        params = (
            {"REFRESH_TOKEN": self._refresh}
            if self._refresh
            else {"USERNAME": self._email, "PASSWORD": self._password}
        )
        started = monotonic()
        try:
            data = await self._request(
                "POST", COGNITO,
                headers={
                    "Content-Type": "application/x-amz-json-1.1",
                    "X-Amz-Target": "AWSCognitoIdentityProviderService.InitiateAuth",
                },
                json={
                    "ClientId": CLIENT_ID,
                    "AuthFlow": "REFRESH_TOKEN_AUTH" if self._refresh else "USER_PASSWORD_AUTH",
                    "AuthParameters": params,
                },
            )
        except _RejectedCredentials:
            had_refresh = bool(self._refresh)
            self._refresh = ""
            if had_refresh and recover_refresh:
                # A revoked refresh token does not imply a changed password.
                return await self._authenticate(recover_refresh=False)
            raise
        if "ChallengeName" in data:
            raise AuthenticationError("Additional sign-in steps are unsupported")
        result = data.get("AuthenticationResult")
        if not isinstance(result, dict):
            raise EmporiaError("Missing authentication result")
        token = result.get("IdToken")
        ttl = result.get("ExpiresIn")
        refresh = result.get("RefreshToken", self._refresh)
        if (
            not isinstance(token, str) or not token or not token.isascii()
            or not token.isprintable() or " " in token
            or type(ttl) is not int or not 0 < ttl <= 86400
            or not isinstance(refresh, str)
        ):
            raise EmporiaError("Invalid authentication result")
        self._token = token
        self._refresh = refresh
        self._expires = started + ttl - min(60, ttl / 10)

    async def authenticate(self) -> None:
        """Validate credentials or reuse a current session."""
        async with self._lock:
            await self._authenticate()

    async def _authorized_get(self, url: str, *, recovery: bool = False, **kwargs: Any) -> dict:
        await self._authenticate(recover_refresh=not recovery)
        try:
            return await self._request(
                "GET", url,
                headers={"Authorization": self._token, "Accept": "application/json"},
                **kwargs,
            )
        except AuthenticationError:
            self._token = ""
            raise

    async def _get(self, url: str, **kwargs: Any) -> dict:
        async with self._lock:
            try:
                return await self._authorized_get(url, **kwargs)
            except _ExpiredToken:
                return await self._authorized_get(url, recovery=True, **kwargs)

    async def fetch_sessions(
        self, charger_id: str, start: datetime, end: datetime
    ) -> list[ChargeEvent]:
        """Fetch one window without accepting incomplete history."""
        params = history_params(charger_id, start, end)
        data = await self._get(SESSIONS, params=params)
        try:
            return parse_history(data, charger_id)
        except InvalidHistory:
            raise EmporiaError("Incomplete or invalid charging history") from None

    async def discover_chargers(self) -> list[Charger]:
        """Authenticate as needed and return only EV chargers."""
        data = await self._get(DEVICES)
        devices = data.get("devices")
        if not isinstance(devices, list) or data.get("error"):
            raise EmporiaError("Invalid device list")
        chargers = []
        for device in devices:
            if not isinstance(device, dict) or not isinstance(device.get("device_type"), str):
                raise EmporiaError("Invalid device")
            if device["device_type"] != "EV_CHARGER":
                continue
            identifier = device.get("device_id")
            if not isinstance(identifier, str) or not identifier.strip():
                raise EmporiaError("Missing charger identifier")
            name = device.get("device_name") or device.get("name")
            label = name.strip() if isinstance(name, str) else ""
            chargers.append(Charger(identifier, label or f"EV Charger {len(chargers) + 1}"))
        return chargers
