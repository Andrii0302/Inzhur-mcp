"""Unit and mock-transport integration tests for inzhur-mcp."""

from __future__ import annotations

import asyncio
import base64
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

import httpx

from inzhur_mcp.auth import inspect_jwt
from inzhur_mcp.client import InzhurAuthError, InzhurClient, InzhurClientError
from inzhur_mcp.config import InzhurSettings, load_settings
from inzhur_mcp.formatting import (
    minor_to_major,
    normalize_aggregated_incomes,
    normalize_asset_details,
    normalize_asset_summary,
    normalize_broker_account,
    normalize_profile_status,
    normalize_transactions,
    normalize_user_assets,
)
from inzhur_mcp.server import create_server


SAMPLE_ME = {
    "id": 12345,
    "status": "active",
    "isFinmonActivated": True,
    "hasContracts": True,
    "financialLegalCapacity": "full",
    "firstName": "Andrii",
    "createdAt": "2024-01-15T10:00:00.000Z",
    "email": "private@example.com",
    "taxId": "1234567890",
}

SAMPLE_BROKER = {
    "totalBalanceUAH": 15644211,
    "totalBalanceUSD": 347365,
    "availableBalanceUAH": 702,
    "availableBalanceUSD": 16,
    "blockedBalanceUAH": 0,
    "blockedBalanceUSD": 0,
    "bonusBalanceUAH": 0,
    "bonusBalanceUSD": 0,
    "blockedBonusBalanceUAH": 0,
    "blockedBonusBalanceUSD": 0,
    "investedValueUAH": 15297808,
    "investedValueUSD": 340412,
    "breakdown": {
        "assetsValueUAH": 15643509,
        "assetsValueUSD": 347349,
        "cashBalanceUAH": 702,
        "cashBalanceUSD": 16,
    },
}

SAMPLE_USER_ASSETS = {
    "assets": [
        {
            "id": 21,
            "type": "fund",
            "prices": {
                "buy": 11.6792,
                "sell": 11.6501,
                "nav": 11.6501,
                "buyUAH": 11.6792,
                "sellUAH": 11.6501,
                "navUAH": 11.6501,
                "buyUSD": 0.25878,
                "sellUSD": 0.258135,
                "navUSD": 0.258135,
            },
            "userSettings": {
                "distributionPreferenceMode": "REINVEST",
                "dividendAction": "Keep",
            },
            "details": {
                "certificatesOwnedQuantity": 1031,
                "certificatesSaleRestrictedQuantity": 0,
                "investedUAH": 1094695,
                "investedUSD": 25407,
                "totalAmountUAH": 1201125,
                "totalAmountUSD": 26614,
                "distributionsAccruedAmountUAH": 91194,
                "distributionsAccruedAmountUSD": 2053,
                "distributionsExpectedMonthlyAmountUSD": 215,
                "distributionsExpectedMonthlyAmountUAH": 9691,
            },
        },
        {
            "id": 44,
            "type": "bond",
            "prices": {
                "buy": 988.07,
                "sell": 986.51,
                "nav": 0,
                "buyUAH": 988.07,
                "sellUAH": 986.51,
                "navUAH": 0,
                "buyUSD": 21.964384,
                "sellUSD": 21.929706,
                "navUSD": 0,
            },
            "userSettings": {
                "distributionPreferenceMode": "BROKER",
                "dividendAction": "Keep",
            },
            "details": {
                "certificatesOwnedQuantity": 1,
                "certificatesSaleRestrictedQuantity": 0,
                "investedUAH": 98285,
                "investedUSD": 2177,
                "totalAmountUAH": 98651,
                "totalAmountUSD": 2193,
                "distributionsAccruedAmountUAH": 0,
                "distributionsAccruedAmountUSD": 0,
                "distributionsExpectedMonthlyAmountUSD": None,
                "distributionsExpectedMonthlyAmountUAH": None,
            },
        },
    ]
}

SAMPLE_TRANSACTIONS = [
    {
        "id": 9024177,
        "amount": 6967,
        "type": "Purchase",
        "distributionType": None,
        "externalCreatedAt": "2026-12-10T22:00:00.000Z",
        "asset": {"id": 21, "isin": None, "name": "Inzhur REIT", "type": "fund"},
        "contract": {
            "id": 2182289,
            "externalCreatedAt": "2026-12-10T13:21:08.267Z",
            "number": "10/12/26-46593",
            "quantity": 6,
            "amountUAH": 6967,
            "amountUSD": 154,
            "buyerReportId": "3341521",
            "sellerReportId": None,
            "pricePerUnit": 11.6109,
        },
        "bankAccount": None,
    },
    {
        "id": 9023719,
        "amount": 2200000,
        "type": "Deposit",
        "distributionType": None,
        "externalCreatedAt": "2026-12-10T13:07:54.000Z",
        "asset": None,
        "contract": None,
        "bankAccount": None,
    },
]

SAMPLE_INCOMES = {
    "lastYear": {"UAH": 168, "USD": 4},
    "lastQuarter": {"UAH": 27029, "USD": 605},
    "lastMonth": {"UAH": 9554, "USD": 211},
    "allTime": {"UAH": 91194, "USD": 2053},
}

