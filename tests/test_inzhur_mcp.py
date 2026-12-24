"""Unit and mock-transport integration tests for inzhur-mcp."""

from __future__ import annotations

import json
import unittest
from typing import Any

import httpx

from inzhur_mcp.client import InzhurAuthError, InzhurClient, InzhurClientError
from inzhur_mcp.config import InzhurSettings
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
                "get_profile_status",
                "get_broker_account",
                "get_user_assets",
                "get_transactions",
                "get_aggregated_incomes",
                "list_assets",
                "get_asset_details",
            },
        )

        profile = (await server.call_tool("get_profile_status")).structured_content
        self.assertEqual(profile["firstName"], "Andrii")

        broker = (await server.call_tool("get_broker_account")).structured_content
        self.assertEqual(broker["totalBalanceUAH"], 156442.11)

        assets = (await server.call_tool("get_user_assets")).structured_content
        self.assertEqual(assets["assets"][0]["title"], "Inzhur REIT")

        txs = (
            await server.call_tool("get_transactions", {"page_size": 5, "page": 2})
        ).structured_content
        self.assertEqual(txs["count"], 2)
        self.assertEqual(txs["pageSize"], 5)
        self.assertEqual(txs["page"], 2)
        self.assertEqual(txs["transactions"][0]["amountUAH"], 69.67)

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


if __name__ == "__main__":
    unittest.main()
