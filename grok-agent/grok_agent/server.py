"""Web chat interface — FastAPI server + popup app UI (LM-Studio style).

Usage:
    python -m grok_agent.server [--workspace PATH] [--port 8000]

Endpoints:
    GET  /                       popup app UI
    GET  /api/health             status (key set? model? workspace?)
    GET  /api/models             Grok model picker list
    GET  /api/settings           current settings
    POST /api/settings           update + persist settings
    GET  /api/presets            system-prompt presets
    GET  /api/sessions           list saved chats
    GET  /api/sessions/{id}      load one chat
    POST /api/sessions           save a chat
    DELETE /api/sessions/{id}    delete a chat
    GET  /api/files?path=.       browse workspace files
    GET  /api/file?path=..       read one file
    POST /api/chat               SSE stream of agent events
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from fastapi import FastAPI, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

from .agent import GrokAgent
from .config import Config
from .settings import KNOWN_MODELS, PRESETS, SettingsStore
from . import tools as tool_mod

STATIC_DIR = Path(__file__).resolve().parent / "static"
APP_DIR = Path(__file__).resolve().parent.parent  # grok-agent/


def create_app(config: Config) -> FastAPI:
    store = SettingsStore(APP_DIR)
    app = FastAPI(title="Grok Agent")

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/")
    def index():
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/health")
    def health():
        return {
            "ok": True,
            "has_key": config.has_key,
            "model": store.load()["model"],
            "workspace": str(config.workspace),
        }

    @app.get("/api/models")
    def models():
        # Start from the known list; if we have a key, merge live /models.
        merged = {m["id"]: dict(m) for m in KNOWN_MODELS}
        if config.has_key:
            try:
                import urllib.request

                req = urllib.request.Request(
                    f"{config.base_url}/models",
                    headers={"Authorization": f"Bearer {config.api_key}"},
                )
                with urllib.request.urlopen(req, timeout=8) as resp:
                    data = json.loads(resp.read().decode())
                for item in data.get("data", []):
                    mid = item.get("id")
                    if mid and mid not in merged:
                        merged[mid] = {"id": mid, "label": mid, "desc": "From xAI API"}
            except Exception:
                pass  # fall back to the known list
        return {"models": list(merged.values())}

    @app.get("/api/settings")
    def get_settings():
        return store.load()

    @app.post("/api/settings")
    async def update_settings(request: Request):
        body = await request.json()
        return store.save(body)

    @app.get("/api/presets")
    def presets():
        return {"presets": PRESETS}

    @app.get("/api/sessions")
    def sessions():
        return {"sessions": store.list_sessions()}

    @app.get("/api/sessions/{session_id}")
    def get_session(session_id: str):
        s = store.get_session(session_id)
        if s is None:
            return JSONResponse({"error": "not found"}, status_code=404)
        return s

    @app.post("/api/sessions")
    async def save_session(request: Request):
        body = await request.json()
        return store.save_session(body)

    @app.delete("/api/sessions/{session_id}")
    def delete_session(session_id: str):
        ok = store.delete_session(session_id)
        return {"deleted": ok}

    @app.get("/api/network")
    def network():
        """Live network status for the popup UI (WiFi, IPs, gateway…)."""
        try:
            info = tool_mod.get_network_info(config.workspace)
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=500)
        # Parse the human-readable report into structured fields for the UI.
        fields: dict[str, str] = {}
        for line in info.splitlines():
            if ":" in line and not line.startswith(" "):
                key, _, val = line.partition(":")
                fields[key.strip().lower()] = val.strip()
        return {
            "raw": info,
            "hostname": fields.get("hostname", ""),
            "local_ips": fields.get("local ip(s)", ""),
            "ssid": fields.get("wifi network (ssid)", ""),
            "gateway": fields.get("default gateway", ""),
            "dns": fields.get("dns server(s)", ""),
        }

    @app.get("/api/files")
    def files(path: str = Query(default=".")):
        try:
            listing = tool_mod.list_files(config.workspace, path)
        except tool_mod.ToolError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        return {"path": path, "listing": listing}

    @app.get("/api/file")
    def file(path: str = Query(...)):
        try:
            content = tool_mod.read_file(config.workspace, path)
        except tool_mod.ToolError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        return {"path": path, "content": content}

    @app.post("/api/chat")
    async def chat(request: Request):
        body = await request.json()
        message = str(body.get("message", "")).strip()
        history = body.get("history") or []
        settings = store.load()

        agent = GrokAgent(
            api_key=config.api_key,
            model=body.get("model") or settings["model"],
            base_url=config.base_url,
            workspace=config.workspace,
            auto_approve=bool(body.get("auto_approve", settings["auto_approve"])),
            temperature=float(body.get("temperature", settings["temperature"])),
            max_tokens=int(body.get("max_tokens", settings["max_tokens"])),
            system_prompt=body.get("system_prompt") or settings["system_prompt"],
            tools_enabled=bool(body.get("tools_enabled", settings["tools_enabled"])),
        )

        def stream():
            for event in agent.run(message, history):
                yield f"data: {json.dumps(event)}\n\n"

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    return app


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Grok Agent — web chat")
    parser.add_argument("--workspace", default=None)
    parser.add_argument("--model", default=None)
    parser.add_argument("--host", default=None)
    parser.add_argument("--port", type=int, default=None)
    args = parser.parse_args(argv)

    config = Config.from_env(workspace=args.workspace)
    if args.model:
        config.model = args.model
    if args.host:
        config.host = args.host
    if args.port:
        config.port = args.port

    import uvicorn

    print(f"Grok Agent popup UI → http://{config.host}:{config.port}")
    print(f"  Model: {config.model} | Workspace: {config.workspace}")
    print(f"  API key: {'set ✓' if config.has_key else 'NOT SET — demo mode'}")
    uvicorn.run(create_app(config), host=config.host, port=config.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