SAMPLE_CATALOG = [
    {
        "id": 21,
        "slug": "inzhur-reit",
        "type": "fund",
        "status": "active",
        "color": "ocean-blue",
        "offerPage": "https://www.inzhur.reit/offer/inzhur-reit",
        "title": "Inzhur REIT",
        "description": "REIT fund",
        "namePrefix": "Фонд",
        "tag": "Нерухомість",
        "image": {"url": "https://example.com/img.png"},
        "gallery": [{"url": "https://example.com/g.png"}],
        "assetDetails": {
            "hasDistributions": True,
            "securityProperties": {"availableQuantity": 9299310, "buyMin": 1, "buyMax": 1000000000},
            "rank": 2,
            "indicators": [
                {"title": "Початкова інвестиція", "value": "11.6792", "hint": "long hint", "dynamicValue": "initialInvestment"},
                {"title": "Кількість співвласників", "value": "155112", "hint": "long hint", "dynamicValue": "coOwners"},
                {"title": "Вартість активів", "value": "769415347030", "hint": "long hint", "dynamicValue": "netAssets"},
            ],
            "forecasts": [{"type": "compound-yield-v1"}],
            "prices": {"buy": 11.6792, "sell": 11.6501, "nav": 11.6501, "buyUAH": 11.6792, "sellUAH": 11.6501, "navUAH": 11.6501, "buyUSD": 0.25878, "sellUSD": 0.258135, "navUSD": 0.258135},
            "sale": {"available": True, "hasLimit": False, "texts": {"id": 36}},
        },
    },
    {
        "id": 44,
        "slug": "ovdp",
        "type": "bond",
        "status": "active",
        "color": "ukraine",
        "offerPage": "https://www.inzhur.reit/offer/ovdp",
        "title": "Державні \nоблігації України",
        "description": "OVDP bond",
        "namePrefix": "Цінні папери",
        "tag": "Державні облігації",
        "image": {"url": "https://example.com/b.png"},
        "gallery": [],
        "assetDetails": {
            "isin": "UA4000207518",
            "maturityDate": "2027-05-26",
            "hasDistributions": True,
            "securityProperties": {"availableQuantity": 500, "buyMin": 1, "buyMax": 1000000000},
            "paymentSchedule": [
                {"id": 156, "date": "2025-11-26T00:00:00.000Z", "amount": "4895"},
                {"id": 157, "date": "2026-05-27T00:00:00.000Z", "amount": "100000"},
            ],
            "indicators": [
                {"title": "Початкова інвестиція", "value": "104117", "hint": "bond hint", "dynamicValue": "bondMinBuyPrice"},
            ],
            "prices": {"buy": 988.07, "sell": 986.51, "nav": 0, "buyUAH": 988.07, "sellUAH": 986.51, "navUAH": 0, "buyUSD": 21.964384, "sellUSD": 21.929706, "navUSD": 0},
            "returnRates": {"buy": 14.7, "sell": 15.1},
            "sale": {"available": True, "hasLimit": False, "texts": {"id": 15}},
        },
    },
    {
        "id": 7,
        "slug": "ovdp",
        "type": "bond",
        "status": "",
        "color": "ukraine",
        "offerPage": "https://www.inzhur.reit/offer/ovdp",
        "title": "Державні \nоблігації України",
        "description": "Inactive OVDP bond",
        "namePrefix": "Цінні папери",
        "tag": "Державні облігації",
        "image": None,
        "gallery": [],
        "assetDetails": {
            "maturityDate": "2026-01-28",
            "hasDistributions": True,
            "securityProperties": {"availableQuantity": 0, "buyMin": 1, "buyMax": 1000000000},
            "paymentSchedule": [],
            "indicators": [],
        },
    },
]


def _build_mock_client(
    *,
    token: str | None = "test-jwt",
    api_status_override: dict[str, int] | None = None,
) -> tuple[InzhurClient, list[httpx.Request]]:
    recorded: list[httpx.Request] = []
    overrides = api_status_override or {}

    def api_handler(request: httpx.Request) -> httpx.Response:
        recorded.append(request)
        path = request.url.path
        if path in overrides:
            return httpx.Response(overrides[path], json={"error": "forced"})
        if path == "/cms/api/users/me":
            return httpx.Response(200, json=SAMPLE_ME)
        if path == "/core/api/v1/users/broker-account":
            return httpx.Response(200, json=SAMPLE_BROKER)
        if path == "/core/api/v1/user-assets":
            return httpx.Response(200, json=SAMPLE_USER_ASSETS)
        if path == "/core/api/v1/users/transactions":
            return httpx.Response(200, json=SAMPLE_TRANSACTIONS)
        if path == "/core/api/v1/users/incomes/aggregated":
            return httpx.Response(200, json=SAMPLE_INCOMES)
        return httpx.Response(404, json={"error": "not found"})

    def web_handler(request: httpx.Request) -> httpx.Response:
        recorded.append(request)
        if request.url.path == "/dashboard/_api/assets":
            return httpx.Response(200, json=SAMPLE_CATALOG)
        return httpx.Response(404, json={"error": "not found"})

    client = InzhurClient(
        settings=InzhurSettings(token=token),
        api_transport=httpx.MockTransport(api_handler),
        web_transport=httpx.MockTransport(web_handler),
    )
    return client, recorded


