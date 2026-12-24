# inzhur-mcp

[English](README.md) | [Українська](README.uk.md)

Read-only MCP server for [Inzhur](https://www.inzhur.reit/) built with `fastmcp` and `httpx`.

All monetary values returned in UAH and USD are normalized from API minor units (kopiykas/cents) to major currency units (e.g. `156442.11` UAH).

## Project Structure

```text
src/inzhur_mcp/
├── __init__.py      # Package exports (create_server, main, mcp)
├── __main__.py      # `python -m inzhur_mcp` entrypoint
├── config.py        # Environment loading (.env / INZHUR_TOKEN)
├── client.py        # Async InzhurClient for api.inzhur.reit and www.inzhur.reit
├── formatting.py    # Minor-to-major unit & catalog response normalizers
├── server.py        # FastMCP instance & read-only tools
└── main.py          # Compatibility entrypoint
tests/
└── test_inzhur_mcp.py
```

## Configuration

Copy `.env_example` to `.env` in the project root and set your Inzhur JWT bearer token:

```env
INZHUR_TOKEN=eyJ...
```

Optional environment variables:
- `INZHUR_API_BASE_URL` (default: `https://api.inzhur.reit`)
- `INZHUR_WEB_BASE_URL` (default: `https://www.inzhur.reit`)
- `INZHUR_TIMEOUT_SECONDS` (default: `15.0`)

## Available Tools

| Tool | Source Endpoint | Auth Required | Description |
| --- | --- | --- | --- |
| `get_profile_status` | `GET /cms/api/users/me` | Yes | Non-sensitive account status and onboarding flags |
| `get_broker_account` | `GET /core/api/v1/users/broker-account` | Yes | Broker account balances and breakdown (UAH/USD) |
| `get_user_assets` | `GET /core/api/v1/user-assets` | Yes | Owned funds & bonds, enriched with catalog metadata |
| `get_transactions` | `GET /core/api/v1/users/transactions` | Yes | Paginated transaction history (`page_size`, optional `page`) |
| `get_aggregated_incomes` | `GET /core/api/v1/users/incomes/aggregated` | Yes | Income totals for last month, quarter, year, and all time |
| `list_assets` | `GET /dashboard/_api/assets` | No | Filterable catalog of Inzhur funds and OVDP bonds |
| `get_asset_details` | `GET /dashboard/_api/assets` | No | Full asset details by `asset_id`, `isin`, or `slug` |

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
        "INZHUR_TOKEN": "eyJ..."
      }
    }
  }
}
```

Notes:
- On Windows, replace `/path/to/inzhur-mcp` with the absolute path (for example, `C:\\Users\\<user>\\Desktop\\inzhur-mcp`).
- If you already placed `INZHUR_TOKEN` in the project's `.env` file (and launch via `uv --directory ...`), you can omit the `"env"` block. Note that `load_dotenv(override=True)` prefers values from `.env` in the working directory over process environment variables.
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
