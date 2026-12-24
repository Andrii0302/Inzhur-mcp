"""Catalog discovery helpers: filtering, sorting, compact views, and investment simulation."""

from __future__ import annotations

import math
from datetime import date
from typing import Any

from .analytics import (
    DEFAULT_DIVIDEND_TAX_RATE,
    _extract_yield_range,
    _normalized_bond_schedule,
    _round2,
    parse_iso_date,
    parse_kyiv_date,
)
from .formatting import clean_text

SORT_KEYS = ("yield", "maturity", "price")


def _details(item: dict[str, Any]) -> dict[str, Any]:
    return item.get("assetDetails") or {}


def buy_yield_pct(item: dict[str, Any]) -> float | None:
    """Annual yield (%) a new buyer gets: bond `returnRates.buy`, else upper fund yield range."""
    rates = _details(item).get("returnRates")
    if isinstance(rates, dict) and isinstance(rates.get("buy"), (int, float)):
        return float(rates["buy"])
    rng = _extract_yield_range(item)
    return round(rng[1] * 100.0, 2) if rng else None


def buy_price_uah(item: dict[str, Any]) -> float | None:
    prices = _details(item).get("prices") or {}
    value = prices.get("buyUAH", prices.get("buy"))
    return float(value) if isinstance(value, (int, float)) else None


def available_quantity(item: dict[str, Any]) -> int | None:
    value = (_details(item).get("securityProperties") or {}).get("availableQuantity")
    return int(value) if isinstance(value, (int, float)) else None


def filter_and_sort_catalog(
    catalog: list[dict[str, Any]],
    *,
    asset_type: str = "all",
    active_only: bool = True,
    query: str | None = None,
    min_yield: float | None = None,
    max_maturity_date: str | None = None,
    only_available: bool = False,
    sort_by: str | None = None,
) -> list[dict[str, Any]]:
    """Filter and sort raw catalog items; returns raw items."""
    if sort_by is not None and sort_by not in SORT_KEYS:
        raise ValueError(f"sort_by must be one of: {', '.join(SORT_KEYS)}.")
    max_maturity = (
        parse_iso_date(max_maturity_date, param_name="max_maturity_date")
        if max_maturity_date
        else None
    )
    needle = query.strip().lower() if query else None

    result: list[dict[str, Any]] = []
    for item in catalog:
        if asset_type != "all" and item.get("type") != asset_type:
            continue
        if active_only and item.get("status") != "active":
            continue
        if needle:
            haystack = " ".join(
                part
                for part in (
                    clean_text(item.get("title")),
                    item.get("slug"),
                    item.get("tag"),
                    _details(item).get("isin"),
                )
                if part
            ).lower()
            if needle not in haystack:
                continue
        if min_yield is not None:
            y = buy_yield_pct(item)
            if y is None or y < min_yield:
                continue
        if max_maturity is not None:
            maturity = parse_kyiv_date(_details(item).get("maturityDate"))
            if maturity is None or maturity > max_maturity:
                continue
        if only_available:
            qty = available_quantity(item)
            if qty is None or qty <= 0:
                continue
        result.append(item)

    if sort_by == "yield":
        # Highest yield first; unknown yields last.
        result.sort(key=lambda i: (buy_yield_pct(i) is None, -(buy_yield_pct(i) or 0.0)))
    elif sort_by == "maturity":
        result.sort(
            key=lambda i: (
                (m := parse_kyiv_date(_details(i).get("maturityDate"))) is None,
                m or date.max,
            )
        )
    elif sort_by == "price":
        result.sort(key=lambda i: (buy_price_uah(i) is None, buy_price_uah(i) or 0.0))
    return result


def compact_asset(item: dict[str, Any]) -> dict[str, Any]:
    """Minimal one-line-per-asset view for scanning the whole catalog cheaply."""
    details = _details(item)
    prices = details.get("prices") or {}
    row = {
        "id": item.get("id"),
        "type": item.get("type"),
        "title": clean_text(item.get("title")),
        "isin": details.get("isin"),
        "maturityDate": details.get("maturityDate"),
        "buyUAH": prices.get("buyUAH", prices.get("buy")),
        "sellUAH": prices.get("sellUAH", prices.get("sell")),
        "returnRates": details.get("returnRates"),
        "availableQuantity": available_quantity(item),
    }
    return {k: v for k, v in row.items() if v is not None}


def simulate_investment(
    catalog: list[dict[str, Any]],
    *,
    amount_uah: float,
    asset_id: int | None = None,
    isin: str | None = None,
    as_of: date | None = None,
) -> dict[str, Any]:
    """Read-only what-if: units purchasable for `amount_uah` and expected payouts."""
    if amount_uah <= 0:
        raise ValueError("amount_uah must be positive.")
    if asset_id is None and not isin:
        raise ValueError("Provide asset_id or isin.")
    norm_isin = isin.strip().upper() if isin else None
    item = next(
        (
            c
            for c in catalog
            if (asset_id is None or c.get("id") == asset_id)
            and (norm_isin is None or str(_details(c).get("isin") or "").upper() == norm_isin)
        ),
        None,
    )
    if item is None:
        raise ValueError("No matching asset found in the Inzhur catalog.")

    price = buy_price_uah(item)
    if not price or price <= 0:
        raise ValueError("Asset has no buy price; it cannot be simulated.")

    today = as_of or date.today()
    affordable = math.floor(amount_uah / price)
    avail = available_quantity(item)
    units = min(affordable, avail) if avail is not None else affordable
    capped = avail is not None and affordable > avail
    spent = _round2(units * price)

    result: dict[str, Any] = {
        "asset": compact_asset(item),
        "amountUAH": _round2(amount_uah),
        "pricePerUnitUAH": price,
        "units": units,
        "spentUAH": spent,
        "leftoverUAH": _round2(amount_uah - spent),
        "cappedByAvailableQuantity": capped,
    }
    if units == 0:
        result["note"] = (
            "No units available to buy."
            if avail is not None and avail <= 0
            else "Amount is below the price of one unit."
        )
        return result

    if item.get("type") == "bond":
        future = [r for r in _normalized_bond_schedule(item) if r["date"] > today]
        payouts = [
            {
                "date": r["date"].isoformat(),
                "payoutType": r["payoutType"],
                "amountUAH": _round2(r["perUnitUAH"] * units),
            }
            for r in future
        ]
        total = _round2(sum(p["amountUAH"] for p in payouts))
        gain = _round2(total - spent)
        result.update(
            {
                "payouts": payouts,
                "totalPayoutsUAH": total,
                "expectedGainUAH": gain,
                "expectedGainPct": _round2(gain / spent * 100.0) if spent else 0.0,
                "annualYieldPct": buy_yield_pct(item),
                "taxNote": "OVDP coupons are modeled tax-free (0%).",
            }
        )
    else:
        rng = _extract_yield_range(item)
        if rng:
            result["expectedAnnualGrossUAH"] = {
                "low": _round2(spent * rng[0]),
                "high": _round2(spent * rng[1]),
            }
            if _details(item).get("hasDistributions"):
                keep = 1 - DEFAULT_DIVIDEND_TAX_RATE
                result["expectedAnnualNetOfTaxUAH"] = {
                    "low": _round2(spent * rng[0] * keep),
                    "high": _round2(spent * rng[1] * keep),
                }
                result["taxNote"] = (
                    f"Fund dividends modeled with ~{DEFAULT_DIVIDEND_TAX_RATE:.0%} tax withholding."
                )
        else:
            result["note"] = "No published yield range for this fund; expected return unavailable."
    return result
