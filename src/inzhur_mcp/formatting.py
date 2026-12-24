"""Data normalization helpers for Inzhur API payloads.

Many Inzhur monetary fields (balances, invested/total amounts, transaction amounts,
aggregated incomes, bond coupon amounts, and net asset indicators) are returned as
minor currency units (kopiykas / cents) without a decimal point. Helpers in this
module convert those minor units into major currency floats (UAH / USD) while leaving
already-decimal prices and integer certificate counts untouched.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any


def minor_to_major(value: int | float | str | None) -> float | None:
    """Convert minor currency units (kopiykas/cents) to major units (UAH/USD)."""
    if value is None:
        return None
    try:
        dec = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return None
    major = (dec / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return float(major)


def to_number(value: int | float | str | None) -> int | float | str | None:
    """Parse a numeric string into int or float when possible."""
    if value is None or isinstance(value, (int, float)):
        return value
    text = str(value).strip()
    try:
        if "." in text:
            return float(text)
        return int(text)
    except ValueError:
        return value


def clean_text(value: str | None) -> str | None:
    """Collapse internal newlines/extra whitespace in display strings."""
    if value is None:
        return None
    return " ".join(value.split())


def normalize_profile_status(data: dict[str, Any]) -> dict[str, Any]:
    """Extract non-sensitive account status and onboarding flags."""
    return {
        "id": data.get("id"),
        "status": data.get("status"),
        "isFinmonActivated": data.get("isFinmonActivated"),
        "hasContracts": data.get("hasContracts"),
        "financialLegalCapacity": data.get("financialLegalCapacity"),
        "firstName": data.get("firstName"),
        "createdAt": data.get("createdAt"),
    }


def normalize_broker_account(data: dict[str, Any]) -> dict[str, Any]:
    """Normalize broker-account balances from minor units to major UAH/USD."""
    balance_keys = (
        "totalBalanceUAH",
        "totalBalanceUSD",
        "availableBalanceUAH",
        "availableBalanceUSD",
        "blockedBalanceUAH",
        "blockedBalanceUSD",
        "bonusBalanceUAH",
        "bonusBalanceUSD",
        "blockedBonusBalanceUAH",
        "blockedBonusBalanceUSD",
        "investedValueUAH",
        "investedValueUSD",
    )
    result: dict[str, Any] = {
        key: minor_to_major(data.get(key)) for key in balance_keys if key in data
    }

    breakdown = data.get("breakdown")
    if isinstance(breakdown, dict):
        result["breakdown"] = {
            key: minor_to_major(val) for key, val in breakdown.items()
        }
    return result


def normalize_user_assets(
    data: dict[str, Any],
    catalog_by_id: dict[int, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Normalize user portfolio holdings and optionally enrich from asset catalog."""
    raw_assets = data.get("assets") or []
    normalized: list[dict[str, Any]] = []
    minor_detail_keys = {
        "investedUAH",
        "investedUSD",
        "totalAmountUAH",
        "totalAmountUSD",
        "distributionsAccruedAmountUAH",
        "distributionsAccruedAmountUSD",
        "distributionsExpectedMonthlyAmountUAH",
        "distributionsExpectedMonthlyAmountUSD",
    }

    for item in raw_assets:
        asset_id = item.get("id")
        entry: dict[str, Any] = {
            "id": asset_id,
            "type": item.get("type"),
        }

        if catalog_by_id and isinstance(asset_id, int) and asset_id in catalog_by_id:
            cat = catalog_by_id[asset_id]
            cat_details = cat.get("assetDetails") or {}
            entry["title"] = clean_text(cat.get("title"))
            entry["slug"] = cat.get("slug")
            if cat_details.get("isin"):
                entry["isin"] = cat_details.get("isin")
            if cat_details.get("maturityDate"):
                entry["maturityDate"] = cat_details.get("maturityDate")

        entry["prices"] = item.get("prices")
        entry["userSettings"] = item.get("userSettings")

        raw_details = item.get("details")
        if isinstance(raw_details, dict):
            details: dict[str, Any] = {}
            for key, val in raw_details.items():
                details[key] = minor_to_major(val) if key in minor_detail_keys else val
            entry["details"] = details

        normalized.append(entry)

    return {"assets": normalized}


