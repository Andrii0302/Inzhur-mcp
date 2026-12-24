"""Backwards-compatible entrypoint for `src/inzhur_mcp/main.py`."""

from inzhur_mcp.server import main, mcp

if __name__ == "__main__":
    main()
