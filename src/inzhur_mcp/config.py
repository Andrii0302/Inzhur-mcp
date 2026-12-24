"""Runtime configuration and `.env` lifecycle helpers for the Inzhur MCP server."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import dotenv_values, find_dotenv, load_dotenv, set_key

DEFAULT_API_BASE_URL = "https://api.inzhur.reit"
DEFAULT_WEB_BASE_URL = "https://www.inzhur.reit"
DEFAULT_TIMEOUT_SECONDS = 15.0
DEFAULT_TOKEN_LEEWAY_SECONDS = 60
DEFAULT_CATALOG_CACHE_TTL_SECONDS = 120.0
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:163.0) Gecko/20100101 Firefox/163.0"
)


@dataclass(frozen=True)
class InzhurSettings:
    """Configuration values loaded from environment variables."""

    token: str | None = None
    refresh_token: str | None = None
    api_base_url: str = DEFAULT_API_BASE_URL
    web_base_url: str = DEFAULT_WEB_BASE_URL
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    token_leeway_seconds: int = DEFAULT_TOKEN_LEEWAY_SECONDS
    catalog_cache_ttl_seconds: float = DEFAULT_CATALOG_CACHE_TTL_SECONDS
    user_agent: str = DEFAULT_USER_AGENT
    env_file: Path | None = None
    persist_tokens: bool = False


def _parse_bool(raw: str | None) -> bool | None:
    if raw is None:
        return None
    normalized = raw.strip().lower()
    if not normalized:
        return None
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    return None


def resolve_env_file(env_file: Path | str | None = None) -> Path | None:
    """Locate the `.env` file via explicit path, `INZHUR_ENV_FILE`, CWD, or repo root."""
    if env_file is not None:
        return Path(env_file).expanduser().resolve()

    explicit = os.getenv("INZHUR_ENV_FILE", "").strip()
    if explicit:
        return Path(explicit).expanduser().resolve()

    found = find_dotenv(usecwd=True)
    if found:
        return Path(found).resolve()

    repo_candidate = Path(__file__).resolve().parents[2] / ".env"
    if repo_candidate.is_file():
        return repo_candidate.resolve()

    return None


def read_env_tokens(env_path: Path) -> tuple[str | None, str | None]:
    """Read `INZHUR_TOKEN` and `INZHUR_REFRESH_TOKEN` directly from a `.env` file."""
    values = dotenv_values(env_path)
    token = (values.get("INZHUR_TOKEN") or "").strip() or None
    refresh_token = (values.get("INZHUR_REFRESH_TOKEN") or "").strip() or None
    return token, refresh_token


def persist_env_tokens(
    env_path: Path,
    *,
    access_token: str | None = None,
    refresh_token: str | None = None,
) -> None:
    """Persist refreshed token values back to the `.env` file."""
    if access_token:
        set_key(str(env_path), "INZHUR_TOKEN", access_token, quote_mode="never")
    if refresh_token:
        set_key(str(env_path), "INZHUR_REFRESH_TOKEN", refresh_token, quote_mode="never")


def load_settings(env_file: Path | str | None = None) -> InzhurSettings:
    """Load Inzhur settings from process environment and `.env` (env vars take precedence)."""
    env_path = resolve_env_file(env_file)
    if env_path is not None and env_path.is_file():
        load_dotenv(dotenv_path=env_path, override=False)

    raw_token = os.getenv("INZHUR_TOKEN", "").strip()
    raw_refresh = os.getenv("INZHUR_REFRESH_TOKEN", "").strip()
    timeout_raw = os.getenv("INZHUR_TIMEOUT_SECONDS", "").strip()
    leeway_raw = os.getenv("INZHUR_TOKEN_LEEWAY_SECONDS", "").strip()
    cache_ttl_raw = os.getenv("INZHUR_CATALOG_CACHE_TTL_SECONDS", "").strip()
    persist_flag = _parse_bool(os.getenv("INZHUR_PERSIST_TOKENS"))

    timeout = float(timeout_raw) if timeout_raw else DEFAULT_TIMEOUT_SECONDS
    leeway = int(leeway_raw) if leeway_raw else DEFAULT_TOKEN_LEEWAY_SECONDS
    catalog_cache_ttl = (
        max(0.0, float(cache_ttl_raw))
        if cache_ttl_raw
        else DEFAULT_CATALOG_CACHE_TTL_SECONDS
    )
    persist_tokens = (
        persist_flag
        if persist_flag is not None
        else (env_path is not None and env_path.is_file())
    )

    return InzhurSettings(
        token=raw_token or None,
        refresh_token=raw_refresh or None,
        api_base_url=os.getenv("INZHUR_API_BASE_URL", DEFAULT_API_BASE_URL).rstrip("/"),
        web_base_url=os.getenv("INZHUR_WEB_BASE_URL", DEFAULT_WEB_BASE_URL).rstrip("/"),
        timeout_seconds=timeout,
        token_leeway_seconds=leeway,
        catalog_cache_ttl_seconds=catalog_cache_ttl,
        env_file=env_path,
        persist_tokens=persist_tokens,
    )
