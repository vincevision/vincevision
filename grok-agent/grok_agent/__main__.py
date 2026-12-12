"""Entry point: `python -m grok_agent` starts the web UI (default)."""

from .server import main

if __name__ == "__main__":
    raise SystemExit(main())