class FormattingTests(unittest.TestCase):
    def test_minor_to_major(self) -> None:
        self.assertEqual(minor_to_major(15644211), 156442.11)
        self.assertEqual(minor_to_major(702), 7.02)
        self.assertEqual(minor_to_major("8305"), 83.05)
        self.assertEqual(minor_to_major(0), 0.0)
        self.assertIsNone(minor_to_major(None))

    def test_normalize_profile_status_filters_sensitive_fields(self) -> None:
        profile = normalize_profile_status(SAMPLE_ME)
        self.assertEqual(profile["id"], 12345)
        self.assertEqual(profile["firstName"], "Andrii")
        self.assertNotIn("email", profile)
        self.assertNotIn("taxId", profile)

    def test_normalize_broker_account(self) -> None:
        broker = normalize_broker_account(SAMPLE_BROKER)
        self.assertEqual(broker["totalBalanceUAH"], 156442.11)
        self.assertEqual(broker["totalBalanceUSD"], 3473.65)
        self.assertEqual(broker["availableBalanceUAH"], 7.02)
        self.assertEqual(broker["breakdown"]["assetsValueUAH"], 156435.09)
        self.assertEqual(broker["breakdown"]["cashBalanceUSD"], 0.16)

    def test_normalize_user_assets_with_catalog_enrichment(self) -> None:
        catalog_by_id = {item["id"]: item for item in SAMPLE_CATALOG}
        res = normalize_user_assets(SAMPLE_USER_ASSETS, catalog_by_id=catalog_by_id)
        reit, bond = res["assets"]
        self.assertEqual(reit["title"], "Inzhur REIT")
        self.assertEqual(reit["details"]["certificatesOwnedQuantity"], 1031)
        self.assertEqual(reit["details"]["totalAmountUAH"], 12011.25)
        self.assertEqual(reit["details"]["distributionsExpectedMonthlyAmountUAH"], 96.91)
        self.assertEqual(reit["prices"]["buy"], 11.6792)

        self.assertEqual(bond["title"], "Державні облігації України")
        self.assertEqual(bond["isin"], "UA4000207518")
        self.assertEqual(bond["maturityDate"], "2027-05-26")
        self.assertIsNone(bond["details"]["distributionsExpectedMonthlyAmountUAH"])

    def test_normalize_transactions_and_incomes(self) -> None:
        txs = normalize_transactions(SAMPLE_TRANSACTIONS)
        self.assertEqual(txs[0]["amountUAH"], 69.67)
        self.assertEqual(txs[0]["contract"]["amountUAH"], 69.67)
        self.assertEqual(txs[0]["contract"]["amountUSD"], 1.54)
        self.assertEqual(txs[0]["contract"]["quantity"], 6)
        self.assertEqual(txs[0]["contract"]["pricePerUnit"], 11.6109)
        self.assertEqual(txs[1]["amountUAH"], 22000.0)
        self.assertIsNone(txs[1]["contract"])

        incomes = normalize_aggregated_incomes(SAMPLE_INCOMES)
        self.assertEqual(incomes["lastYear"], {"UAH": 1.68, "USD": 0.04})
        self.assertEqual(incomes["allTime"], {"UAH": 911.94, "USD": 20.53})

    def test_normalize_assets_strips_media_and_converts_indicators(self) -> None:
        summary = normalize_asset_summary(SAMPLE_CATALOG[1])
        self.assertEqual(summary["title"], "Державні облігації України")
        self.assertEqual(summary["isin"], "UA4000207518")
        self.assertEqual(summary["paymentSchedule"][0]["amountUAH"], 48.95)
        self.assertEqual(summary["paymentSchedule"][1]["amountUAH"], 1000.0)

        details = normalize_asset_details(SAMPLE_CATALOG[0], include_hints=False)
        self.assertNotIn("image", details)
        self.assertNotIn("gallery", details)
        inds = {i["dynamicValue"]: i for i in details["indicators"]}
        self.assertEqual(inds["initialInvestment"]["value"], 11.6792)
        self.assertEqual(inds["coOwners"]["value"], 155112)
        self.assertEqual(inds["netAssets"]["value"], 7694153470.3)
        self.assertNotIn("hint", inds["netAssets"])


class ServerAndClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_all_mcp_tools_end_to_end(self) -> None:
        client, recorded = _build_mock_client()
        server = create_server(lambda: client)

        tools = await server.list_tools()
        tool_names = {t.name for t in tools}
        self.assertEqual(
            tool_names,
            {
                "get_auth_status",
                "refresh_auth",
                "get_profile_status",
                "get_broker_account",
                "get_user_assets",
                "get_transactions",
                "get_aggregated_incomes",
                "get_portfolio_summary",
                "get_upcoming_payouts",
                "forecast_portfolio",
                "list_assets",
                "simulate_investment",
                "get_asset_details",
            },
        )

        auth_status = (await server.call_tool("get_auth_status")).structured_content
        self.assertTrue(auth_status["hasAccessToken"])
        self.assertFalse(auth_status["hasRefreshToken"])

        profile = (await server.call_tool("get_profile_status")).structured_content
        self.assertEqual(profile["firstName"], "Andrii")
        self.assertIn("expiry is unknown", profile["authMessage"])  # "test-jwt" is not a JWT

        broker = (await server.call_tool("get_broker_account")).structured_content
        self.assertEqual(broker["totalBalanceUAH"], 156442.11)

        assets = (await server.call_tool("get_user_assets")).structured_content
        self.assertEqual(assets["assets"][0]["title"], "Inzhur REIT")

        txs = (
            await server.call_tool("get_transactions", {"page_size": 5})
        ).structured_content
        self.assertEqual(txs["count"], 2)
        self.assertEqual(txs["pageSize"], 5)
        self.assertEqual(txs["page"], 1)
        self.assertEqual(txs["transactions"][0]["amountUAH"], 69.67)
        self.assertEqual(txs["summary"]["totalDepositedUAH"], 22000.0)

        incomes = (await server.call_tool("get_aggregated_incomes")).structured_content
        self.assertEqual(incomes["lastMonth"]["UAH"], 95.54)

        active_bonds = (
            await server.call_tool("list_assets", {"asset_type": "bond", "active_only": True})
        ).structured_content
        self.assertEqual(active_bonds["count"], 1)
        self.assertEqual(active_bonds["assets"][0]["isin"], "UA4000207518")

        all_bonds = (
            await server.call_tool("list_assets", {"asset_type": "bond", "active_only": False})
        ).structured_content
        self.assertEqual(all_bonds["count"], 2)

        detail = (
            await server.call_tool("get_asset_details", {"isin": "ua4000207518"})
        ).structured_content
        self.assertEqual(detail["count"], 1)
        self.assertEqual(detail["assets"][0]["indicators"][0]["value"], 1041.17)

        # Verify auth and public headers
        api_reqs = [r for r in recorded if r.url.host == "api.inzhur.reit"]
        web_reqs = [r for r in recorded if r.url.host == "www.inzhur.reit"]
        self.assertTrue(all(r.headers["authorization"] == "Bearer test-jwt" for r in api_reqs))
        self.assertTrue(all(r.headers["origin"] == "https://www.inzhur.reit" for r in api_reqs))
        self.assertTrue(all("authorization" not in r.headers for r in web_reqs))

    async def test_auth_errors_and_missing_token(self) -> None:
        missing_client, _ = _build_mock_client(token=None)
        with self.assertRaises(InzhurAuthError):
            await missing_client.get_me()

        # Public endpoint still works without a token
        catalog = await missing_client.get_catalog_assets()
        self.assertEqual(len(catalog), 3)

        expired_client, _ = _build_mock_client(
            api_status_override={"/core/api/v1/users/broker-account": 401}
        )
        with self.assertRaises(InzhurAuthError):
            await expired_client.get_broker_account()

        server_err_client, _ = _build_mock_client(
            api_status_override={"/core/api/v1/users/incomes/aggregated": 500}
        )
        with self.assertRaises(InzhurClientError):
            await server_err_client.get_aggregated_incomes()


