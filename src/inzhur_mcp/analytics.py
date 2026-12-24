"""Portfolio analytics, payout calendar, and forecast calculations for Inzhur MCP."""

from __future__ import annotations

import calendar
import re
from datetime import date, datetime, timedelta, timezone
from statistics import median
from typing import Any

from .formatting import clean_text, minor_to_major

DEFAULT_DIVIDEND_TAX_RATE = 0.14
DEFAULT_DIVIDEND_PAYOUT_DAY = 10
MAX_PAYOUT_RANGE_DAYS = 3660  # ~10 years; guards against runaway calendars

_YIELD_RANGE_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*[-–]\s*(\d+(?:[.,]\d+)?)\s*%")
_SINGLE_YIELD_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*%")


def index_catalog(catalog: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    """Index catalog items by integer asset id."""
    return {
        item["id"]: item
        for item in catalog
        if isinstance(item, dict) and isinstance(item.get("id"), int)
    }


def _round2(value: float) -> float:
    return round(value, 2)


def _last_sunday(year: int, month: int) -> date:
    last_day = calendar.monthrange(year, month)[1]
    d = date(year, month, last_day)
    # weekday(): Monday=0 ... Sunday=6
    offset = (d.weekday() + 1) % 7
    return d - timedelta(days=offset)


def _kyiv_offset(utc_dt: datetime) -> timedelta:
    """Return Ukraine (Europe/Kyiv) UTC+2 / UTC+3 DST offset for a UTC datetime."""
    year = utc_dt.year
    dst_start = datetime(
        year, 3, _last_sunday(year, 3).day, 1, 0, tzinfo=timezone.utc
    )
    dst_end = datetime(
        year, 10, _last_sunday(year, 10).day, 1, 0, tzinfo=timezone.utc
    )
    if dst_start <= utc_dt < dst_end:
        return timedelta(hours=3)
    return timedelta(hours=2)


def parse_kyiv_date(value: str | None) -> date | None:
    """Parse an ISO date or UTC timestamp into a Kyiv calendar date."""
    if not value:
        return None
    text = value.strip()
    try:
        if len(text) == 10 and text[4] == "-" and text[7] == "-":
            return date.fromisoformat(text)
        normalized = text[:-1] + "+00:00" if text.endswith("Z") else text
        dt = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.date()
    utc_dt = dt.astimezone(timezone.utc)
    return (utc_dt + _kyiv_offset(utc_dt)).date()


def parse_iso_date(value: str, *, param_name: str = "date") -> date:
    """Parse a strict YYYY-MM-DD date string."""
    try:
        return date.fromisoformat(value.strip())
    except ValueError as exc:
        raise ValueError(f"{param_name} must be in YYYY-MM-DD format.") from exc


def _add_months(year: int, month: int, day: int, delta_months: int) -> date:
    total = (year * 12 + (month - 1)) + delta_months
    target_year, target_month_zero = divmod(total, 12)
    target_month = target_month_zero + 1
    max_day = calendar.monthrange(target_year, target_month)[1]
    return date(target_year, target_month, min(day, max_day))


def _infer_dividend_patterns(
    transactions: list[dict[str, Any]] | None,
) -> tuple[dict[int, int], dict[int, float]]:
    """Infer per-asset payout day of month and tax rate from transaction history."""
    if not transactions:
        return {}, {}

    days_by_asset: dict[int, list[int]] = {}
    gross_by_asset: dict[int, float] = {}
    tax_by_asset: dict[int, float] = {}

    for tx in transactions:
        asset = tx.get("asset") or {}
        asset_id = asset.get("id")
        if not isinstance(asset_id, int):
            continue
        tx_type = str(tx.get("type") or "")
        amount = minor_to_major(tx.get("amount"))
        if amount is None:
            amount = tx.get("amountUAH")
        if not isinstance(amount, (int, float)) or amount <= 0:
            continue

        if tx_type == "Dividend crediting":
            gross_by_asset[asset_id] = gross_by_asset.get(asset_id, 0.0) + float(amount)
            dt = parse_kyiv_date(tx.get("externalCreatedAt"))
            if dt is not None:
                days_by_asset.setdefault(asset_id, []).append(dt.day)
        elif tx_type == "Dividend tax":
            tax_by_asset[asset_id] = tax_by_asset.get(asset_id, 0.0) + float(amount)

    day_map = {
        aid: int(round(median(days)))
        for aid, days in days_by_asset.items()
        if days
    }
    tax_map: dict[int, float] = {}
    for aid, gross in gross_by_asset.items():
        tax = tax_by_asset.get(aid, 0.0)
        if gross > 0 and 0.0 < tax < gross:
            tax_map[aid] = round(tax / gross, 4)

    return day_map, tax_map


def _extract_yield_range(catalog_item: dict[str, Any] | None) -> tuple[float, float] | None:
    """Extract annualized (low, high) yield decimals from catalog yield indicators."""
    if not catalog_item:
        return None
    details = catalog_item.get("assetDetails") or {}
    for ind in details.get("indicators") or []:
        title = str(ind.get("title") or "").lower()
        val_text = str(ind.get("value") or "")
        if "%" not in val_text:
            continue
        if "дохідність" not in title and "yield" not in title:
            continue
        range_match = _YIELD_RANGE_RE.search(val_text)
        if range_match:
            low = float(range_match.group(1).replace(",", ".")) / 100.0
            high = float(range_match.group(2).replace(",", ".")) / 100.0
            return (min(low, high), max(low, high))
        single_match = _SINGLE_YIELD_RE.search(val_text)
        if single_match:
            rate = float(single_match.group(1).replace(",", ".")) / 100.0
            return (rate, rate)
    return None


def _normalized_bond_schedule(catalog_item: dict[str, Any]) -> list[dict[str, Any]]:
    details = catalog_item.get("assetDetails") or {}
    raw_schedule = details.get("paymentSchedule") or []
    parsed: list[dict[str, Any]] = []
    for row in raw_schedule:
        pay_date = parse_kyiv_date(row.get("date"))
        if pay_date is None:
            continue
        amount = minor_to_major(row.get("amount"))
        if amount is None:
            amount = row.get("amountUAH")
        if not isinstance(amount, (int, float)):
            continue
        parsed.append(
            {
                "id": row.get("id"),
                "date": pay_date,
                "amountUAH": float(amount),
            }
        )

    maturity = parse_kyiv_date(details.get("maturityDate"))
    by_date: dict[date, list[dict[str, Any]]] = {}
    for entry in parsed:
        by_date.setdefault(entry["date"], []).append(entry)

    result: list[dict[str, Any]] = []
    for pay_date in sorted(by_date):
        entries = by_date[pay_date]
        for entry in entries:
            is_principal = (
                len(entries) > 1 and entry["amountUAH"] == 1000.0
            ) or (maturity is not None and pay_date == maturity and entry["amountUAH"] == 1000.0)
            result.append(
                {
                    "id": entry["id"],
                    "date": pay_date,
                    "perUnitUAH": entry["amountUAH"],
                    "payoutType": "principal" if is_principal else "coupon",
                }
            )
    return result


def build_portfolio_summary(
    normalized_broker: dict[str, Any],
    normalized_user_assets: dict[str, Any],
    catalog: list[dict[str, Any]],
    normalized_incomes: dict[str, Any],
) -> dict[str, Any]:
    """Compute a complete portfolio summary with unrealized P&L and allocation."""
    catalog_by_id = {
        item["id"]: item
        for item in catalog
        if isinstance(item, dict) and isinstance(item.get("id"), int)
    }
    raw_positions = normalized_user_assets.get("assets") or []

    total_assets_uah = float(
        normalized_broker.get("breakdown", {}).get("assetsValueUAH")
        or sum(
            float((p.get("details") or {}).get("totalAmountUAH") or 0.0)
            for p in raw_positions
        )
    )
    total_assets_usd = float(
        normalized_broker.get("breakdown", {}).get("assetsValueUSD")
        or sum(
            float((p.get("details") or {}).get("totalAmountUSD") or 0.0)
            for p in raw_positions
        )
    )
    invested_total_uah = float(
        normalized_broker.get("investedValueUAH")
        or sum(
            float((p.get("details") or {}).get("investedUAH") or 0.0)
            for p in raw_positions
        )
    )
    invested_total_usd = float(
        normalized_broker.get("investedValueUSD")
        or sum(
            float((p.get("details") or {}).get("investedUSD") or 0.0)
            for p in raw_positions
        )
    )

    positions: list[dict[str, Any]] = []
    allocation_by_type: dict[str, float] = {}
    weighted_bond_yield_num = 0.0
    weighted_bond_yield_den = 0.0
    expected_monthly_uah = 0.0
    expected_monthly_usd = 0.0

    for item in raw_positions:
        asset_id = item.get("id")
        asset_type = str(item.get("type") or "unknown")
        details = item.get("details") or {}
        user_settings = item.get("userSettings") or {}
        cat = catalog_by_id.get(asset_id) if isinstance(asset_id, int) else None
        cat_details = (cat or {}).get("assetDetails") or {}

        invested_uah = float(details.get("investedUAH") or 0.0)
        invested_usd = float(details.get("investedUSD") or 0.0)
        current_uah = float(details.get("totalAmountUAH") or 0.0)
        current_usd = float(details.get("totalAmountUSD") or 0.0)
        pnl_uah = _round2(current_uah - invested_uah)
        pnl_usd = _round2(current_usd - invested_usd)
        pnl_pct = _round2((pnl_uah / invested_uah) * 100.0) if invested_uah > 0 else 0.0
        alloc_pct = (
            _round2((current_uah / total_assets_uah) * 100.0)
            if total_assets_uah > 0
            else 0.0
        )

        allocation_by_type[asset_type] = (
            allocation_by_type.get(asset_type, 0.0) + current_uah
        )

        return_rates = cat_details.get("returnRates")
        if (
            asset_type == "bond"
            and isinstance(return_rates, dict)
            and isinstance(return_rates.get("sell"), (int, float))
            and current_uah > 0
        ):
            weighted_bond_yield_num += float(return_rates["sell"]) * current_uah
            weighted_bond_yield_den += current_uah

        exp_month_uah = details.get("distributionsExpectedMonthlyAmountUAH")
        exp_month_usd = details.get("distributionsExpectedMonthlyAmountUSD")
        if isinstance(exp_month_uah, (int, float)):
            expected_monthly_uah += float(exp_month_uah)
        if isinstance(exp_month_usd, (int, float)):
            expected_monthly_usd += float(exp_month_usd)

        pos_entry: dict[str, Any] = {
            "id": asset_id,
            "type": asset_type,
            "title": item.get("title") or clean_text((cat or {}).get("title")),
            "slug": item.get("slug") or (cat or {}).get("slug"),
            "isin": item.get("isin") or cat_details.get("isin"),
            "maturityDate": item.get("maturityDate") or cat_details.get("maturityDate"),
            "quantity": details.get("certificatesOwnedQuantity"),
            "investedUAH": _round2(invested_uah),
            "investedUSD": _round2(invested_usd),
            "currentValueUAH": _round2(current_uah),
            "currentValueUSD": _round2(current_usd),
            "unrealizedPnlUAH": pnl_uah,
            "unrealizedPnlUSD": pnl_usd,
            "unrealizedPnlPct": pnl_pct,
            "allocationPct": alloc_pct,
            "distributionPreferenceMode": user_settings.get("distributionPreferenceMode"),
            "expectedMonthlyDividendUAH": exp_month_uah,
            "expectedMonthlyDividendUSD": exp_month_usd,
            "returnRates": return_rates,
        }
        positions.append({k: v for k, v in pos_entry.items() if v is not None})

    positions.sort(key=lambda p: float(p.get("currentValueUAH") or 0.0), reverse=True)

    unrealized_uah = _round2(total_assets_uah - invested_total_uah)
    unrealized_usd = _round2(total_assets_usd - invested_total_usd)
    unrealized_pct = (
        _round2((unrealized_uah / invested_total_uah) * 100.0)
        if invested_total_uah > 0
        else 0.0
    )

    allocation_breakdown = {
        kind: {
            "valueUAH": _round2(val),
            "pct": _round2((val / total_assets_uah) * 100.0) if total_assets_uah > 0 else 0.0,
        }
        for kind, val in sorted(allocation_by_type.items())
    }

    return {
        "totals": {
            "totalBalanceUAH": normalized_broker.get("totalBalanceUAH", _round2(total_assets_uah)),
            "totalBalanceUSD": normalized_broker.get("totalBalanceUSD", _round2(total_assets_usd)),
            "assetsValueUAH": _round2(total_assets_uah),
            "assetsValueUSD": _round2(total_assets_usd),
            "cashBalanceUAH": normalized_broker.get("availableBalanceUAH", 0.0),
            "cashBalanceUSD": normalized_broker.get("availableBalanceUSD", 0.0),
            "investedValueUAH": _round2(invested_total_uah),
            "investedValueUSD": _round2(invested_total_usd),
            "unrealizedPnlUAH": unrealized_uah,
            "unrealizedPnlUSD": unrealized_usd,
            "unrealizedPnlPct": unrealized_pct,
        },
        "realizedIncomes": normalized_incomes,
        "expectedMonthlyDividends": {
            "UAH": _round2(expected_monthly_uah),
            "USD": _round2(expected_monthly_usd),
        },
        "weightedBondSellYieldPct": (
            _round2(weighted_bond_yield_num / weighted_bond_yield_den)
            if weighted_bond_yield_den > 0
            else None
        ),
        "allocationByType": allocation_breakdown,
        "positionCount": len(positions),
        "positions": positions,
    }


def build_upcoming_payouts(
    normalized_user_assets: dict[str, Any],
    catalog: list[dict[str, Any]],
    transactions: list[dict[str, Any]] | None = None,
    *,
    from_date: str | None = None,
    to_date: str | None = None,
    as_of: date | None = None,
) -> dict[str, Any]:
    """Build a chronological calendar of upcoming bond coupons/redemptions and fund dividends."""
    today = as_of or date.today()
    start_dt = parse_iso_date(from_date, param_name="from_date") if from_date else today
    catalog_by_id = {
        item["id"]: item
        for item in catalog
        if isinstance(item, dict) and isinstance(item.get("id"), int)
    }

    assets = normalized_user_assets.get("assets") or []
    if to_date:
        end_dt = parse_iso_date(to_date, param_name="to_date")
    else:
        max_maturity = start_dt + timedelta(days=365)
        for item in assets:
            mat = parse_kyiv_date(item.get("maturityDate"))
            if mat is not None and mat > max_maturity:
                max_maturity = mat
        end_dt = max_maturity

    if end_dt < start_dt:
        raise ValueError("to_date must be on or after from_date.")
    if (end_dt - start_dt).days > MAX_PAYOUT_RANGE_DAYS:
        raise ValueError(
            f"Date range must not exceed {MAX_PAYOUT_RANGE_DAYS} days (about 10 years)."
        )

    day_map, tax_map = _infer_dividend_patterns(transactions)
    payouts: list[dict[str, Any]] = []

    for item in assets:
        asset_id = item.get("id")
        asset_type = str(item.get("type") or "")
        details = item.get("details") or {}
        qty = int(details.get("certificatesOwnedQuantity") or 0)
        if qty <= 0:
            continue

        cat = catalog_by_id.get(asset_id) if isinstance(asset_id, int) else None
        title = item.get("title") or clean_text((cat or {}).get("title")) or f"Asset {asset_id}"
        mode = (item.get("userSettings") or {}).get("distributionPreferenceMode")

        if asset_type == "bond" and cat is not None:
            isin = item.get("isin") or (cat.get("assetDetails") or {}).get("isin")
            for row in _normalized_bond_schedule(cat):
                pay_date: date = row["date"]
                if not (start_dt <= pay_date <= end_dt):
                    continue
                gross = _round2(row["perUnitUAH"] * qty)
                payouts.append(
                    {
                        "date": pay_date.isoformat(),
                        "assetId": asset_id,
                        "title": title,
                        "isin": isin,
                        "assetType": "bond",
                        "payoutType": row["payoutType"],
                        "quantity": qty,
                        "perUnitUAH": _round2(row["perUnitUAH"]),
                        "grossUAH": gross,
                        "estimatedTaxUAH": 0.0,
                        "estimatedNetUAH": gross,
                        "distributionMode": mode,
                        "isEstimated": False,
                    }
                )
        elif asset_type == "fund":
            monthly_gross = details.get("distributionsExpectedMonthlyAmountUAH")
            if not isinstance(monthly_gross, (int, float)) or monthly_gross <= 0:
                continue
            payout_day = day_map.get(asset_id, DEFAULT_DIVIDEND_PAYOUT_DAY) if isinstance(asset_id, int) else DEFAULT_DIVIDEND_PAYOUT_DAY
            tax_rate = tax_map.get(asset_id, DEFAULT_DIVIDEND_TAX_RATE) if isinstance(asset_id, int) else DEFAULT_DIVIDEND_TAX_RATE

            month_offset = 0
            while True:
                pay_date = _add_months(start_dt.year, start_dt.month, payout_day, month_offset)
                month_offset += 1
                if pay_date < start_dt:
                    continue
                if pay_date > end_dt:
                    break
                gross = _round2(float(monthly_gross))
                tax = _round2(gross * tax_rate)
                net = _round2(gross - tax)
                payouts.append(
                    {
                        "date": pay_date.isoformat(),
                        "assetId": asset_id,
                        "title": title,
                        "assetType": "fund",
                        "payoutType": "dividend",
                        "quantity": qty,
                        "grossUAH": gross,
                        "estimatedTaxUAH": tax,
                        "estimatedNetUAH": net,
                        "estimatedTaxRate": tax_rate,
                        "distributionMode": mode,
                        "isEstimated": True,
                    }
                )

    payouts.sort(key=lambda row: (row["date"], str(row["title"]), str(row["payoutType"])))

    gross_total = _round2(sum(p["grossUAH"] for p in payouts))
    tax_total = _round2(sum(p["estimatedTaxUAH"] for p in payouts))
    net_total = _round2(sum(p["estimatedNetUAH"] for p in payouts))
    principal_total = _round2(sum(p["grossUAH"] for p in payouts if p["payoutType"] == "principal"))
    income_net_total = _round2(net_total - principal_total)

    return {
        "fromDate": start_dt.isoformat(),
        "toDate": end_dt.isoformat(),
        "payoutCount": len(payouts),
        "totals": {
            "grossUAH": gross_total,
            "estimatedTaxUAH": tax_total,
            "estimatedNetUAH": net_total,
            "principalUAH": principal_total,
            "netIncomeUAH": income_net_total,
        },
        "payouts": payouts,
    }


def build_portfolio_forecast(
    normalized_broker: dict[str, Any],
    normalized_user_assets: dict[str, Any],
    catalog: list[dict[str, Any]],
    transactions: list[dict[str, Any]] | None = None,
    *,
    target_date: str,
    as_of: str | None = None,
) -> dict[str, Any]:
    """Forecast portfolio value and received payouts on a future target date."""
    as_of_dt = parse_iso_date(as_of, param_name="as_of") if as_of else date.today()
    target_dt = parse_iso_date(target_date, param_name="target_date")
    if target_dt < as_of_dt:
        raise ValueError("target_date must be on or after as_of date.")

    days = (target_dt - as_of_dt).days
    if days > MAX_PAYOUT_RANGE_DAYS:
        raise ValueError(
            f"target_date must be within {MAX_PAYOUT_RANGE_DAYS} days (about 10 years) of as_of."
        )
    catalog_by_id = {
        item["id"]: item
        for item in catalog
        if isinstance(item, dict) and isinstance(item.get("id"), int)
    }

    payout_cal = build_upcoming_payouts(
        normalized_user_assets,
        catalog,
        transactions,
        from_date=(as_of_dt + timedelta(days=1)).isoformat(),
        to_date=target_dt.isoformat(),
        as_of=as_of_dt,
    )
    payouts_by_asset: dict[int, list[dict[str, Any]]] = {}
    for row in payout_cal["payouts"]:
        aid = row.get("assetId")
        if isinstance(aid, int):
            payouts_by_asset.setdefault(aid, []).append(row)

    cash_balance_uah = float(normalized_broker.get("availableBalanceUAH") or 0.0)
    assets = normalized_user_assets.get("assets") or []

    assets_low = 0.0
    assets_high = 0.0
    payouts_cash_gross = 0.0
    payouts_cash_tax = 0.0
    payouts_cash_net = 0.0
    current_assets_uah = 0.0
    asset_forecasts: list[dict[str, Any]] = []

    for item in assets:
        asset_id = item.get("id")
        asset_type = str(item.get("type") or "")
        details = item.get("details") or {}
        qty = int(details.get("certificatesOwnedQuantity") or 0)
        current_val = float(details.get("totalAmountUAH") or 0.0)
        current_assets_uah += current_val
        mode = (item.get("userSettings") or {}).get("distributionPreferenceMode")

        cat = catalog_by_id.get(asset_id) if isinstance(asset_id, int) else None
        cat_details = (cat or {}).get("assetDetails") or {}
        title = item.get("title") or clean_text((cat or {}).get("title")) or f"Asset {asset_id}"
        asset_payouts = payouts_by_asset.get(asset_id, []) if isinstance(asset_id, int) else []

        if asset_type == "bond":
            maturity_dt = parse_kyiv_date(item.get("maturityDate") or cat_details.get("maturityDate"))
            return_rates = cat_details.get("returnRates") or {}
            ytm_pct = float(return_rates.get("sell") or return_rates.get("buy") or 0.0) / 100.0

            asset_cash_net = sum(p["estimatedNetUAH"] for p in asset_payouts)
            payouts_cash_gross += sum(p["grossUAH"] for p in asset_payouts)
            payouts_cash_tax += sum(p["estimatedTaxUAH"] for p in asset_payouts)
            payouts_cash_net += asset_cash_net

            if maturity_dt is not None and target_dt >= maturity_dt:
                val_low = 0.0
                val_high = 0.0
                method = "matured_to_cash_payout"
            else:
                ytm_val = current_val * ((1.0 + ytm_pct) ** (days / 365.0)) if ytm_pct > 0 else current_val
                future_schedule = (
                    [
                        r
                        for r in _normalized_bond_schedule(cat)
                        if r["date"] > target_dt
                    ]
                    if cat is not None
                    else []
                )
                future_payout_total = sum(r["perUnitUAH"] * qty for r in future_schedule)
                if maturity_dt is not None and future_payout_total > 0:
                    total_span = max(1, (maturity_dt - as_of_dt).days)
                    linear_val = current_val + (future_payout_total + asset_cash_net - current_val) * (days / total_span) - asset_cash_net
                    val_low = min(ytm_val, linear_val)
                    val_high = max(ytm_val, linear_val)
                else:
                    val_low = ytm_val
                    val_high = ytm_val
                method = "ovdp_ytm_and_schedule_accrual"

            assets_low += val_low
            assets_high += val_high
            asset_forecasts.append(
                {
                    "id": asset_id,
                    "type": asset_type,
                    "title": title,
                    "isin": item.get("isin") or cat_details.get("isin"),
                    "currentValueUAH": _round2(current_val),
                    "projectedAssetValueUAH": {
                        "low": _round2(val_low),
                        "mid": _round2((val_low + val_high) / 2.0),
                        "high": _round2(val_high),
                    },
                    "cashPayoutsReceivedUAH": _round2(asset_cash_net),
                    "method": method,
                }
            )
        else:
            has_distributions = bool(cat_details.get("hasDistributions"))
            yield_range = _extract_yield_range(cat)

            if not has_distributions:
                low_rate, high_rate = yield_range if yield_range else (0.0, 0.0)
                val_low = current_val * (1.0 + low_rate * (days / 365.0))
                val_high = current_val * (1.0 + high_rate * (days / 365.0))
                assets_low += val_low
                assets_high += val_high
                asset_forecasts.append(
                    {
                        "id": asset_id,
                        "type": asset_type,
                        "title": title,
                        "currentValueUAH": _round2(current_val),
                        "projectedAssetValueUAH": {
                            "low": _round2(val_low),
                            "mid": _round2((val_low + val_high) / 2.0),
                            "high": _round2(val_high),
                        },
                        "cashPayoutsReceivedUAH": 0.0,
                        "method": "capitalization_simple_annual_range",
                    }
                )
            else:
                div_gross = sum(p["grossUAH"] for p in asset_payouts)
                div_tax = sum(p["estimatedTaxUAH"] for p in asset_payouts)
                div_net = sum(p["estimatedNetUAH"] for p in asset_payouts)
                low_rate, high_rate = yield_range if yield_range else (0.0, 0.0)

                if mode == "REINVEST":
                    div_only_val = current_val + div_net
                    rate_val = current_val * (1.0 + high_rate * (days / 365.0)) if high_rate > 0 else div_only_val
                    val_low = min(div_only_val, rate_val)
                    val_high = max(div_only_val, rate_val)
                    cash_received = 0.0
                    method = "reinvested_dividends_and_yield_target"
                else:
                    payouts_cash_gross += div_gross
                    payouts_cash_tax += div_tax
                    payouts_cash_net += div_net
                    val_low = current_val
                    val_high = current_val * (1.0 + high_rate * (days / 365.0)) - div_net if high_rate > 0 else current_val
                    val_high = max(val_low, val_high)
                    cash_received = div_net
                    method = "cash_dividends_plus_capitalization"

                assets_low += val_low
                assets_high += val_high
                asset_forecasts.append(
                    {
                        "id": asset_id,
                        "type": asset_type,
                        "title": title,
                        "currentValueUAH": _round2(current_val),
                        "projectedAssetValueUAH": {
                            "low": _round2(val_low),
                            "mid": _round2((val_low + val_high) / 2.0),
                            "high": _round2(val_high),
                        },
                        "reinvestedNetDividendsUAH": _round2(div_net) if mode == "REINVEST" else 0.0,
                        "cashPayoutsReceivedUAH": _round2(cash_received),
                        "method": method,
                    }
                )

    # Use the same basis as the projection (positions + cash) so gains are consistent
    # even if the broker total includes holdings missing from the positions list.
    current_total_uah = _round2(current_assets_uah + cash_balance_uah)
    total_low = _round2(assets_low + cash_balance_uah + payouts_cash_net)
    total_high = _round2(assets_high + cash_balance_uah + payouts_cash_net)
    total_mid = _round2((total_low + total_high) / 2.0)

    return {
        "asOfDate": as_of_dt.isoformat(),
        "targetDate": target_dt.isoformat(),
        "daysHorizon": days,
        "currentTotalUAH": current_total_uah,
        "brokerTotalBalanceUAH": normalized_broker.get("totalBalanceUAH"),
        "projectedAssetsValueUAH": {
            "low": _round2(assets_low),
            "mid": _round2((assets_low + assets_high) / 2.0),
            "high": _round2(assets_high),
        },
        "projectedCashBalanceUAH": _round2(cash_balance_uah + payouts_cash_net),
        "projectedPayoutsReceivedUAH": {
            "grossUAH": _round2(payouts_cash_gross),
            "estimatedTaxUAH": _round2(payouts_cash_tax),
            "netUAH": _round2(payouts_cash_net),
        },
        "projectedTotalPortfolioUAH": {
            "low": total_low,
            "mid": total_mid,
            "high": total_high,
        },
        "estimatedGainUAH": {
            "low": _round2(total_low - current_total_uah),
            "mid": _round2(total_mid - current_total_uah),
            "high": _round2(total_high - current_total_uah),
        },
        "breakdownByAsset": asset_forecasts,
        "assumptions": [
            "Assumes no new external deposits or withdrawals between asOfDate and targetDate.",
            "Assumes constant UAH/USD exchange rate for USD-linked funds (e.g., Inzhur REIT).",
            "Uses stated annual yields/YTM and expected monthly REIT distributions; OVDP coupons are modeled tax-free (0%) while fund dividends apply historical/default ~14% tax withholding.",
        ],
    }
