"""Persistent app settings + chat sessions (LM-Studio-style).

Settings live in ``settings.json`` next to the project; sessions are one
JSON file per conversation under ``sessions/``.
"""

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path

from .agent import SYSTEM_PROMPT

# Models offered in the picker. If an API key is set we also try the live
# /models endpoint and merge whatever xAI returns.
KNOWN_MODELS = [
    {"id": "grok-4-fast-reasoning", "label": "Grok 4 Fast (Reasoning)", "desc": "Fast + smart, great for coding agents"},
    {"id": "grok-4-1-fast-reasoning", "label": "Grok 4.1 Fast (Reasoning)", "desc": "Newest fast reasoning model"},
    {"id": "grok-4", "label": "Grok 4", "desc": "Flagship reasoning model"},
    {"id": "grok-3", "label": "Grok 3", "desc": "Strong all-rounder"},
    {"id": "grok-3-mini", "label": "Grok 3 Mini", "desc": "Lightweight, quick replies"},
    {"id": "grok-beta", "label": "Grok Beta", "desc": "Latest beta features"},
]

PRESETS = {
    "coder": {
        "label": "💻 Coder",
        "system": SYSTEM_PROMPT,
    },
    "writer": {
        "label": "✍️ Writer",
        "system": "You are Grok, a helpful writing assistant. Write clearly, with good structure and tone. Ask about audience if unclear.",
    },
    "analyst": {
        "label": "📊 Analyst",
        "system": "You are Grok, a data analyst. Be precise, show your reasoning, use tables and bullet points, and call out assumptions.",
    },
    "casual": {
        "label": "💬 Casual",
        "system": "You are Grok, a friendly and witty conversationalist. Keep answers short and fun unless the user asks for depth.",
    },
}

DEFAULT_SETTINGS = {
    "model": "grok-4-fast-reasoning",
    "temperature": 0.7,
    "max_tokens": 2048,
    "system_prompt": SYSTEM_PROMPT,
    "preset": "coder",
    "tools_enabled": True,
    "auto_approve": True,
}


class SettingsStore:
    def __init__(self, base_dir: Path) -> None:
        self.base_dir = Path(base_dir)
        self.path = self.base_dir / "settings.json"
        self.sessions_dir = self.base_dir / "sessions"
        self.sessions_dir.mkdir(parents=True, exist_ok=True)

    def load(self) -> dict:
        if self.path.exists():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                return {**DEFAULT_SETTINGS, **data}
            except (json.JSONDecodeError, OSError):
                pass
        return dict(DEFAULT_SETTINGS)

    def save(self, settings: dict) -> dict:
        merged = {**DEFAULT_SETTINGS, **settings}
        self.path.write_text(json.dumps(merged, indent=2), encoding="utf-8")
        return merged

    # -- sessions -----------------------------------------------------------
    def list_sessions(self) -> list[dict]:
        out = []
        for f in sorted(self.sessions_dir.glob("*.json"), reverse=True):
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
                out.append(
                    {
                        "id": d["id"],
                        "title": d.get("title", "New chat"),
                        "created": d.get("created", 0),
                        "messages": len(d.get("messages", [])),
                    }
                )
            except (json.JSONDecodeError, OSError, KeyError):
                continue
        return out

    def get_session(self, session_id: str) -> dict | None:
        f = self.sessions_dir / f"{session_id}.json"
        if not f.exists():
            return None
        try:
            return json.loads(f.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return None

    def save_session(self, session: dict) -> dict:
        session.setdefault("id", uuid.uuid4().hex[:12])
        session.setdefault("created", time.time())
        session.setdefault("title", "New chat")
        session.setdefault("messages", [])
        f = self.sessions_dir / f"{session['id']}.json"
        f.write_text(json.dumps(session, indent=2), encoding="utf-8")
        return session

    def delete_session(self, session_id: str) -> bool:
        f = self.sessions_dir / f"{session_id}.json"
        if f.exists():
            f.unlink()
            return True
        return False