def _make_jwt(payload: dict[str, Any]) -> str:
    def _b64(data: dict[str, Any]) -> str:
        raw = json.dumps(data, separators=(",", ":")).encode("utf-8")
        return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")

    header = _b64({"alg": "RS256", "typ": "JWT"})
    body = _b64(payload)
    return f"{header}.{body}.sig"


class AuthLifecycleTests(unittest.IsolatedAsyncioTestCase):
    def test_inspect_jwt_variants(self) -> None:
        now = 1_800_000_000.0
        opaque = inspect_jwt("test-jwt", now=now)
        self.assertFalse(opaque.is_jwt)
        self.assertFalse(opaque.needs_refresh)

        missing = inspect_jwt(None, now=now)
        self.assertFalse(missing.is_jwt)
        self.assertTrue(missing.needs_refresh)

        fresh = inspect_jwt(
            _make_jwt({"iat": int(now - 60), "exp": int(now + 600)}),
            now=now,
            leeway_seconds=60,
        )
        self.assertTrue(fresh.is_jwt)
        self.assertFalse(fresh.is_expired)
        self.assertFalse(fresh.needs_refresh)
        self.assertEqual(fresh.expires_in_seconds, 600)

        expiring_soon = inspect_jwt(
            _make_jwt({"iat": int(now - 600), "exp": int(now + 30)}),
            now=now,
            leeway_seconds=60,
        )
        self.assertTrue(expiring_soon.is_jwt)
        self.assertFalse(expiring_soon.is_expired)
        self.assertTrue(expiring_soon.needs_refresh)

        expired = inspect_jwt(
            _make_jwt({"iat": int(now - 600), "exp": int(now - 10)}),
            now=now,
            leeway_seconds=60,
        )
        self.assertTrue(expired.is_jwt)
        self.assertTrue(expired.is_expired)
        self.assertTrue(expired.needs_refresh)

    def test_load_settings_env_precedence_over_dotenv(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            env_path = Path(tmpdir) / ".env"
            env_path.write_text(
                "INZHUR_TOKEN=from-dotenv\nINZHUR_REFRESH_TOKEN=refresh-from-dotenv\n",
                encoding="utf-8",
            )
            with patch.dict(
                os.environ,
                {"INZHUR_TOKEN": "from-harness-env"},
                clear=True,
            ):
                settings = load_settings(env_file=env_path)
                self.assertEqual(settings.token, "from-harness-env")
                self.assertEqual(settings.refresh_token, "refresh-from-dotenv")
                self.assertTrue(settings.persist_tokens)

    async def test_proactive_refresh_and_cookie_rotation(self) -> None:
        now = time.time()
        expired_jwt = _make_jwt({"iat": int(now - 600), "exp": int(now - 10)})
        fresh_jwt = _make_jwt({"iat": int(now), "exp": int(now + 900)})
        recorded: list[httpx.Request] = []

        refresh_attempts = 0

        def api_handler(request: httpx.Request) -> httpx.Response:
            nonlocal refresh_attempts
            recorded.append(request)
            if request.url.path == "/auth/api/v1/auth/refresh":
                refresh_attempts += 1
                self.assertEqual(request.method, "POST")
                self.assertEqual(request.headers["x-client-platform"], "web")
                self.assertEqual(request.headers["x-lang"], "uk")
                expected_cookie = (
                    "refreshToken=old-refresh"
                    if refresh_attempts == 1
                    else "refreshToken=rotated-refresh"
                )
                self.assertIn(expected_cookie, request.headers["cookie"])
                if refresh_attempts == 1:
                    self.assertIn(f"accessToken={expired_jwt}", request.headers["cookie"])
                return httpx.Response(
                    200,
                    json={"mode": "authenticated", "accessToken": fresh_jwt},
                    headers={"Set-Cookie": "refreshToken=rotated-refresh; Path=/; HttpOnly"},
                )
            if request.url.path == "/core/api/v1/users/broker-account":
                self.assertEqual(request.headers["authorization"], f"Bearer {fresh_jwt}")
                return httpx.Response(200, json=SAMPLE_BROKER)
            return httpx.Response(404, json={"error": "not found"})

        client = InzhurClient(
            settings=InzhurSettings(token=expired_jwt, refresh_token="old-refresh"),
            api_transport=httpx.MockTransport(api_handler),
        )
        broker = await client.get_broker_account()
        self.assertEqual(broker["totalBalanceUAH"], 15644211)
        self.assertEqual(
            [r.url.path for r in recorded],
            ["/auth/api/v1/auth/refresh", "/core/api/v1/users/broker-account"],
        )

        status = client.get_auth_status()
        self.assertTrue(status["hasAccessToken"])
        self.assertTrue(status["hasRefreshToken"])
        self.assertFalse(status["isTokenExpired"])
        self.assertEqual(status["refreshCount"], 1)
        self.assertIsNotNone(status["lastRefreshedAt"])

        # Subsequent call reuses fresh_jwt and rotated refresh token without refreshing again
        await client.get_broker_account()
        self.assertEqual(len(recorded), 3)

        # Force refresh uses rotated refresh token
        server = create_server(lambda: client)
        refreshed = (await server.call_tool("refresh_auth")).structured_content
        self.assertEqual(refreshed["refreshCount"], 2)
        self.assertIn("refreshToken=rotated-refresh", recorded[-1].headers["cookie"])
        self.assertNotIn(fresh_jwt, json.dumps(refreshed))

    async def test_refresh_only_startup_without_access_token(self) -> None:
        now = time.time()
        fresh_jwt = _make_jwt({"iat": int(now), "exp": int(now + 900)})
        recorded: list[httpx.Request] = []

        def api_handler(request: httpx.Request) -> httpx.Response:
            recorded.append(request)
            if request.url.path == "/auth/api/v1/auth/refresh":
                self.assertNotIn("authorization", request.headers)
                self.assertEqual(request.headers["cookie"], "refreshToken=only-refresh")
                return httpx.Response(
                    200,
                    json={"mode": "authenticated", "accessToken": fresh_jwt},
                )
            if request.url.path == "/cms/api/users/me":
                self.assertEqual(request.headers["authorization"], f"Bearer {fresh_jwt}")
                return httpx.Response(200, json=SAMPLE_ME)
            return httpx.Response(404)

        client = InzhurClient(
            settings=InzhurSettings(token=None, refresh_token="only-refresh"),
            api_transport=httpx.MockTransport(api_handler),
        )
        me = await client.get_me()
        self.assertEqual(me["firstName"], "Andrii")
        self.assertEqual(
            [r.url.path for r in recorded],
            ["/auth/api/v1/auth/refresh", "/cms/api/users/me"],
        )

    async def test_reactive_refresh_on_401_and_concurrent_dedup(self) -> None:
        now = time.time()
        initial_jwt = _make_jwt({"iat": int(now), "exp": int(now + 900)})
        fresh_jwt = _make_jwt({"iat": int(now), "exp": int(now + 1800)})
        refresh_calls = 0

        def api_handler(request: httpx.Request) -> httpx.Response:
            nonlocal refresh_calls
            if request.url.path == "/auth/api/v1/auth/refresh":
                refresh_calls += 1
                return httpx.Response(
                    200,
                    json={"mode": "authenticated", "accessToken": fresh_jwt},
                )
            if request.headers.get("authorization") != f"Bearer {fresh_jwt}":
                return httpx.Response(401, json={"error": "revoked"})
            if request.url.path == "/core/api/v1/users/broker-account":
                return httpx.Response(200, json=SAMPLE_BROKER)
            if request.url.path == "/core/api/v1/users/incomes/aggregated":
                return httpx.Response(200, json=SAMPLE_INCOMES)
            return httpx.Response(404)

        client = InzhurClient(
            settings=InzhurSettings(token=initial_jwt, refresh_token="ref-1"),
            api_transport=httpx.MockTransport(api_handler),
        )
        broker, incomes = await asyncio.gather(
            client.get_broker_account(),
            client.get_aggregated_incomes(),
        )
        self.assertEqual(broker["totalBalanceUAH"], 15644211)
        self.assertEqual(incomes["lastMonth"]["UAH"], 9554)
        self.assertEqual(refresh_calls, 1)

    async def test_refresh_failure_raises_auth_error(self) -> None:
        now = time.time()
        expired_jwt = _make_jwt({"iat": int(now - 600), "exp": int(now - 10)})

        def api_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"mode": "unauthenticated", "accessToken": None})

        client = InzhurClient(
            settings=InzhurSettings(token=expired_jwt, refresh_token="bad-refresh"),
            api_transport=httpx.MockTransport(api_handler),
        )
        with self.assertRaises(InzhurAuthError):
            await client.get_me()

    async def test_persists_refreshed_tokens_and_reloads_manual_env_edits(self) -> None:
        now = time.time()
        expired_jwt = _make_jwt({"iat": int(now - 600), "exp": int(now - 10)})
        fresh_jwt = _make_jwt({"iat": int(now), "exp": int(now + 900)})
        manual_jwt = _make_jwt({"iat": int(now), "exp": int(now + 3600)})

        with tempfile.TemporaryDirectory() as tmpdir:
            env_path = Path(tmpdir) / ".env"
            env_path.write_text(
                f"INZHUR_TOKEN={expired_jwt}\nINZHUR_REFRESH_TOKEN=ref-1\n",
                encoding="utf-8",
            )

            def api_handler(request: httpx.Request) -> httpx.Response:
                if request.url.path == "/auth/api/v1/auth/refresh":
                    return httpx.Response(
                        200,
                        json={"mode": "authenticated", "accessToken": fresh_jwt},
                        headers={"Set-Cookie": "refreshToken=ref-2; Path=/"},
                    )
                if request.url.path == "/cms/api/users/me":
                    return httpx.Response(200, json=SAMPLE_ME)
                return httpx.Response(404)

            client = InzhurClient(
                settings=InzhurSettings(
                    token=expired_jwt,
                    refresh_token="ref-1",
                    env_file=env_path,
                    persist_tokens=True,
                ),
                api_transport=httpx.MockTransport(api_handler),
            )
            await client.get_me()
            saved = env_path.read_text(encoding="utf-8")
            self.assertIn(f"INZHUR_TOKEN={fresh_jwt}", saved)
            self.assertIn("INZHUR_REFRESH_TOKEN=ref-2", saved)

            # Simulate user manually updating .env on disk with a brand-new token
            time.sleep(0.02)
            env_path.write_text(
                f"INZHUR_TOKEN={manual_jwt}\nINZHUR_REFRESH_TOKEN=ref-manual\n",
                encoding="utf-8",
            )
            status = client.get_auth_status()
            self.assertEqual(status["tokenExpiresInSeconds"] > 2000, True)


