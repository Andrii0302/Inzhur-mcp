"""JWT inspection and auth-status helpers for Inzhur MCP."""

from __future__ import annotations

import base64
import json
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any


@dataclass(frozen=True)
class JwtInfo:
    """Non-sensitive metadata decoded from a JWT payload without signature verification."""

    is_jwt: bool
    issued_at: str | None = None
    expires_at: str | None = None
    expires_in_seconds: int | None = None
    is_expired: bool | None = None
    needs_refresh: bool = False


def _format_utc(timestamp: float) -> str:
    return (
        datetime.fromtimestamp(timestamp, tz=timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _decode_jwt_payload(token: str) -> dict[str, Any] | None:
    parts = token.strip().split(".")
    if len(parts) != 3 or not parts[1]:
        return None
    payload_b64 = parts[1]
    padding = "=" * (-len(payload_b64) % 4)
    try:
        raw = base64.urlsafe_b64decode(payload_b64 + padding)
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def inspect_jwt(
    token: str | None,
    *,
    now: float | None = None,
    leeway_seconds: int = 60,
) -> JwtInfo:
    """Inspect a JWT access token for expiration metadata.

    Non-JWT or opaque tokens (e.g., test placeholders) return ``is_jwt=False`` and
    ``needs_refresh=False`` so callers fall back to normal server-side validation.
    """
    if not token or not token.strip():
        return JwtInfo(is_jwt=False, needs_refresh=True)

    payload = _decode_jwt_payload(token)
    if payload is None:
        return JwtInfo(is_jwt=False, needs_refresh=False)

    now_ts = time.time() if now is None else now
    iat_raw = payload.get("iat")
    exp_raw = payload.get("exp")

    issued_at: str | None = None
    if isinstance(iat_raw, (int, float)) and not isinstance(iat_raw, bool):
        issued_at = _format_utc(float(iat_raw))

    if not isinstance(exp_raw, (int, float)) or isinstance(exp_raw, bool):
        return JwtInfo(is_jwt=True, issued_at=issued_at, needs_refresh=False)

    exp_ts = float(exp_raw)
    expires_in = int(round(exp_ts - now_ts))
    is_expired = now_ts >= exp_ts
    needs_refresh = now_ts >= (exp_ts - max(0, leeway_seconds))

    return JwtInfo(
        is_jwt=True,
        issued_at=issued_at,
        expires_at=_format_utc(exp_ts),
        expires_in_seconds=expires_in,
        is_expired=is_expired,
        needs_refresh=needs_refresh,
    )
