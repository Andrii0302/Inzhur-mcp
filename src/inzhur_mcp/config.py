"""Runtime configuration for the Inzhur MCP server."""

from __future__ import annotations

import os
from dataclasses import dataclass
from dotenv import load_dotenv

DEFAULT_API_BASE_URL = "https://api.inzhur.reit"
DEFAULT_WEB_BASE_URL = "https://www.inzhur.reit"
DEFAULT_TIMEOUT_SECONDS = 15.0
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:163.0) Gecko/20100101 Firefox/163.0"
)


@dataclass(frozen=True)
class InzhurSettings:
    """Configuration values loaded from environment variables."""

    token: str | None
    api_base_url: str = DEFAULT_API_BASE_URL
    web_base_url: str = DEFAULT_WEB_BASE_URL
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    user_agent: str = DEFAULT_USER_AGENT


def load_settings() -> InzhurSettings:
    """Load Inzhur settings from `.env` and process environment."""
    load_dotenv(override=True)
    raw_token = os.getenv("INZHUR_TOKEN", "").strip()
    timeout_raw = os.getenv("INZHUR_TIMEOUT_SECONDS", "").strip()
    timeout = float(timeout_raw) if timeout_raw else DEFAULT_TIMEOUT_SECONDS
    return InzhurSettings(
        token=raw_token or None,
        api_base_url=os.getenv("INZHUR_API_BASE_URL", DEFAULT_API_BASE_URL).rstrip("/"),
        web_base_url=os.getenv("INZHUR_WEB_BASE_URL", DEFAULT_WEB_BASE_URL).rstrip("/"),
        timeout_seconds=timeout,
    )