class ClientPoolingAndCacheTests(unittest.IsolatedAsyncioTestCase):
    async def test_catalog_ttl_cache_dedup_and_force_refresh(self) -> None:
        web_calls = 0

        def web_handler(request: httpx.Request) -> httpx.Response:
            nonlocal web_calls
            web_calls += 1
            return httpx.Response(200, json=SAMPLE_CATALOG)

        client = InzhurClient(
            settings=InzhurSettings(token="test-jwt", catalog_cache_ttl_seconds=60.0),
            web_transport=httpx.MockTransport(web_handler),
        )
        try:
            first, second = await asyncio.gather(
                client.get_catalog_assets(),
                client.get_catalog_assets(),
            )
            self.assertEqual(len(first), 3)
            self.assertEqual(len(second), 3)
            self.assertEqual(web_calls, 1)

            await client.get_catalog_assets()
            self.assertEqual(web_calls, 1)

            await client.get_catalog_assets(force_refresh=True)
            self.assertEqual(web_calls, 2)

            client.invalidate_catalog_cache()
            await client.get_catalog_assets()
            self.assertEqual(web_calls, 3)
        finally:
            await client.aclose()

    async def test_catalog_cache_disabled_and_http_client_reuse(self) -> None:
        client, recorded = _build_mock_client()
        client.settings = InzhurSettings(token="test-jwt", catalog_cache_ttl_seconds=0.0)
        try:
            await client.get_catalog_assets()
            first_web = client._web_http_client
            await client.get_catalog_assets()
            self.assertIs(client._web_http_client, first_web)
            self.assertEqual(len(recorded), 2)

            await client.get_broker_account()
            first_api = client._api_http_client
            await client.get_me()
            self.assertIs(client._api_http_client, first_api)
        finally:
            await client.aclose()

        self.assertIsNone(client._api_http_client)
        self.assertIsNone(client._web_http_client)


