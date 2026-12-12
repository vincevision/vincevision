"""Terminal chat interface — talk to Grok, approve its actions.

Usage:
    python -m grok_agent.cli [--workspace PATH] [--model MODEL] [--auto-approve]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .agent import GrokAgent
from .config import Config

BANNER = """
╭──────────────────────────────────────────────╮
│  Grok Agent — your personal coding agent     │
│  Type /help for commands, /exit to quit      │
╰──────────────────────────────────────────────╯
"""


def ask_approval(name: str, args: dict) -> bool:
    print(f"\n  ⚠  Grok wants to run: {name}({args})")
    try:
        answer = input("  Allow? [y/N] ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print()
        return False
    return answer in ("y", "yes")


def run_cli(config: Config, auto_approve: bool = False) -> int:
    print(BANNER)
    print(f"  Model:     {config.model}")
    print(f"  Workspace: {config.workspace}")
    print(f"  API key:   {'set ✓' if config.has_key else 'NOT SET — demo mode (see .env.example)'}")
    print(f"  Auto-approve: {auto_approve}")
    print()

    agent = GrokAgent(
        api_key=config.api_key,
        model=config.model,
        base_url=config.base_url,
        workspace=config.workspace,
        auto_approve=auto_approve,
        approval_callback=ask_approval,
    )
    history: list[dict] = []

    while True:
        try:
            user = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nBye!")
            return 0
        if not user:
            continue
        if user in ("/exit", "/quit"):
            print("Bye!")
            return 0
        if user == "/clear":
            history.clear()
            print("(history cleared)")
            continue
        if user == "/help":
            print(
                "Commands:\n"
                "  /clear     clear conversation history\n"
                "  /workspace show workspace path\n"
                "  /exit      quit\n\n"
                "Just type what you want Grok to do, e.g.:\n"
                '  "list my project files"\n'
                '  "fix the bug in app.py"\n'
                '  "write a README for this project"'
            )
            continue
        if user == "/workspace":
            print(str(config.workspace))
            continue

        print("\nGrok:")
        for event in agent.run(user, history):
            kind = event.get("type")
            if kind == "text":
                print(event["content"])
            elif kind == "tool_call":
                print(f"\n  🔧 {event['name']}({event['arguments']})")
            elif kind == "tool_result":
                preview = event["result"][:500]
                print(f"  → {preview}{'…' if len(event['result']) > 500 else ''}")
            elif kind == "error":
                print(f"\n  ❌ {event['content']}")
        history.append({"role": "user", "content": user})
        # Keep only the last exchange in history to bound context growth.
        history = history[-10:]
        print()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Grok Agent — terminal chat")
    parser.add_argument("--workspace", default=None, help="Workspace directory (default: cwd)")
    parser.add_argument("--model", default=None, help="Grok model name")
    parser.add_argument("--auto-approve", action="store_true", help="Don't ask before writes/commands")
    args = parser.parse_args(argv)

    config = Config.from_env(workspace=args.workspace)
    if args.model:
        config.model = args.model
    if not Path(config.workspace).exists():
        print(f"Workspace does not exist: {config.workspace}", file=sys.stderr)
        return 1
    return run_cli(config, auto_approve=args.auto_approve)


if __name__ == "__main__":
    raise SystemExit(main())
