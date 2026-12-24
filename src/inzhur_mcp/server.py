"""FastMCP server definition and read-only Inzhur tools."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any, Literal

from fastmcp import FastMCP

from .analytics import (
    build_portfolio_forecast,
    build_portfolio_summary,
    build_upcoming_payouts,
)
from .client import InzhurAuthError, InzhurClient, InzhurClientError
from .discovery import (
    compact_asset,
    filter_and_sort_catalog,
    simulate_investment as simulate_investment_calc,
)
from .transactions import (
    DEFAULT_SCAN_LIMIT,
    MAX_SCAN_LIMIT,
    filter_transactions,
    summarize_transactions,
)
from .formatting import (
    clean_text,
    normalize_aggregated_incomes,
    normalize_asset_details,
    normalize_asset_summary,
    normalize_broker_account,
    normalize_profile_status,
    normalize_transactions,
    normalize_user_assets,
)

SERVER_INSTRUCTIONS = (
    "Read-only MCP server for Inzhur (inzhur.reit). "
    "All monetary values (UAH and USD) returned by these tools are normalized "
    "to major currency units (e.g., 156442.11 UAH, not kopiykas/cents)."
)


def create_server(
    client_factory: Callable[[], InzhurClient] | None = None,
) -> FastMCP:
    """Create and configure the Inzhur read-only FastMCP server."""
    shared_client: InzhurClient | None = None

    def get_client() -> InzhurClient:
        nonlocal shared_client
        if client_factory is not None:
            return client_factory()
        if shared_client is None:
            shared_client = InzhurClient()
        return shared_client

    @asynccontextmanager
    async def _lifespan(_: FastMCP) -> AsyncIterator[None]:
        try:
            yield
        finally:
            if shared_client is not None:
                await shared_client.aclose()

    mcp = FastMCP(
        "inzhur-readonly",
        instructions=SERVER_INSTRUCTIONS,
        lifespan=_lifespan,
    )

    @mcp.tool()
    async def get_auth_status() -> dict[str, Any]:
        """Return non-sensitive token expiration and auto-refresh lifecycle status."""
        client = get_client()
        return client.get_auth_status()

    @mcp.tool()
    async def refresh_auth() -> dict[str, Any]:
        """Refresh the Inzhur access token using INZHUR_REFRESH_TOKEN and return updated status."""
        client = get_client()
        await client.refresh_access_token(force=True)
        return client.get_auth_status()

    @mcp.tool()
    async def get_profile_status() -> dict[str, Any]:
        """Return non-sensitive account status and onboarding flags from /cms/api/users/me."""
        client = get_client()
        data = await client.get_me()
        result = normalize_profile_status(data)
        # Read after the call so a proactive refresh is reflected.
        result["authMessage"] = client.get_auth_status()["message"]
        return result

    @mcp.tool()
    async def get_broker_account() -> dict[str, Any]:
        """Return broker account balances and breakdown in major UAH and USD units."""
        client = get_client()
        data = await client.get_broker_account()
        return normalize_broker_account(data)

    @mcp.tool()
    async def get_user_assets(enrich_from_catalog: bool = True) -> dict[str, Any]:
        """Return the user's owned funds and bonds with normalized UAH/USD amounts.

        When enrich_from_catalog is True, attaches title, slug, ISIN, and maturityDate
        from the public asset catalog when available.
        """
        client = get_client()
        data = await client.get_user_assets()

        catalog_by_id: dict[int, dict[str, Any]] | None = None
        if enrich_from_catalog:
            try:
                catalog = await client.get_catalog_assets()
                catalog_by_id = {
                    item["id"]: item
                    for item in catalog
                    if isinstance(item, dict) and isinstance(item.get("id"), int)
                }
            except InzhurClientError:
                catalog_by_id = None

        return normalize_user_assets(data, catalog_by_id=catalog_by_id)

    @mcp.tool()
    async def get_transactions(
        page_size: int = 20,
        page: int = 1,
        asset_id: int | None = None,
        tx_type: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        scan_limit: int = DEFAULT_SCAN_LIMIT,
    ) -> dict[str, Any]:
        """Return user transactions (UAH/USD major units) with optional filters and totals.

        The Inzhur API only supports `pageSize`, so paging and filtering happen client-side
        over the most recent transactions. Filters: asset_id, tx_type (e.g. "Purchase",
        "Deposit", "Dividend crediting", "Dividend tax"), date_from/date_to (YYYY-MM-DD,
        inclusive). `summary` aggregates ALL matches within the scanned window, not just the
        returned page. With filters, up to scan_limit recent transactions are scanned; check
        `scan.mayHaveOlder` to know if older history was not covered.
        """
        if page_size < 1 or page_size > 100:
            raise ValueError("page_size must be between 1 and 100.")
        if page < 1:
            raise ValueError("page must be >= 1.")
        if scan_limit < 1 or scan_limit > MAX_SCAN_LIMIT:
            raise ValueError(f"scan_limit must be between 1 and {MAX_SCAN_LIMIT}.")

        filtered = any(v is not None for v in (asset_id, tx_type, date_from, date_to))
        fetch_size = scan_limit if filtered else min(page * page_size, MAX_SCAN_LIMIT)
        if not filtered and page * page_size > MAX_SCAN_LIMIT:
            raise ValueError(f"page * page_size must not exceed {MAX_SCAN_LIMIT}.")

        client = get_client()
        capped_by_api = False
        try:
            raw_items = await client.get_transactions(page_size=fetch_size)
        except InzhurAuthError:
            raise
        except InzhurClientError:
            if fetch_size <= 100:
                raise
            # API may cap pageSize; fall back to the documented-safe maximum.
            raw_items = await client.get_transactions(page_size=100)
            capped_by_api = True

        scanned = normalize_transactions(raw_items)
        matches = filter_transactions(
            scanned,
            asset_id=asset_id,
            tx_type=tx_type,
            date_from=date_from,
            date_to=date_to,
        )
        start = (page - 1) * page_size
        page_items = matches[start : start + page_size]
        requested = 100 if capped_by_api else fetch_size
        return {
            "count": len(page_items),
            "totalMatches": len(matches),
            "page": page,
            "pageSize": page_size,
            "hasNextPage": start + page_size < len(matches),
            "transactions": page_items,
            "summary": summarize_transactions(matches),
            "scan": {
                "scanned": len(scanned),
                "requested": requested,
                "mayHaveOlder": len(raw_items) >= requested,
            },
        }

    @mcp.tool()
    async def get_aggregated_incomes() -> dict[str, Any]:
        """Return aggregated user income totals (lastMonth, lastQuarter, lastYear, allTime) in UAH and USD."""
        client = get_client()
        data = await client.get_aggregated_incomes()
        return normalize_aggregated_incomes(data)

    async def _load_portfolio_summary() -> dict[str, Any]:
        client = get_client()
        raw_broker, raw_assets, catalog, raw_incomes = await asyncio.gather(
            client.get_broker_account(),
            client.get_user_assets(),
            client.get_catalog_assets(),
            client.get_aggregated_incomes(),
        )
        catalog_by_id = {
            item["id"]: item
            for item in catalog
            if isinstance(item, dict) and isinstance(item.get("id"), int)
        }
        return build_portfolio_summary(
            normalize_broker_account(raw_broker),
            normalize_user_assets(raw_assets, catalog_by_id=catalog_by_id),
            catalog,
            normalize_aggregated_incomes(raw_incomes),
        )

    @mcp.tool()
    async def get_portfolio_summary() -> dict[str, Any]:
        """Return combined portfolio totals, unrealized P&L, realized income, allocation, and weighted bond yield."""
        return await _load_portfolio_summary()

    @mcp.resource(
        "inzhur://portfolio/snapshot",
        name="portfolio_snapshot",
        description="Current Inzhur portfolio snapshot (totals, P&L, allocation, positions) as JSON.",
        mime_type="application/json",
    )
    async def portfolio_snapshot() -> str:
        return json.dumps(await _load_portfolio_summary(), ensure_ascii=False, indent=2)

    @mcp.prompt(
        name="portfolio_checkup",
        description="Full checkup of the Inzhur portfolio: performance, allocation, risks, upcoming cash flow.",
    )
    def portfolio_checkup() -> str:
        return (
            "Run a checkup of my Inzhur portfolio. Use get_portfolio_summary for totals, "
            "unrealized P&L and allocation, get_upcoming_payouts for the next 90 days, and "
            "get_transactions (with summary) for recent deposits, purchases, dividends and taxes. "
            "Report: 1) total value, invested amount and unrealized P&L in UAH/USD/%; "
            "2) allocation by asset class and UAH vs USD-linked exposure; 3) realized income; "
            "4) payouts expected in the next 90 days; 5) concentration or currency risks and "
            "idle cash. Quote figures from the tools only, state assumptions, and do not give "
            "buy/sell orders as certainties."
        )

    @mcp.prompt(
        name="bond_ladder_review",
        description="Review OVDP bond holdings as a maturity ladder and suggest gaps to fill.",
    )
    def bond_ladder_review(horizon_months: int = 24) -> str:
        return (
            f"Review my OVDP bond holdings as a maturity ladder over the next {horizon_months} months. "
            "Use get_user_assets and get_upcoming_payouts to map each bond's maturity, coupons and "
            "principal by month, highlight months with no cash flow or heavy concentration, then use "
            "list_assets(asset_type='bond', only_available=True, compact=True, sort_by='maturity') "
            "to find available issues that fill the gaps. For candidates, use simulate_investment "
            "with my available cash. Present a month-by-month table and a short ranked shortlist."
        )

    @mcp.prompt(
        name="reinvestment_plan",
        description="Plan how to reinvest idle cash and upcoming payouts.",
    )
    def reinvestment_plan(amount_uah: float | None = None) -> str:
        budget = (
            f"{amount_uah:,.2f} UAH"
            if amount_uah is not None
            else "my available broker cash (see get_broker_account)"
        )
        return (
            f"Propose a plan to reinvest {budget}. Check get_portfolio_summary for current "
            "allocation and each position's distributionPreferenceMode, get_upcoming_payouts for "
            "cash arriving soon, and list_assets(only_available=True, compact=True, sort_by='yield') "
            "for options. Use simulate_investment to size 2-3 alternatives (units, leftover cash, "
            "expected payouts, tax treatment: OVDP 0% vs ~14% on fund dividends). Compare them "
            "against my current allocation and explain trade-offs. This is analysis only; "
            "nothing can be purchased through this server."
        )

    @mcp.tool()
    async def get_upcoming_payouts(
        from_date: str | None = None,
        to_date: str | None = None,
    ) -> dict[str, Any]:
        """Return a chronological calendar of upcoming bond coupons/redemptions and expected fund dividends."""
        client = get_client()
        raw_assets, catalog, raw_txs = await asyncio.gather(
            client.get_user_assets(),
            client.get_catalog_assets(),
            client.get_transactions(page_size=100),
        )
        catalog_by_id = {
            item["id"]: item
            for item in catalog
            if isinstance(item, dict) and isinstance(item.get("id"), int)
        }
        return build_upcoming_payouts(
            normalize_user_assets(raw_assets, catalog_by_id=catalog_by_id),
            catalog,
            raw_txs,
            from_date=from_date,
            to_date=to_date,
        )

    @mcp.tool()
    async def forecast_portfolio(
        target_date: str,
        as_of: str | None = None,
    ) -> dict[str, Any]:
        """Estimate portfolio value and cash payouts on a future YYYY-MM-DD target_date."""
        client = get_client()
        raw_broker, raw_assets, catalog, raw_txs = await asyncio.gather(
            client.get_broker_account(),
            client.get_user_assets(),
            client.get_catalog_assets(),
            client.get_transactions(page_size=100),
        )
        catalog_by_id = {
            item["id"]: item
            for item in catalog
            if isinstance(item, dict) and isinstance(item.get("id"), int)
        }
        return build_portfolio_forecast(
            normalize_broker_account(raw_broker),
            normalize_user_assets(raw_assets, catalog_by_id=catalog_by_id),
            catalog,
            raw_txs,
            target_date=target_date,
            as_of=as_of,
        )

    @mcp.tool()
    async def list_assets(
        asset_type: Literal["all", "fund", "bond"] = "all",
        active_only: bool = True,
        query: str | None = None,
        sort_by: Literal["yield", "maturity", "price"] | None = None,
        min_yield: float | None = None,
        max_maturity_date: str | None = None,
        only_available: bool = False,
        compact: bool = False,
        limit: int | None = None,
    ) -> dict[str, Any]:
        """List Inzhur funds and government bonds (OVDP) from the public catalog.

        sort_by: "yield" (highest first), "maturity" (soonest first), "price" (cheapest first).
        min_yield: minimum annual buy yield in percent (e.g. 15.0).
        max_maturity_date: YYYY-MM-DD upper bound on bond maturity.
        only_available: only assets with availableQuantity > 0.
        compact: return only id, type, title, isin, maturityDate, buyUAH, sellUAH,
        returnRates, availableQuantity (cheap enough to scan the whole catalog).
        limit: cap the number of returned assets (count still reports total matches).
        """
        if limit is not None and limit < 1:
            raise ValueError("limit must be >= 1 when provided.")
        client = get_client()
        catalog = await client.get_catalog_assets()
        matches = filter_and_sort_catalog(
            catalog,
            asset_type=asset_type,
            active_only=active_only,
            query=query,
            min_yield=min_yield,
            max_maturity_date=max_maturity_date,
            only_available=only_available,
            sort_by=sort_by,
        )
        shown = matches[:limit] if limit else matches
        convert = compact_asset if compact else normalize_asset_summary
        return {
            "count": len(matches),
            "returned": len(shown),
            "assets": [convert(item) for item in shown],
        }

    @mcp.tool()
    async def simulate_investment(
        amount_uah: float,
        asset_id: int | None = None,
        isin: str | None = None,
    ) -> dict[str, Any]:
        """Read-only what-if: units buyable for amount_uah, leftover cash, expected payouts/yield.

        Provide asset_id or isin. Nothing is purchased.
        """
        client = get_client()
        catalog = await client.get_catalog_assets()
        return simulate_investment_calc(
            catalog, amount_uah=amount_uah, asset_id=asset_id, isin=isin
        )

    @mcp.tool()
    async def get_asset_details(
        asset_id: int | None = None,
        isin: str | None = None,
        slug: str | None = None,
        include_hints: bool = False,
    ) -> dict[str, Any]:
        """Return detailed normalized info for specific asset(s) by asset_id, isin, or slug."""
        if asset_id is None and not isin and not slug:
            raise ValueError("Provide at least one of: asset_id, isin, or slug.")

        client = get_client()
        catalog = await client.get_catalog_assets()
        norm_isin = isin.strip().upper() if isin else None
        norm_slug = slug.strip().lower() if slug else None

        matches: list[dict[str, Any]] = []
        for item in catalog:
            if asset_id is not None and item.get("id") != asset_id:
                continue
            details = item.get("assetDetails") or {}
            if norm_isin is not None and str(details.get("isin") or "").upper() != norm_isin:
                continue
            if norm_slug is not None and str(item.get("slug") or "").lower() != norm_slug:
                continue
            matches.append(normalize_asset_details(item, include_hints=include_hints))

        if not matches:
            raise ValueError("No matching asset found in the Inzhur catalog.")

        return {"count": len(matches), "assets": matches}

    return mcp


mcp = create_server()


def main() -> None:
    """Run the Inzhur MCP server over stdio."""
    mcp.run(show_banner=False)