class PortfolioAnalyticsTests(unittest.IsolatedAsyncioTestCase):
    async def test_summary_payouts_and_forecast_tools(self) -> None:
        from datetime import date
        from inzhur_mcp.analytics import parse_kyiv_date

        # Verify Kyiv DST date mapping for OVDP UTC timestamps
        self.assertEqual(parse_kyiv_date("2027-06-08T21:00:00.000Z"), date(2027, 6, 9))
        self.assertEqual(parse_kyiv_date("2026-12-09T22:00:00.000Z"), date(2026, 12, 10))

        # Enrich catalog and transactions with REIT yield indicator & dividend history
        catalog = [dict(c) for c in SAMPLE_CATALOG]
        reit_cat = dict(catalog[0])
        reit_details = dict(reit_cat["assetDetails"])
        reit_details["indicators"] = [
            *reit_details["indicators"],
            {"title": "Прогнозована дохідність", "value": "від 9,5%, річних у USD"},
        ]
        reit_cat["assetDetails"] = reit_details
        catalog[0] = reit_cat

        # Add a second bond with future schedule and MilTech-style capitalization fund
        miltech_cat = {
            "id": 48,
            "slug": "inzhur-miltech",
            "type": "fund",
            "status": "active",
            "title": "Inzhur MilTech",
            "assetDetails": {
                "hasDistributions": False,
                "indicators": [
                    {
                        "title": "Прогнозована середньорічна проста дохідність фонду за три роки",
                        "value": "25-29% річних в UAH (капіталізація)",
                    }
                ],
                "forecasts": [{"type": "fixed-unit-price-v1"}],
            },
        }
        bond44 = dict(catalog[1])
        bond44_details = dict(bond44["assetDetails"])
        bond44_details["paymentSchedule"] = [
            {"id": 159, "date": "2027-05-26T00:00:00.000Z", "amount": "4895"},
            {"id": 160, "date": "2027-05-26T00:00:00.000Z", "amount": "100000"},
        ]
        bond44["assetDetails"] = bond44_details
        catalog[1] = bond44
        catalog.append(miltech_cat)

        user_assets = {
            "assets": [
                *SAMPLE_USER_ASSETS["assets"],
                {
                    "id": 48,
                    "type": "fund",
                    "prices": {"buy": 1087.7113, "sell": 1082.2727, "nav": 1087.7113},
                    "userSettings": {"distributionPreferenceMode": "BANK"},
                    "details": {
                        "certificatesOwnedQuantity": 40,
                        "investedUAH": 4155328,
                        "investedUSD": 92478,
                        "totalAmountUAH": 4329091,
                        "totalAmountUSD": 95921,
                    },
                },
            ]
        }
        txs = [
            *SAMPLE_TRANSACTIONS,
            {
                "id": 8661790,
                "amount": 9569,
                "type": "Dividend crediting",
                "distributionType": "DIVIDEND",
                "externalCreatedAt": "2026-12-09T22:27:00.000Z",
                "asset": {"id": 21, "type": "fund", "name": "Inzhur REIT"},
            },
            {
                "id": 8661791,
                "amount": 1339,
                "type": "Dividend tax",
                "distributionType": "DIVIDEND",
                "externalCreatedAt": "2026-12-09T22:27:01.000Z",
                "asset": {"id": 21, "type": "fund", "name": "Inzhur REIT"},
            },
        ]

        def api_handler(request: httpx.Request) -> httpx.Response:
            path = request.url.path
            if path == "/core/api/v1/users/broker-account":
                return httpx.Response(200, json=SAMPLE_BROKER)
            if path == "/core/api/v1/user-assets":
                return httpx.Response(200, json=user_assets)
            if path == "/core/api/v1/users/transactions":
                return httpx.Response(200, json=txs)
            if path == "/core/api/v1/users/incomes/aggregated":
                return httpx.Response(200, json=SAMPLE_INCOMES)
            return httpx.Response(404)

        def web_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json=catalog)

        client = InzhurClient(
            settings=InzhurSettings(token="test-jwt"),
            api_transport=httpx.MockTransport(api_handler),
            web_transport=httpx.MockTransport(web_handler),
        )
        server = create_server(lambda: client)

        summary = (await server.call_tool("get_portfolio_summary")).structured_content
        self.assertEqual(summary["positionCount"], 3)
        self.assertEqual(summary["totals"]["unrealizedPnlUAH"], 3457.01)
        self.assertEqual(summary["expectedMonthlyDividends"]["UAH"], 96.91)
        self.assertEqual(summary["weightedBondSellYieldPct"], 15.1)
        self.assertIn("fund", summary["allocationByType"])
        self.assertIn("bond", summary["allocationByType"])

        payouts = (
            await server.call_tool(
                "get_upcoming_payouts",
                {"from_date": "2026-12-25", "to_date": "2027-06-01"},
            )
        ).structured_content
        # 5 REIT monthly dividends (Jan-May 10th) + 1 bond coupon + 1 bond principal (May 26)
        self.assertEqual(payouts["payoutCount"], 7)
        bond_payouts = [p for p in payouts["payouts"] if p["assetType"] == "bond"]
        self.assertEqual({p["payoutType"] for p in bond_payouts}, {"coupon", "principal"})
        self.assertEqual(payouts["totals"]["principalUAH"], 1000.0)

        forecast_mar = (
            await server.call_tool(
                "forecast_portfolio",
                {"as_of": "2026-12-24", "target_date": "2027-03-01"},
            )
        ).structured_content
        self.assertEqual(forecast_mar["daysHorizon"], 67)
        self.assertGreater(
            forecast_mar["projectedTotalPortfolioUAH"]["low"],
            forecast_mar["currentTotalUAH"],
        )
        self.assertGreater(
            forecast_mar["projectedTotalPortfolioUAH"]["high"],
            forecast_mar["projectedTotalPortfolioUAH"]["low"],
        )
        # Reinvested REIT dividends stay inside asset value, not cash payouts
        self.assertEqual(forecast_mar["projectedPayoutsReceivedUAH"]["netUAH"], 0.0)

        # Past maturity date: bond converts into cash payouts
        forecast_post_mat = (
            await server.call_tool(
                "forecast_portfolio",
                {"as_of": "2026-12-24", "target_date": "2027-06-01"},
            )
        ).structured_content
        self.assertGreaterEqual(
            forecast_post_mat["projectedPayoutsReceivedUAH"]["netUAH"], 1048.95
        )


class DiscoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_list_assets_filters_sort_and_compact(self) -> None:
        client, _ = _build_mock_client()
        server = create_server(lambda: client)

        res = (
            await server.call_tool(
                "list_assets",
                {"active_only": False, "sort_by": "maturity", "compact": True},
            )
        ).structured_content
        self.assertEqual(res["count"], 3)
        # Soonest maturity first; asset without maturity last
        self.assertEqual([a["id"] for a in res["assets"]], [7, 44, 21])
        self.assertNotIn("slug", res["assets"][0])
        self.assertEqual(res["assets"][1]["buyUAH"], 988.07)

        avail = (
            await server.call_tool(
                "list_assets", {"active_only": False, "only_available": True, "asset_type": "bond"}
            )
        ).structured_content
        self.assertEqual([a["id"] for a in avail["assets"]], [44])

        high_yield = (
            await server.call_tool("list_assets", {"min_yield": 15.0, "asset_type": "bond"})
        ).structured_content
        self.assertEqual(high_yield["count"], 0)

        by_maturity = (
            await server.call_tool(
                "list_assets", {"asset_type": "bond", "max_maturity_date": "2027-12-31"}
            )
        ).structured_content
        self.assertEqual(by_maturity["count"], 1)

        limited = (
            await server.call_tool("list_assets", {"sort_by": "price", "limit": 1})
        ).structured_content
        self.assertEqual((limited["count"], limited["returned"]), (2, 1))

        with self.assertRaises(Exception):
            await server.call_tool("list_assets", {"max_maturity_date": "bad"})

    async def test_simulate_investment(self) -> None:
        from datetime import date
        from inzhur_mcp.discovery import simulate_investment

        sim = simulate_investment(
            SAMPLE_CATALOG, amount_uah=5000, isin="UA4000207518", as_of=date(2026, 1, 1)
        )
        self.assertEqual(sim["units"], 5)
        self.assertEqual(sim["spentUAH"], 4940.35)
        self.assertEqual(sim["leftoverUAH"], 59.65)
        self.assertEqual(sim["totalPayoutsUAH"], 5000.0)
        self.assertEqual(len(sim["payouts"]), 1)
        self.assertEqual(sim["expectedGainUAH"], 59.65)

        capped = simulate_investment(SAMPLE_CATALOG, amount_uah=10_000_000, asset_id=44)
        self.assertEqual(capped["units"], 500)
        self.assertTrue(capped["cappedByAvailableQuantity"])

        with self.assertRaises(ValueError):  # no buy price published
            simulate_investment(SAMPLE_CATALOG, amount_uah=100, asset_id=7)

        tiny = simulate_investment(SAMPLE_CATALOG, amount_uah=100, asset_id=44)
        self.assertEqual(tiny["units"], 0)

        with self.assertRaises(ValueError):
            simulate_investment(SAMPLE_CATALOG, amount_uah=100)

        client, _ = _build_mock_client()
        server = create_server(lambda: client)
        out = (
            await server.call_tool("simulate_investment", {"amount_uah": 2000, "asset_id": 44})
        ).structured_content
        self.assertEqual(out["units"], 2)


