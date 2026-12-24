# inzhur-mcp

[English](README.md) | [Українська](README.uk.md)

Read-only MCP server for [Inzhur](https://www.inzhur.reit/) built with `fastmcp` and `httpx`.

All monetary values returned in UAH and USD are normalized from API minor units (kopiykas/cents) to major currency units (e.g. `156442.11` UAH).

## Project Structure

```text
src/inzhur_mcp/
├── __init__.py      # Package exports (create_server, main, mcp)
├── __main__.py      # `python -m inzhur_mcp` entrypoint
├── config.py        # Environment loading & .env token persistence
├── auth.py          # JWT expiration inspection helpers
├── client.py        # Async InzhurClient with auto-refresh & public catalog calls
├── formatting.py    # Minor-to-major unit & catalog response normalizers
├── server.py        # FastMCP instance & read-only tools
└── main.py          # Compatibility entrypoint
tests/
└── test_inzhur_mcp.py
```

## Configuration

Copy `.env_example` to `.env` in the project root and set your Inzhur JWT bearer token (and optional `INZHUR_REFRESH_TOKEN` cookie for automatic token renewal):

```env
INZHUR_TOKEN=eyJ...
INZHUR_REFRESH_TOKEN=...
```

How token lifecycle works:
- When `INZHUR_REFRESH_TOKEN` (from the `refreshToken` browser cookie on `inzhur.reit`) is set, the server automatically refreshes expired/expiring JWTs via `POST /auth/api/v1/auth/refresh` before making requests (or on `401`/`403` retry) and persists rotated tokens back to `.env` if present.
- You can also start with only `INZHUR_REFRESH_TOKEN` set, or edit `.env` on disk while the server is running (changes are picked up automatically without restart).
- Explicit environment variables (e.g. from an MCP harness `env` block) take precedence over `.env` on startup.

Optional environment variables:
- `INZHUR_REFRESH_TOKEN` (cookie value used to renew `INZHUR_TOKEN` automatically)
- `INZHUR_API_BASE_URL` (default: `https://api.inzhur.reit`)
- `INZHUR_WEB_BASE_URL` (default: `https://www.inzhur.reit`)
- `INZHUR_TIMEOUT_SECONDS` (default: `15.0`)
- `INZHUR_TOKEN_LEEWAY_SECONDS` (default: `60` — refresh proactively this many seconds before `exp`)
- `INZHUR_CATALOG_CACHE_TTL_SECONDS` (default: `120` — how long the public asset catalog is cached and shared across tools; `0` disables the cache)
- `INZHUR_PERSIST_TOKENS` (default: `true` when `.env` exists — save refreshed tokens back to `.env`)
- `INZHUR_ENV_FILE` (optional explicit path to `.env`)

## Available Tools

| Tool | Source Endpoint | Auth Required | Description |
| --- | --- | --- | --- |
| `get_auth_status` | Local / `.env` | No | Non-sensitive token expiration and auto-refresh status |
| `refresh_auth` | `POST /auth/api/v1/auth/refresh` | Refresh cookie | Force-refresh `INZHUR_TOKEN` using `INZHUR_REFRESH_TOKEN` |
| `get_profile_status` | `GET /cms/api/users/me` | Yes | Non-sensitive account status and onboarding flags |
| `get_broker_account` | `GET /core/api/v1/users/broker-account` | Yes | Broker account balances and breakdown (UAH/USD) |
| `get_user_assets` | `GET /core/api/v1/user-assets` | Yes | Owned funds & bonds, enriched with catalog metadata |
| `get_transactions` | `GET /core/api/v1/users/transactions` | Yes | Transactions with client-side paging (`page`, `page_size`; upstream only supports `pageSize`), filters (`asset_id`, `tx_type`, `date_from`, `date_to`) and totals (deposited, purchased, gross/net dividends, tax) |
| `get_aggregated_incomes` | `GET /core/api/v1/users/incomes/aggregated` | Yes | Income totals for last month, quarter, year, and all time |
| `get_portfolio_summary` | Core + catalog | Yes | Totals, unrealized P&L (UAH/USD/%), realized income, allocation by asset class, weighted bond yield |
| `get_upcoming_payouts` | Core + catalog | Yes | Chronological calendar of bond coupons/redemptions and expected fund dividends (`from_date`, `to_date`) |
| `forecast_portfolio` | Core + catalog | Yes | Projected value and cumulative payouts to `target_date`, with tax treatment and distribution mode |
| `list_assets` | `GET /dashboard/_api/assets` | No | Catalog of funds and OVDP bonds with `sort_by` (yield/maturity/price), `min_yield`, `max_maturity_date`, `only_available`, `compact`, `limit` |
| `simulate_investment` | `GET /dashboard/_api/assets` | No | Read-only what-if: units buyable for `amount_uah`, leftover cash, expected payouts/yield |
| `get_asset_details` | `GET /dashboard/_api/assets` | No | Full asset details by `asset_id`, `isin`, or `slug` |

## Prompts & Resources

| Name | Kind | Description |
| --- | --- | --- |
| `portfolio_checkup` | Prompt | Full checkup: performance, allocation, risks, upcoming 90-day cash flow |
| `bond_ladder_review` | Prompt | OVDP maturity-ladder review with gap-filling candidates (`horizon_months`, default 24) |
| `reinvestment_plan` | Prompt | Reinvestment alternatives sized with `simulate_investment` (optional `amount_uah`) |
| `inzhur://portfolio/snapshot` | Resource | Current portfolio summary as JSON, attachable as context |

## Adding to an MCP Client (Harness)

The server communicates over **stdio**. First, install dependencies in the project root:

```powershell
uv sync
```

### Standard `mcpServers` config (Antigravity, Claude Desktop, Cursor, Windsurf, etc.)

Add the following entry to your MCP harness configuration file (e.g. `mcp_config.json`, `claude_desktop_config.json`, or `~/.cursor/mcp.json`):

```json
{
  "mcpServers": {
    "inzhur-readonly": {
      "command": "uv",
      "args": [
        "--directory",
        "/path/to/inzhur-mcp",
        "run",
        "inzhur-mcp"
      ],
      "env": {
        "INZHUR_TOKEN": "eyJ...",
        "INZHUR_REFRESH_TOKEN": "..."
      }
    }
  }
}
```

Notes:
- On Windows, replace `/path/to/inzhur-mcp` with the absolute path (for example, `C:\\Users\\<user>\\Desktop\\inzhur-mcp`).
- If you already placed `INZHUR_TOKEN` and `INZHUR_REFRESH_TOKEN` in the project's `.env` file (and launch via `uv --directory ...`), you can omit the `"env"` block. Explicit harness `"env"` variables override `.env` on startup (`load_dotenv(override=False)`), while `.env` is used as fallback and updated when tokens refresh.
- If `uv` is not on your harness `PATH`, specify the full path to `uv` (e.g. `C:\\Users\\<user>\\.local\\bin\\uv.exe` or `~/.local/bin/uv`) or invoke Python directly from the virtual environment:

```json
{
  "mcpServers": {
    "inzhur-readonly": {
      "command": "/path/to/inzhur-mcp/.venv/bin/python",
      "args": ["-m", "inzhur_mcp"],
      "env": {
        "INZHUR_TOKEN": "eyJ..."
      }
    }
  }
}
```

*(On Windows, use `C:\\path\\to\\inzhur-mcp\\.venv\\Scripts\\python.exe`.)*

### VS Code (`.vscode/mcp.json`)

```json
{
  "servers": {
    "inzhur-readonly": {
      "type": "stdio",
      "command": "uv",
      "args": [
        "--directory",
        "${workspaceFolder}",
        "run",
        "inzhur-mcp"
      ],
      "env": {
        "INZHUR_TOKEN": "${input:inzhur_token}"
      }
    }
  },
  "inputs": [
    {
      "id": "inzhur_token",
      "type": "promptString",
      "description": "Inzhur JWT bearer token",
      "password": true
    }
  ]
}
```

### Claude Code CLI

```bash
claude mcp add inzhur-readonly -e INZHUR_TOKEN=eyJ... -- uv --directory /path/to/inzhur-mcp run inzhur-mcp
```

After adding the configuration, restart or reload MCP servers in your harness and verify that tools such as `list_assets` or `get_broker_account` appear.

## Running

```powershell
uv run inzhur-mcp
```

Or via Python module:

```powershell
uv run python -m inzhur_mcp
```

## Testing

```powershell
uv run python -m unittest discover -s tests -v
```