def normalize_transactions(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Normalize user transaction records from minor units to major UAH/USD."""
    normalized: list[dict[str, Any]] = []
    for item in items:
        entry: dict[str, Any] = {
            "id": item.get("id"),
            "amountUAH": minor_to_major(item.get("amount")),
            "type": item.get("type"),
            "distributionType": item.get("distributionType"),
            "externalCreatedAt": item.get("externalCreatedAt"),
            "asset": item.get("asset"),
            "bankAccount": item.get("bankAccount"),
        }

        raw_contract = item.get("contract")
        if isinstance(raw_contract, dict):
            contract = dict(raw_contract)
            if "amountUAH" in contract:
                contract["amountUAH"] = minor_to_major(contract.get("amountUAH"))
            if "amountUSD" in contract:
                contract["amountUSD"] = minor_to_major(contract.get("amountUSD"))
            entry["contract"] = contract
        else:
            entry["contract"] = None

        normalized.append(entry)
    return normalized


def normalize_aggregated_incomes(data: dict[str, Any]) -> dict[str, Any]:
    """Normalize aggregated income totals across periods to major UAH/USD."""
    normalized: dict[str, Any] = {}
    for period, amounts in data.items():
        if isinstance(amounts, dict):
            normalized[period] = {
                currency: minor_to_major(val) for currency, val in amounts.items()
            }
        else:
            normalized[period] = amounts
    return normalized


def _normalize_payment_schedule(
    schedule: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    if not schedule:
        return []
    return [
        {
            "id": row.get("id"),
            "date": row.get("date"),
            "amountUAH": minor_to_major(row.get("amount")),
        }
        for row in schedule
    ]


def _normalize_indicators(
    indicators: list[dict[str, Any]] | None,
    *,
    include_hints: bool = False,
) -> list[dict[str, Any]]:
    if not indicators:
        return []
    normalized: list[dict[str, Any]] = []
    minor_dynamic_values = {"netAssets", "bondMinBuyPrice"}
    for ind in indicators:
        dyn = ind.get("dynamicValue")
        raw_val = ind.get("value")
        if dyn in minor_dynamic_values:
            val: Any = minor_to_major(raw_val)
        elif dyn in {"initialInvestment", "coOwners"}:
            val = to_number(raw_val)
        else:
            val = raw_val

        row: dict[str, Any] = {
            "title": clean_text(ind.get("title")),
            "value": val,
            "dynamicValue": dyn,
        }
        if include_hints:
            row["hint"] = ind.get("hint")
        normalized.append(row)
    return normalized


def normalize_asset_summary(item: dict[str, Any]) -> dict[str, Any]:
    """Return a concise, context-efficient summary of a catalog asset."""
    details = item.get("assetDetails") or {}
    sale = details.get("sale") or {}
    sec_props = details.get("securityProperties") or {}

    summary: dict[str, Any] = {
        "id": item.get("id"),
        "slug": item.get("slug"),
        "type": item.get("type"),
        "status": item.get("status") or "inactive",
        "title": clean_text(item.get("title")),
        "namePrefix": item.get("namePrefix"),
        "tag": item.get("tag"),
        "offerPage": item.get("offerPage"),
        "isin": details.get("isin"),
        "maturityDate": details.get("maturityDate"),
        "hasDistributions": details.get("hasDistributions"),
        "prices": details.get("prices"),
        "returnRates": details.get("returnRates"),
        "availableQuantity": sec_props.get("availableQuantity"),
        "saleAvailable": sale.get("available") if sale else None,
        "paymentSchedule": _normalize_payment_schedule(details.get("paymentSchedule")),
    }
    return {k: v for k, v in summary.items() if v is not None}


def normalize_asset_details(
    item: dict[str, Any],
    *,
    include_hints: bool = False,
) -> dict[str, Any]:
    """Return full normalized details for a single catalog asset (without media blobs)."""
    details = item.get("assetDetails") or {}
    sale = details.get("sale")

    normalized_sale: dict[str, Any] | None = None
    if isinstance(sale, dict):
        normalized_sale = {
            "available": sale.get("available"),
            "hasLimit": sale.get("hasLimit"),
        }

    return {
        "id": item.get("id"),
        "slug": item.get("slug"),
        "type": item.get("type"),
        "status": item.get("status") or "inactive",
        "color": item.get("color"),
        "offerPage": item.get("offerPage"),
        "title": clean_text(item.get("title")),
        "namePrefix": item.get("namePrefix"),
        "tag": item.get("tag"),
        "description": item.get("description"),
        "isin": details.get("isin"),
        "maturityDate": details.get("maturityDate"),
        "hasDistributions": details.get("hasDistributions"),
        "rank": details.get("rank"),
        "securityProperties": details.get("securityProperties"),
        "prices": details.get("prices"),
        "returnRates": details.get("returnRates"),
        "paymentSchedule": _normalize_payment_schedule(details.get("paymentSchedule")),
        "indicators": _normalize_indicators(
            details.get("indicators"),
            include_hints=include_hints,
        ),
        "forecasts": details.get("forecasts"),
        "sale": normalized_sale,
    }
