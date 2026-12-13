"""Offline tests for Emporia authentication and device discovery."""

import asyncio
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from custom_components.chargebuddy_companion import emporia as api

LOGIN = {"AuthenticationResult": {
    "IdToken": "first", "RefreshToken": "refresh", "ExpiresIn": 3600,
}}
EMPTY = {"devices": []}


def response(data=None, status=200, headers=None):
    request = MagicMock()
    request.__aenter__.return_value = SimpleNamespace(
        status=status, headers=headers or {}, json=AsyncMock(return_value=data)
    )
    return request


class ClientTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        # HA provides aiohttp at runtime. No network package is needed here.
        self.transport_error = type("ClientError", (Exception,), {})
        self.enterContext(patch.dict(sys.modules, {
            "aiohttp": SimpleNamespace(ClientError=self.transport_error),
        }))
        self.session = MagicMock()
        self.request = self.session.request
        self.client = api.EmporiaClient(self.session, "user@example.invalid", "dummy")

    async def test_discovery(self):
        self.request.side_effect = [response(LOGIN), response({"devices": [
            {"device_type": "VUE"},
            {"device_type": "EV_CHARGER", "device_id": "a/1=", "device_name": " Garage "},
            {"device_type": "EV_CHARGER", "device_id": "b", "device_name": None},
        ]})]
        await self.client.authenticate()
        self.assertEqual(await self.client.discover_chargers(), [
            api.Charger("a/1=", "Garage"), api.Charger("b", "EV Charger 2"),
        ])
        login, devices = self.request.call_args_list
        self.assertEqual(login.args, ("POST", api.COGNITO))
        self.assertEqual(login.kwargs["json"]["AuthFlow"], "USER_PASSWORD_AUTH")
        self.assertEqual(devices.args, ("GET", api.DEVICES))
        self.assertEqual(devices.kwargs["headers"]["Authorization"], "first")
        self.assertFalse(devices.kwargs["allow_redirects"])

    async def test_rejected_refresh_recovers_once(self):
        rejected = response({"__type": "NotAuthorizedException"}, 400)
        self.request.side_effect = [response(LOGIN), rejected, response(LOGIN), response(EMPTY)]
        with patch.object(api, "monotonic", return_value=100) as clock:
            await self.client.authenticate()
            clock.return_value += 3601
            await self.client.discover_chargers()
        flows = [call.kwargs["json"]["AuthFlow"] for call in self.request.call_args_list
                 if call.args[0] == "POST"]
        self.assertEqual(flows, ["USER_PASSWORD_AUTH", "REFRESH_TOKEN_AUTH", "USER_PASSWORD_AUTH"])

    async def test_expired_response_does_not_chain_recoveries(self):
        expired = {"WWW-Authenticate": 'Bearer error="invalid_token", error_description="expired"'}
        self.request.side_effect = [
            response(LOGIN), response(status=401, headers=expired),
            response({"__type": "NotAuthorizedException"}, 400),
        ]
        with self.assertRaises(api.AuthenticationError):
            await self.client.discover_chargers()
        self.assertEqual(self.request.call_count, 3)

    async def test_invalid_header_never_sent(self):
        data = dict(LOGIN["AuthenticationResult"], IdToken="invalid\r\nprivate")
        self.request.return_value = response({"AuthenticationResult": data})
        with self.assertRaises(api.EmporiaError) as error:
            await self.client.discover_chargers()
        self.assertNotIn("private", str(error.exception))
        self.request.assert_called_once()

    async def test_generic_refresh_denial_never_resends_password(self):
        self.request.side_effect = [response(LOGIN), response(status=403)]
        with patch.object(api, "monotonic", return_value=100) as clock:
            await self.client.authenticate()
            clock.return_value += 3601
            with self.assertRaises(api.AuthenticationError):
                await self.client.discover_chargers()
        self.assertEqual(self.request.call_count, 2)
        self.assertNotIn("PASSWORD", self.request.call_args.kwargs["json"]["AuthParameters"])

    async def test_service_unavailable_with_retry_after(self):
        self.request.return_value = response(status=503, headers={"Retry-After": " 3600 "})
        with self.assertRaises(api.RateLimited) as error:
            await self.client.authenticate()
        self.assertEqual(error.exception.retry_after, 3600)

    async def test_shared_token_for_discovery_and_history(self):
        now = datetime.now(timezone.utc)
        payload = {"success": [{"device_id": "one", "sessions": []}], "error": []}
        self.request.side_effect = [response(LOGIN), response(EMPTY), response(payload)]
        await asyncio.gather(
            self.client.discover_chargers(),
            self.client.fetch_sessions("one", now - timedelta(days=1), now),
        )
        self.assertEqual([c.args[0] for c in self.request.call_args_list], ["POST", "GET", "GET"])

    async def test_history_request(self):
        start = datetime.fromisoformat("2026-12-09T00:00:00-05:00")
        end = start + timedelta(days=3)
        result = {"success": [{"device_id": "a/1=", "sessions": []}], "error": []}
        self.request.side_effect = [response(LOGIN), response(result),
                                    response(dict(result, error=["partial"]))]
        self.assertEqual(await self.client.fetch_sessions("a/1=", start, end), [])
        call = self.request.call_args
        self.assertEqual(call.args, ("GET", "https://c-api.emporiaenergy.com/v1/devices/evses/sessions"))
        self.assertEqual(call.kwargs["headers"]["Authorization"], "first")
        self.assertEqual(call.kwargs["params"], {
            "device_ids": "a/1=", "start": "2026-12-09T05:00:00Z", "end": "2026-12-12T05:00:00Z",
        })
        with self.assertRaises(api.EmporiaError):
            await self.client.fetch_sessions("a/1=", start, end)

    async def test_bad_windows_never_authenticate(self):
        now = datetime.now(timezone.utc)
        for charger, start in [("", now), ("a,b", now - timedelta(days=1)),
                               ("a", now), ("a", now.replace(tzinfo=None)),
                               ("a", now + timedelta(hours=1))]:
            with self.assertRaises(ValueError):
                await self.client.fetch_sessions(charger, start, now)
        self.request.assert_not_called()

    async def test_concurrent_login_reuses_token(self):
        self.request.return_value = response(LOGIN)
        await asyncio.gather(self.client.authenticate(), self.client.authenticate())
        self.request.assert_called_once()

    async def test_refresh_before_expiry(self):
        renewed = {"AuthenticationResult": {"IdToken": "second", "ExpiresIn": 3600}}
        self.request.side_effect = [response(LOGIN), response(renewed), response(EMPTY)]
        with patch.object(api, "monotonic", return_value=100) as clock:
            await self.client.authenticate()
            clock.return_value += 3550
            self.assertEqual(await self.client.discover_chargers(), [])
        _, refresh, devices = self.request.call_args_list
        self.assertEqual(refresh.kwargs["json"]["AuthFlow"], "REFRESH_TOKEN_AUTH")
        self.assertEqual(refresh.kwargs["json"]["AuthParameters"], {"REFRESH_TOKEN": "refresh"})
        self.assertEqual(devices.kwargs["headers"]["Authorization"], "second")

    async def test_expired_token_retries_once(self):
        expired = {"WWW-Authenticate": 'Bearer error="invalid_token", error_description="expired"'}
        self.request.side_effect = [
            response(LOGIN), response(status=401, headers=expired),
            response(LOGIN), response(status=401, headers=expired),
        ]
        with self.assertRaises(api.AuthenticationError):
            await self.client.discover_chargers()
        self.assertEqual(self.request.call_count, 4)

    async def test_generic_denial_does_not_retry(self):
        self.request.side_effect = [response(LOGIN), response(status=401)]
        with self.assertRaises(api.AuthenticationError):
            await self.client.discover_chargers()
        self.assertEqual(self.request.call_count, 2)

    async def test_invalid_credentials(self):
        self.request.return_value = response(
            {"__type": "NotAuthorizedException", "message": "dummy"}, 400
        )
        with self.assertRaises(api.AuthenticationError) as error:
            await self.client.authenticate()
        self.assertNotIn("dummy", str(error.exception))

    async def test_transient_errors(self):
        self.request.side_effect = [TimeoutError(), self.transport_error(), response(status=503)]
        for _ in range(3):
            with self.assertRaises(api.ConnectionFailure):
                await self.client.authenticate()

    async def test_rate_limit_blocks_followup(self):
        self.request.return_value = response(status=429, headers={"Retry-After": "120"})
        with self.assertRaises(api.RateLimited) as error:
            await self.client.discover_chargers()
        self.assertEqual(error.exception.retry_after, 120)
        with self.assertRaises(api.RateLimited):
            await self.client.authenticate()
        self.request.assert_called_once()

    async def test_cognito_throttling(self):
        date = format_datetime(datetime.now(timezone.utc) + timedelta(minutes=2))
        self.request.return_value = response(
            {"__type": "TooManyRequestsException"}, 400, {"Retry-After": date}
        )
        with self.assertRaises(api.RateLimited) as error:
            await self.client.authenticate()
        self.assertTrue(115 < error.exception.retry_after <= 120)

    async def test_malformed_responses(self):
        self.request.side_effect = [
            response({"AuthenticationResult": {}}), response(LOGIN),
            response({}), response({"devices": [{"device_type": "EV_CHARGER"}]}),
        ]
        for _ in range(3):
            with self.assertRaises(api.EmporiaError):
                await self.client.discover_chargers()