class TransactionTests(unittest.IsolatedAsyncioTestCase):
    def _server(self) -> tuple[Any, list[httpx.Request]]:
        history = []
        for i in range(30):
            history.append(
                {
                    "id": 1000 - i,
                    "amount": 100000,
                    "type": "Deposit" if i % 3 else "Purchase",
                    "distributionType": None,
                    "externalCreatedAt": f"2026-12-{30 - i:02d}T12:00:00.000Z",
                    "asset": {"id": 21 if i % 2 else 44, "type": "fund"},
                    "contract": None,
                    "bankAccount": None,
                }
            )
        history.append(
            {
                "id": 1,
                "amount": 9569,
                "type": "Dividend crediting",
                "externalCreatedAt": "2026-11-09T22:27:00.000Z",
                "asset": {"id": 21, "type": "fund"},
            }
        )
        history.append(
            {
                "id": 2,
                "amount": 1339,
                "type": "Dividend tax",
                "externalCreatedAt": "2026-11-09T22:27:01.000Z",
                "asset": {"id": 21, "type": "fund"},
            }
        )
        recorded: list[httpx.Request] = []

        def api_handler(request: httpx.Request) -> httpx.Response:
            recorded.append(request)
            size = int(request.url.params["pageSize"])
            return httpx.Response(200, json=history[:size])

        client = InzhurClient(
            settings=InzhurSettings(token="t"),
            api_transport=httpx.MockTransport(api_handler),
        )
        return create_server(lambda: client), recorded

    async def test_client_side_pagination_never_sends_page(self) -> None:
        server, recorded = self._server()
        p1 = (await server.call_tool("get_transactions", {"page_size": 10})).structured_content
        p2 = (
            await server.call_tool("get_transactions", {"page_size": 10, "page": 2})
        ).structured_content
        ids1 = {t["id"] for t in p1["transactions"]}
        ids2 = {t["id"] for t in p2["transactions"]}
        self.assertEqual(len(ids2), 10)
        self.assertFalse(ids1 & ids2)
        self.assertTrue(all("page" not in r.url.params for r in recorded))
        self.assertEqual(recorded[1].url.params["pageSize"], "20")

    async def test_filters_and_summary(self) -> None:
        server, _ = self._server()
        res = (
            await server.call_tool(
                "get_transactions",
                {"tx_type": "deposit", "asset_id": 21, "date_from": "2026-12-20", "page_size": 100},
            )
        ).structured_content
        self.assertTrue(res["totalMatches"] > 0)
        for t in res["transactions"]:
            self.assertEqual(t["type"], "Deposit")
            self.assertEqual(t["asset"]["id"], 21)
            self.assertGreaterEqual(t["externalCreatedAt"][:10], "2026-12-19")
        self.assertEqual(res["summary"]["totalDepositedUAH"], res["totalMatches"] * 1000.0)

        divs = (
            await server.call_tool(
                "get_transactions", {"date_to": "2026-11-30", "page_size": 100}
            )
        ).structured_content
        self.assertEqual(divs["summary"]["grossDividendsUAH"], 95.69)
        self.assertEqual(divs["summary"]["dividendTaxUAH"], 13.39)
        self.assertEqual(divs["summary"]["netDividendsUAH"], 82.3)
        self.assertFalse(divs["scan"]["mayHaveOlder"])

        with self.assertRaises(Exception):
            await server.call_tool("get_transactions", {"date_from": "nope"})


class AuthMessageTests(unittest.TestCase):
    def test_expiry_messages(self) -> None:
        now = int(time.time())
        soon = _make_jwt({"exp": now + 3 * 3600 + 600})
        client = InzhurClient(InzhurSettings(token=soon))
        msg = client.get_auth_status()["message"]
        self.assertIn("expires in 3h", msg)
        self.assertIn("cannot be renewed", msg)

        client = InzhurClient(InzhurSettings(token=soon, refresh_token="r"))
        self.assertIn("auto-refresh is enabled", client.get_auth_status()["message"])

        expired = _make_jwt({"exp": now - 100})
        client = InzhurClient(InzhurSettings(token=expired))
        self.assertIn("EXPIRED", client.get_auth_status()["message"])


class PromptsAndResourcesTests(unittest.IsolatedAsyncioTestCase):
    async def test_prompts_and_snapshot_resource(self) -> None:
        client, _ = _build_mock_client()
        server = create_server(lambda: client)

        prompts = {p.name for p in await server.list_prompts()}
        self.assertEqual(
            prompts, {"portfolio_checkup", "bond_ladder_review", "reinvestment_plan"}
        )
        rendered = await server.render_prompt("bond_ladder_review", {"horizon_months": "12"})
        text = rendered.messages[0].content.text
        self.assertIn("12 months", text)
        self.assertIn("simulate_investment", text)

        resources = await server.list_resources()
        self.assertIn("inzhur://portfolio/snapshot", {str(r.uri) for r in resources})
        result = await server.read_resource("inzhur://portfolio/snapshot")
        snapshot = json.loads(result.contents[0].content)
        self.assertEqual(snapshot["positionCount"], 2)
        self.assertIn("totals", snapshot)


class RobustnessTests(unittest.IsolatedAsyncioTestCase):
    async def test_payout_range_cap_and_bad_dates(self) -> None:
        from inzhur_mcp.analytics import build_upcoming_payouts, parse_kyiv_date

        self.assertIsNone(parse_kyiv_date("not-a-date"))
        with self.assertRaises(ValueError):
            build_upcoming_payouts({"assets": []}, [], from_date="2026-01-01", to_date="9999-01-01")

    async def test_unexpected_response_shapes_raise(self) -> None:
        def web(_: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"error": "boom"})

        client = InzhurClient(
            InzhurSettings(token="t"), web_transport=httpx.MockTransport(web)
        )
        with self.assertRaises(InzhurClientError):
            await client.get_catalog_assets()

    async def test_has_next_page_when_window_exhausted(self) -> None:
        client, _ = _build_mock_client()
        server = create_server(lambda: client)
        # Mock returns 2 rows regardless of pageSize=2 -> window exhausted, older may exist
        res = (await server.call_tool("get_transactions", {"page_size": 2})).structured_content
        self.assertTrue(res["hasNextPage"])
        res = (await server.call_tool("get_transactions", {"page_size": 50})).structured_content
        self.assertFalse(res["hasNextPage"])

    def test_adopts_newer_tokens_from_env_file(self) -> None:
        now = int(time.time())
        old = _make_jwt({"exp": now + 100})
        new = _make_jwt({"exp": now + 3600})
        with tempfile.TemporaryDirectory() as tmp:
            env = Path(tmp) / ".env"
            env.write_text(f"INZHUR_TOKEN={new}\nINZHUR_REFRESH_TOKEN=rotated\n", encoding="utf-8")
            client = InzhurClient(
                InzhurSettings(token=old, refresh_token="stale", env_file=env)
            )
            self.assertEqual(client._access_token, new)
            self.assertEqual(client._refresh_token, "rotated")

            # An older .env token must not override a fresher configured one
            env.write_text(f"INZHUR_TOKEN={old}\nINZHUR_REFRESH_TOKEN=x\n", encoding="utf-8")
            client = InzhurClient(
                InzhurSettings(token=new, refresh_token="mine", env_file=env)
            )
            self.assertEqual(client._access_token, new)
            self.assertEqual(client._refresh_token, "mine")


if __name__ == "__main__":
    unittest.main()
