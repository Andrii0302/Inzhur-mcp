"""Async HTTP client for Inzhur API and public dashboard endpoints."""

from __future__ import annotations

from typing import Any

import httpx

from .config import InzhurSettings, load_settings


class InzhurClientError(RuntimeError):
    """Base error raised for Inzhur API and configuration failures."""


class InzhurAuthError(InzhurClientError):
    """Raised when INZHUR_TOKEN is missing or rejected by the API."""


class InzhurClient:
    """Async client encapsulating authenticated core/CMS and public dashboard requests."""

    def __init__(
        self,
        settings: InzhurSettings | None = None,
        *,
        api_transport: httpx.AsyncBaseTransport | None = None,
        web_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.settings = settings or load_settings()
        self._api_transport = api_transport
        self._web_transport = web_transport

    def _auth_headers(self) -> dict[str, str]:
        if not self.settings.token:
            raise InzhurAuthError(
                "INZHUR_TOKEN is not set. Add INZHUR_TOKEN=<jwt> to your .env file."
            )
        return {
            "Authorization": f"Bearer {self.settings.token}",
            "Origin": self.settings.web_base_url,
            "Accept": "application/json",
            "User-Agent": self.settings.user_agent,
        }

    def _public_headers(self) -> dict[str, str]:
        return {
            "Origin": self.settings.web_base_url,
            "Accept": "application/json",
            "User-Agent": self.settings.user_agent,
        }

    async def _request_json(
        self,
        base_url: str,
        path: str,
        *,
        headers: dict[str, str],
        params: dict[str, Any] | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> Any:
        try:
            async with httpx.AsyncClient(
                base_url=base_url,
                timeout=self.settings.timeout_seconds,
                transport=transport,
            ) as client:
                response = await client.get(path, headers=headers, params=params)
                response.raise_for_status()
                return response.json()
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            if status in (401, 403):
                raise InzhurAuthError(
                    f"Authentication failed (HTTP {status}) calling {path}. "
                    "Your INZHUR_TOKEN in .env may be stale or expired; refresh it in .env."
                ) from exc
            body_preview = exc.response.text[:300].strip()
            raise InzhurClientError(
                f"Inzhur API returned HTTP {status} for {path}: {body_preview}"
            ) from exc
        except httpx.RequestError as exc:
            raise InzhurClientError(
                f"Network error calling {base_url}{path}: {exc}"
            ) from exc

    async def get_me(self) -> dict[str, Any]:
        """GET /cms/api/users/me."""
        return await self._request_json(
            self.settings.api_base_url,
            "/cms/api/users/me",
            headers=self._auth_headers(),
            transport=self._api_transport,
        )

    async def get_broker_account(self) -> dict[str, Any]:
        """GET /core/api/v1/users/broker-account."""
        return await self._request_json(
            self.settings.api_base_url,
            "/core/api/v1/users/broker-account",
            headers=self._auth_headers(),
            transport=self._api_transport,
        )

    async def get_user_assets(self) -> dict[str, Any]:
        """GET /core/api/v1/user-assets."""
        return await self._request_json(
            self.settings.api_base_url,
            "/core/api/v1/user-assets",
            headers=self._auth_headers(),
            transport=self._api_transport,
        )

    async def get_transactions(
        self,
        *,
        page_size: int = 20,
        page: int | None = None,
    ) -> list[dict[str, Any]]:
        """GET /core/api/v1/users/transactions."""
        params: dict[str, Any] = {"pageSize": page_size}
        if page is not None:
            params["page"] = page
        return await self._request_json(
            self.settings.api_base_url,
            "/core/api/v1/users/transactions",
            headers=self._auth_headers(),
            params=params,
            transport=self._api_transport,
        )

    async def get_aggregated_incomes(self) -> dict[str, Any]:
        """GET /core/api/v1/users/incomes/aggregated."""
        return await self._request_json(
            self.settings.api_base_url,
            "/core/api/v1/users/incomes/aggregated",
            headers=self._auth_headers(),
            transport=self._api_transport,
        )

    async def get_catalog_assets(self) -> list[dict[str, Any]]:
        """GET https://www.inzhur.reit/dashboard/_api/assets."""
        return await self._request_json(
            self.settings.web_base_url,
            "/dashboard/_api/assets",
            headers=self._public_headers(),
            transport=self._web_transport,
        )
