"""Configuration loaded from environment / .env file."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # pragma: no cover - dotenv is optional at import time
    pass


def _find_env_file() -> Path | None:
    """Look for a .env file next to the project root / cwd."""
    for base in (Path.cwd(), Path(__file__).resolve().parent.parent):
        candidate = base / ".env"
        if candidate.exists():
            return candidate
    return None


@dataclass
class Config:
    api_key: str = ""
    model: str = "grok-4-fast-reasoning"
    base_url: str = "https://api.x.ai/v1"
    workspace: Path = Path.cwd()
    port: int = 8000
    host: str = "0.0.0.0"

    @property
    def has_key(self) -> bool:
        return bool(self.api_key and self.api_key.strip())

    @classmethod
    def from_env(cls, workspace: str | Path | None = None) -> "Config":
        # Re-try loading .env in case it appeared after import.
        try:
            from dotenv import load_dotenv

            load_dotenv()
        except ImportError:
            pass

        api_key = os.getenv("XAI_API_KEY") or os.getenv("GROK_API_KEY") or ""
        model = os.getenv("GROK_MODEL") or os.getenv("XAI_MODEL") or "grok-4-fast-reasoning"
        base_url = os.getenv("XAI_BASE_URL") or "https://api.x.ai/v1"
        ws = Path(workspace) if workspace else Path(os.getenv("WORKSPACE") or os.getcwd())
        port = int(os.getenv("PORT", "8000"))
        host = os.getenv("HOST", "0.0.0.0")
        return cls(
            api_key=api_key.strip(),
            model=model,
            base_url=base_url,
            workspace=ws.resolve(),
            port=port,
            host=host,
        )
