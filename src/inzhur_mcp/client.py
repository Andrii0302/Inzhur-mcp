"""Async HTTP client for Inzhur API and public dashboard endpoints."""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from typing import Any

import httpx

from .auth import inspect_jwt
from .config import (
    InzhurSettings,
    load_settings,
    persist_env_tokens,
    read_env_tokens,
)


class InzhurClientError(RuntimeError):
    """Base error raised for Inzhur API and configuration failures."""


class InzhurAuthError(InzhurClientError):
    """Raised when auth tokens are missing, expired, or rejected by the API."""


class InzhurClient:
    """Async client encapsulating authenticated core/CMS/auth and public dashboard requests."""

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
        self._access_token: str | None = self.settings.token
        self._refresh_token: str | None = self.settings.refresh_token
        self._refresh_lock = asyncio.Lock()
        self._last_refreshed_at: str | None = None
        self._refresh_count: int = 0
        self._env_mtime: float | None = self._read_env_mtime()
        self._adopt_newer_env_tokens()
        self._api_http_client: httpx.AsyncClient | None = None
        self._web_http_client: httpx.AsyncClient | None = None
        self._catalog_lock = asyncio.Lock()
        self._catalog_cache: list[dict[str, Any]] | None = None
        self._catalog_cached_at: float | None = None

    async def __aenter__(self) -> InzhurClient:
        return self

    async def __aexit__(self, *_: Any) -> None:
        await self.aclose()

    def _get_http_client(self, *, is_web: bool) -> httpx.AsyncClient:
        if is_web:
            if self._web_http_client is None or self._web_http_client.is_closed:
                self._web_http_client = httpx.AsyncClient(
                    base_url=self.settings.web_base_url,
                    timeout=self.settings.timeout_seconds,
                    transport=self._web_transport,
                )
            return self._web_http_client

        if self._api_http_client is None or self._api_http_client.is_closed:
            self._api_http_client = httpx.AsyncClient(
                base_url=self.settings.api_base_url,
                timeout=self.settings.timeout_seconds,
                transport=self._api_transport,
            )
        return self._api_http_client

    async def aclose(self) -> None:
        """Close pooled HTTP clients."""
        for attr in ("_api_http_client", "_web_http_client"):
            http_client: httpx.AsyncClient | None = getattr(self, attr)
            if http_client is not None and not http_client.is_closed:
                await http_client.aclose()
            setattr(self, attr, None)

    def invalidate_catalog_cache(self) -> None:
        """Clear any cached public asset catalog."""
        self._catalog_cache = None
        self._catalog_cached_at = None

    def _read_env_mtime(self) -> float | None:
        env_file = self.settings.env_file
        if env_file is None or not env_file.is_file():
            return None
        try:
            return env_file.stat().st_mtime
        except OSError:
            return None

    def _sync_env_file_if_changed(self) -> None:
        """Pick up manual `.env` edits without restarting the MCP server."""
        env_file = self.settings.env_file
        if env_file is None:
            return
        current_mtime = self._read_env_mtime()
        if current_mtime is None or current_mtime == self._env_mtime:
            return
        token, refresh_token = read_env_tokens(env_file)
        if token:
            self._access_token = token
        if refresh_token:
            self._refresh_token = refresh_token
        self._env_mtime = current_mtime

    def _adopt_newer_env_tokens(self) -> None:
        """Prefer `.env` tokens persisted by a previous refresh over stale harness env values.

        Refresh tokens rotate, so after a refresh the harness-provided copy is no longer
        valid. When `.env` holds an access token that outlives the configured one, adopt
        both of its tokens.
        """
        env_file = self.settings.env_file
        if env_file is None or not env_file.is_file():
            return
        token, refresh_token = read_env_tokens(env_file)
        if not token or token == self._access_token:
            return

        def _exp(value: str | None) -> float:
            info = inspect_jwt(value)
            if not info.is_jwt or info.expires_in_seconds is None:
                return float("-inf")
            return float(info.expires_in_seconds)

        if _exp(token) > _exp(self._access_token):
            self._access_token = token
            if refresh_token:
                self._refresh_token = refresh_token

    def _persist_tokens(self) -> None:
        env_file = self.settings.env_file
        if not self.settings.persist_tokens or env_file is None or not env_file.is_file():
            return
        persist_env_tokens(
            env_file,
            access_token=self._access_token,
            refresh_token=self._refresh_token,
        )
        self._env_mtime = self._read_env_mtime()

    def _auth_headers(self, access_token: str) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {access_token}",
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

    def _refresh_headers(self) -> dict[str, str]:
        cookies = [f"refreshToken={self._refresh_token}"]
        headers: dict[str, str] = {
            "Origin": self.settings.web_base_url,
            "Accept": "application/json",
            "User-Agent": self.settings.user_agent,
            "x-client-platform": "web",
            "x-lang": "uk",
        }
        if self._access_token:
            headers["Authorization"] = f"Bearer {self._access_token}"
            cookies.append(f"accessToken={self._access_token}")
        headers["Cookie"] = "; ".join(cookies)
        return headers

    async def refresh_access_token(
        self,
        *,
        expected_token: str | None = None,
        force: bool = False,
    ) -> str:
        """Refresh the Inzhur JWT access token via `/auth/api/v1/auth/refresh`."""
        async with self._refresh_lock:
            self._sync_env_file_if_changed()

            if (
                not force
                and expected_token is not None
                and self._access_token
                and self._access_token != expected_token
            ):
                info = inspect_jwt(
                    self._access_token,
                    leeway_seconds=self.settings.token_leeway_seconds,
                )
                if not info.needs_refresh:
                    return self._access_token

            if not self._refresh_token:
                raise InzhurAuthError(
                    "Cannot refresh INZHUR_TOKEN because INZHUR_REFRESH_TOKEN is not set. "
                    "Add INZHUR_REFRESH_TOKEN=<cookie_value> to your .env or MCP environment."
                )

            path = "/auth/api/v1/auth/refresh"
            try:
                client = self._get_http_client(is_web=False)
                response = await client.post(
                    path,
                    headers=self._refresh_headers(),
                    content=b"",
                )
                response.raise_for_status()
                payload = response.json()
            except httpx.HTTPStatusError as exc:
                status = exc.response.status_code
                if status in (401, 403):
                    raise InzhurAuthError(
                        f"Refresh token was rejected (HTTP {status}) calling {path}. "
                        "Your INZHUR_REFRESH_TOKEN may be expired; update it from your browser cookies."
                    ) from exc
                body_preview = exc.response.text[:300].strip()
                raise InzhurClientError(
                    f"Inzhur auth refresh returned HTTP {status}: {body_preview}"
                ) from exc
            except httpx.RequestError as exc:
                raise InzhurClientError(
                    f"Network error calling {self.settings.api_base_url}{path}: {exc}"
                ) from exc

            if not isinstance(payload, dict):
                raise InzhurAuthError(
                    "Unexpected response from Inzhur auth refresh endpoint."
                )

            mode = payload.get("mode")
            new_access_token = str(payload.get("accessToken") or "").strip()
            if mode != "authenticated" or not new_access_token:
                raise InzhurAuthError(
                    f"Inzhur auth refresh did not return an authenticated session (mode={mode!r}). "
                    "Your INZHUR_REFRESH_TOKEN is expired or invalid; update it from your browser cookies."
                )

            rotated_refresh = (response.cookies.get("refreshToken") or "").strip()
            if rotated_refresh:
                self._refresh_token = rotated_refresh

            self._access_token = new_access_token
            self._last_refreshed_at = (
                datetime.now(timezone.utc)
                .replace(microsecond=0)
                .isoformat()
                .replace("+00:00", "Z")
            )
            self._refresh_count += 1
            self._persist_tokens()
            return new_access_token

    async def _ensure_access_token(self) -> str:
        self._sync_env_file_if_changed()

        if not self._access_token:
            if self._refresh_token:
                return await self.refresh_access_token(force=True)
            raise InzhurAuthError(
                "INZHUR_TOKEN is not set. Add INZHUR_TOKEN=<jwt> (and optionally "
                "INZHUR_REFRESH_TOKEN=<cookie>) to your .env or MCP environment."
            )

        info = inspect_jwt(
            self._access_token,
            leeway_seconds=self.settings.token_leeway_seconds,
        )
        if info.needs_refresh:
            if self._refresh_token:
                return await self.refresh_access_token(expected_token=self._access_token)
            if info.is_expired:
                raise InzhurAuthError(
                    "INZHUR_TOKEN is expired and INZHUR_REFRESH_TOKEN is not set. "
                    "Refresh INZHUR_TOKEN or add INZHUR_REFRESH_TOKEN in .env."
                )

        return self._access_token

    def _auth_message(self, info: Any) -> str:
        """Human-readable token lifecycle message (never includes token contents)."""
        auto = bool(self._refresh_token)
        if not self._access_token:
            return (
                "No access token set; it will be obtained via INZHUR_REFRESH_TOKEN."
                if auto
                else "No INZHUR_TOKEN set and no INZHUR_REFRESH_TOKEN to obtain one."
            )
        secs = info.expires_in_seconds
        if secs is None:
            return "Access token expiry is unknown (not a decodable JWT)."
        if secs <= 0:
            return (
                "Access token is expired; it will be refreshed automatically on the next call."
                if auto
                else "Access token is EXPIRED and no INZHUR_REFRESH_TOKEN is set; update INZHUR_TOKEN."
            )
        hours, rem = divmod(secs, 3600)
        text = f"{hours}h {rem // 60}m" if hours else f"{rem // 60}m {rem % 60}s"
        base = f"Access token expires in {text}"
        if auto:
            return f"{base}; auto-refresh is enabled."
        return f"{base}; no INZHUR_REFRESH_TOKEN set, so it cannot be renewed automatically."

    def get_auth_status(self) -> dict[str, Any]:
        """Return non-sensitive token and refresh lifecycle status."""
        self._sync_env_file_if_changed()
        info = inspect_jwt(
            self._access_token,
            leeway_seconds=self.settings.token_leeway_seconds,
        )
        return {
            "hasAccessToken": bool(self._access_token),
            "hasRefreshToken": bool(self._refresh_token),
            "autoRefreshEnabled": bool(self._refresh_token),
            "isJwt": info.is_jwt,
            "tokenIssuedAt": info.issued_at,
            "tokenExpiresAt": info.expires_at,
            "tokenExpiresInSeconds": info.expires_in_seconds,
            "message": self._auth_message(info),
            "isTokenExpired": info.is_expired,
            "needsRefresh": info.needs_refresh if self._access_token else True,
            "lastRefreshedAt": self._last_refreshed_at,
            "refreshCount": self._refresh_count,
            "persistEnvPath": (
                str(self.settings.env_file)
                if self.settings.persist_tokens and self.settings.env_file is not None
                else None
            ),
        }

    async def _request_json(
        self,
        base_url: str,
        path: str,
        *,
        headers: dict[str, str] | None = None,
        params: dict[str, Any] | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        requires_auth: bool = False,
    ) -> Any:
        used_token: str | None = None
        if requires_auth:
            used_token = await self._ensure_access_token()
            request_headers = self._auth_headers(used_token)
        else:
            request_headers = headers or self._public_headers()

        is_web = base_url == self.settings.web_base_url and transport is self._web_transport

        for attempt in range(2):
            try:
                client = self._get_http_client(is_web=is_web)
                response = await client.get(
                    path,
                    headers=request_headers,
                    params=params,
                )
                response.raise_for_status()
                return response.json()
            except httpx.HTTPStatusError as exc:
                status = exc.response.status_code
                if status in (401, 403):
                    if (
                        requires_auth
                        and attempt == 0
                        and self._refresh_token
                    ):
                        new_token = await self.refresh_access_token(
                            expected_token=used_token,
                        )
                        used_token = new_token
                        request_headers = self._auth_headers(new_token)
                        continue

                    hint = (
                        "Both INZHUR_TOKEN and INZHUR_REFRESH_TOKEN failed; update them in .env."
                        if self._refresh_token
                        else "Your INZHUR_TOKEN may be stale or expired; refresh it or set INZHUR_REFRESH_TOKEN in .env."
                    )
                    raise InzhurAuthError(
                        f"Authentication failed (HTTP {status}) calling {path}. {hint}"
                    ) from exc

                body_preview = exc.response.text[:300].strip()
                raise InzhurClientError(
                    f"Inzhur API returned HTTP {status} for {path}: {body_preview}"
                ) from exc
            except httpx.RequestError as exc:
                raise InzhurClientError(
                    f"Network error calling {base_url}{path}: {exc}"
                ) from exc

        raise InzhurAuthError(f"Authentication failed calling {path}.")

    async def get_me(self) -> dict[str, Any]:
        """GET /cms/api/users/me."""
        return await self._request_json(
            self.settings.api_base_url,
            "/cms/api/users/me",
            transport=self._api_transport,
            requires_auth=True,
        )

    async def get_broker_account(self) -> dict[str, Any]:
        """GET /core/api/v1/users/broker-account."""
        return await self._request_json(
            self.settings.api_base_url,
            "/core/api/v1/users/broker-account",
            transport=self._api_transport,
            requires_auth=True,
        )

    async def get_user_assets(self) -> dict[str, Any]:
        """GET /core/api/v1/user-assets."""
        return await self._request_json(
            self.settings.api_base_url,
            "/core/api/v1/user-assets",
            transport=self._api_transport,
            requires_auth=True,
        )

    async def get_transactions(
        self,
        *,
        page_size: int = 20,
    ) -> list[dict[str, Any]]:
        """GET /core/api/v1/users/transactions (only `pageSize` is supported upstream)."""
        params: dict[str, Any] = {"pageSize": page_size}
        data = await self._request_json(
            self.settings.api_base_url,
            "/core/api/v1/users/transactions",
            params=params,
            transport=self._api_transport,
            requires_auth=True,
        )
        if not isinstance(data, list):
            raise InzhurClientError("Unexpected transactions response shape (expected a list).")
        return data

    async def get_aggregated_incomes(self) -> dict[str, Any]:
        """GET /core/api/v1/users/incomes/aggregated."""
        return await self._request_json(
            self.settings.api_base_url,
            "/core/api/v1/users/incomes/aggregated",
            transport=self._api_transport,
            requires_auth=True,
        )

    async def get_catalog_assets(
        self,
        *,
        force_refresh: bool = False,
    ) -> list[dict[str, Any]]:
        """GET https://www.inzhur.reit/dashboard/_api/assets with optional TTL cache."""
        ttl = self.settings.catalog_cache_ttl_seconds
        if (
            not force_refresh
            and ttl > 0
            and self._catalog_cache is not None
            and self._catalog_cached_at is not None
            and (time.monotonic() - self._catalog_cached_at) < ttl
        ):
            return self._catalog_cache

        async with self._catalog_lock:
            if (
                not force_refresh
                and ttl > 0
                and self._catalog_cache is not None
                and self._catalog_cached_at is not None
                and (time.monotonic() - self._catalog_cached_at) < ttl
            ):
                return self._catalog_cache

            catalog = await self._request_json(
                self.settings.web_base_url,
                "/dashboard/_api/assets",
                headers=self._public_headers(),
                transport=self._web_transport,
                requires_auth=False,
            )
            if not isinstance(catalog, list):
                raise InzhurClientError("Unexpected catalog response shape (expected a list).")
            if ttl > 0:
                self._catalog_cache = catalog
                self._catalog_cached_at = time.monotonic()
            return catalog
