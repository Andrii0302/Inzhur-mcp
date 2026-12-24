"""Client-side filtering, pagination, and totals for normalized Inzhur transactions."""

from __future__ import annotations

from datetime import date
from typing import Any

from .analytics import _round2, parse_iso_date, parse_kyiv_date

DEFAULT_SCAN_LIMIT = 500
MAX_SCAN_LIMIT = 1000


def filter_transactions(
    transactions: list[dict[str, Any]],
    *,
    asset_id: int | None = None,
    tx_type: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> list[dict[str, Any]]:
    """Filter normalized transactions (inclusive Kyiv-local date bounds, case-insensitive type)."""
    start: date | None = parse_iso_date(date_from, param_name="date_from") if date_from else None
    end: date | None = parse_iso_date(date_to, param_name="date_to") if date_to else None
    if start and end and end < start:
        raise ValueError("date_to must be on or after date_from.")
    wanted_type = tx_type.strip().lower() if tx_type else None

    result: list[dict[str, Any]] = []
    for tx in transactions:
        if asset_id is not None and (tx.get("asset") or {}).get("id") != asset_id:
            continue
        if wanted_type is not None and str(tx.get("type") or "").lower() != wanted_type:
            continue
        if start or end:
            tx_date = parse_kyiv_date(tx.get("externalCreatedAt"))
            if tx_date is None:
                continue
            if (start and tx_date < start) or (end and tx_date > end):
                continue
        result.append(tx)
    return result


def summarize_transactions(transactions: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate totals over (already filtered) normalized transactions."""
    by_type: dict[str, dict[str, Any]] = {}
    for tx in transactions:
        key = str(tx.get("type") or "Unknown")
        bucket = by_type.setdefault(key, {"count": 0, "totalUAH": 0.0})
        bucket["count"] += 1
        bucket["totalUAH"] += float(tx.get("amountUAH") or 0.0)

    def total(name: str) -> float:
        return _round2(by_type.get(name, {}).get("totalUAH", 0.0))

    gross = total("Dividend crediting")
    tax = total("Dividend tax")
    return {
        "totalDepositedUAH": total("Deposit"),
        "totalPurchasedUAH": total("Purchase"),
        "grossDividendsUAH": gross,
        "dividendTaxUAH": tax,
        # Net dividends = what is actually reinvested (REINVEST mode) or paid out.
        "netDividendsUAH": _round2(gross - tax),
        "byType": {
            k: {"count": v["count"], "totalUAH": _round2(v["totalUAH"])}
            for k, v in sorted(by_type.items())
        },
    }
