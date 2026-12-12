"""The Grok agent loop — chat with Grok, let it use tools on your projects.

Uses xAI's OpenAI-compatible API (https://api.x.ai/v1), so the official
``openai`` Python SDK works directly. The loop is:

    user message -> Grok -> tool calls? -> run tools -> results back to Grok
                 -> ... -> final text answer

Events are yielded as dicts so the web UI can render them:

    {"type": "text",        "content": "..."}     # assistant text
    {"type": "tool_call",   "name": ..., "arguments": ...}
    {"type": "tool_result", "name": ..., "result": "..."}
    {"type": "usage",       "prompt_tokens": ..., "completion_tokens": ...}
    {"type": "error",       "content": "..."}
    {"type": "done"}
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Iterator

from . import tools as tool_mod

SYSTEM_PROMPT = """You are Grok Agent, a personal coding assistant running on the user's own machine.
You can read, write, edit and search files, run shell commands inside the user's workspace,
and inspect the network the machine is connected to (WiFi SSID, IPs, gateway, DNS,
connected devices, ping / port checks) using the tools provided.

Rules:
- Always explore before changing: use list_files / read_file / search_files to understand the project first.
- Prefer edit_file for small changes and write_file for new files or full rewrites.
- After making changes, run relevant commands (tests, linters, builds) to verify they work.
- For network questions ("what WiFi am I on?", "is the internet working?", "what devices
  are on my network?"), use get_network_info / list_connected_devices / ping_host /
  check_port / list_local_ports instead of guessing.
- Keep answers concise. Show file paths and command output when relevant.
- If a tool returns an error, explain it briefly and try a different approach.
- Never try to access paths outside the workspace — they are blocked.
- When you finish a task, summarise what you did and what changed.
"""

ApprovalCallback = Callable[[str, dict[str, Any]], bool]


class GrokAgent:
    def __init__(
        self,
        api_key: str = "",
        model: str = "grok-4-fast-reasoning",
        base_url: str = "https://api.x.ai/v1",
        workspace: Path | None = None,
        auto_approve: bool = False,
        approval_callback: ApprovalCallback | None = None,
        max_iterations: int = 12,
        temperature: float = 0.7,
        max_tokens: int = 2048,
        system_prompt: str = SYSTEM_PROMPT,
        tools_enabled: bool = True,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.base_url = base_url
        self.workspace = Path(workspace or Path.cwd()).resolve()
        self.auto_approve = auto_approve
        self.approval_callback = approval_callback
        self.max_iterations = max_iterations
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.system_prompt = system_prompt
        self.tools_enabled = tools_enabled
        self._client = None

    @property
    def has_key(self) -> bool:
        return bool(self.api_key and self.api_key.strip())

    def _get_client(self):
        if self._client is None:
            from openai import OpenAI

            self._client = OpenAI(api_key=self.api_key, base_url=self.base_url)
        return self._client

    # -- approval -----------------------------------------------------------
    def _approved(self, name: str, args: dict[str, Any]) -> bool:
        if name not in tool_mod.MUTATING_TOOLS:
            return True
        if self.auto_approve:
            return True
        if self.approval_callback is None:
            return False  # mutating tools need explicit approval by default
        return bool(self.approval_callback(name, args))

    # -- main entry point ---------------------------------------------------
    def run(
        self,
        user_message: str,
        history: list[dict[str, Any]] | None = None,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        system_prompt: str | None = None,
        tools_enabled: bool | None = None,
    ) -> Iterator[dict[str, Any]]:
        """Run one user turn, yielding events. ``history`` is prior chat messages."""
        use_model = model or self.model
        use_temp = self.temperature if temperature is None else temperature
        use_max = self.max_tokens if max_tokens is None else max_tokens
        use_system = system_prompt or self.system_prompt
        use_tools = self.tools_enabled if tools_enabled is None else tools_enabled

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": use_system},
            *[
                {"role": m["role"], "content": m["content"]}
                for m in (history or [])
                if m.get("role") in ("user", "assistant") and m.get("content")
            ],
            {"role": "user", "content": user_message},
        ]

        if not self.has_key:
            yield from self._demo_run(user_message)
            return

        client = self._get_client()
        total_prompt = 0
        total_completion = 0
        for _ in range(self.max_iterations):
            kwargs: dict[str, Any] = {
                "model": use_model,
                "messages": messages,
                "temperature": use_temp,
                "max_tokens": use_max,
            }
            if use_tools:
                kwargs["tools"] = tool_mod.TOOL_SCHEMAS
                kwargs["tool_choice"] = "auto"
            try:
                response = client.chat.completions.create(**kwargs)
            except Exception as exc:  # API/network errors surface as an event
                yield {"type": "error", "content": f"Grok API error: {exc}"}
                yield {"type": "done"}
                return

            usage = getattr(response, "usage", None)
            if usage is not None:
                total_prompt += getattr(usage, "prompt_tokens", 0) or 0
                total_completion += getattr(usage, "completion_tokens", 0) or 0

            message = response.choices[0].message
            tool_calls = getattr(message, "tool_calls", None) or []

            if message.content:
                yield {"type": "text", "content": message.content}

            if not tool_calls:
                break  # final answer, no more tools

            messages.append(
                {
                    "role": "assistant",
                    "content": message.content or "",
                    "tool_calls": [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {
                                "name": tc.function.name,
                                "arguments": tc.function.arguments,
                            },
                        }
                        for tc in tool_calls
                    ],
                }
            )

            for tc in tool_calls:
                name = tc.function.name
                raw_args = tc.function.arguments or "{}"
                try:
                    args = json.loads(raw_args) if raw_args.strip() else {}
                except Exception:
                    args = {}

                yield {"type": "tool_call", "name": name, "arguments": args}

                if not self._approved(name, args):
                    result = f"Skipped: user did not approve {name}."
                else:
                    result = tool_mod.execute_tool(self.workspace, name, raw_args)

                yield {"type": "tool_result", "name": name, "result": result}
                messages.append(
                    {"role": "tool", "tool_call_id": tc.id, "content": result}
                )
        else:
            yield {
                "type": "error",
                "content": f"Stopped after {self.max_iterations} tool iterations.",
            }

        if total_prompt or total_completion:
            yield {
                "type": "usage",
                "prompt_tokens": total_prompt,
                "completion_tokens": total_completion,
            }
        yield {"type": "done"}

    # -- demo mode (no API key) ---------------------------------------------
    def _demo_run(self, user_message: str) -> Iterator[dict[str, Any]]:
        """Canned responses so the UI works before you add an API key."""
        yield {
            "type": "text",
            "content": (
                "👋 I'm running in **demo mode** — no Grok API key found yet.\n\n"
                "To chat with real Grok:\n"
                "1. Get a key at https://console.x.ai\n"
                "2. Copy `.env.example` to `.env` and set `XAI_API_KEY=...`\n"
                "3. Restart the agent\n\n"
                "Meanwhile, here's a live demo of my tools on your workspace "
                f"(`{self.workspace}`):"
            ),
        }
        yield {"type": "tool_call", "name": "list_files", "arguments": {"path": "."}}
        result = tool_mod.execute_tool(self.workspace, "list_files", '{"path": "."}')
        yield {"type": "tool_result", "name": "list_files", "result": result}
        yield {
            "type": "text",
            "content": (
                f"You asked: *{user_message}*\n\n"
                "In real mode I would reason about this with Grok, call tools "
                "like the one above, and edit your project files for you."
            ),
        }
        yield {"type": "done"}
