# 🤖 Grok Agent

Your personal **LM-Studio-style coding agent**, powered by **Grok (xAI)** instead of a local model.

Chat with Grok in a slick **popup app window** (no terminal needed) — and Grok can actually
*work on your projects*: it can list, read, write, edit and search files, and run shell
commands inside a workspace folder you choose. It explores first, makes changes, then
verifies them (tests, builds, etc.).

### LM-Studio-style features

- 🪟 **Popup app window** — draggable, minimizable, maximizable, desktop-style
- 🎛 **Model picker** — switch Grok models from the title bar (live list from xAI when keyed)
- ⚙ **Settings popup** — temperature, max tokens, system prompt, presets (Coder / Writer / Analyst / Casual)
- 💬 **Chat history** — sessions auto-save, reload, rename-by-first-message, delete
- 📁 **File browser** — browse + preview workspace files without leaving the app
- 📎 **File attachments** — attach files straight into the conversation
- 🔧 **Agent tools** — toggle tools + auto-approve on/off from the composer bar
- ⚡ **Token usage** — per-turn prompt/completion token counts
- 🧩 **Markdown + code blocks** with copy buttons
- 🌐 **Network vision** — Grok can see which network you're on (WiFi SSID, IPs, gateway, DNS), list devices on your LAN, ping hosts, check ports, and list local listening ports. The sidebar footer shows your live connection at a glance.

## Quick start

```bash
cd grok-agent
pip install -r requirements.txt

# 1. Add your Grok API key (get one at https://console.x.ai)
cp .env.example .env
#    then edit .env and set:  XAI_API_KEY=your-key-here

# 2a. Web chat UI  →  open http://localhost:8000
python -m grok_agent.server

# 2b. …or terminal chat
python -m grok_agent.cli
```

> No API key yet? The agent runs in **demo mode** — the UI works and you can see
> the tools operate on your files, with canned Grok responses.

Point it at a project:

```bash
python -m grok_agent.server --workspace /path/to/your/project
# or set WORKSPACE=... in .env
```

## How it works

```
You ──► Popup app UI ──► GrokAgent loop ──► xAI API (Grok)
                            │  ▲
                            ▼  │ tool results
                       Tools (sandboxed to workspace)
```

1. You send a message.
2. Grok replies — either with text, or with **tool calls**.
3. The agent runs each tool, sends the result back to Grok, and repeats
   (up to 12 rounds) until Grok gives a final answer.

### Tools Grok can use

| Tool | What it does |
|---|---|
| `list_files` | List a directory (optionally recursive) |
| `read_file` | Read a file, optionally a line range |
| `write_file` | Create / overwrite a file |
| `edit_file` | Replace one unique snippet in a file |
| `search_files` | Regex search across files (`file:line` matches) |
| `run_command` | Run a shell command (tests, builds, git…) |
| `get_network_info` | Which network you're on: WiFi SSID, IPs, gateway, DNS (+ public IP) |
| `list_connected_devices` | Devices on your LAN (ARP / neighbour table, passive) |
| `ping_host` | Ping a host to test connectivity / latency |
| `check_port` | Check if a TCP port is open on a host |
| `list_local_ports` | TCP ports listening on this machine |

## Safety

- **Workspace sandbox** — every path is resolved inside the workspace; `../`
  escapes and absolute paths outside it are rejected.
- **Blocked commands** — destructive commands (`rm -rf /`, `mkfs`, fork bombs,
  `curl | sh`, …) are always refused.
- **Approval** — in the popup UI, use the *✓ Auto-approve* pill (or Settings).
  In terminal mode Grok asks before writing files or running commands (`[y/N]`).
  Start with approval **on** until you trust it.

## Configuration (`.env`)

| Variable | Default | Meaning |
|---|---|---|
| `XAI_API_KEY` | — | Your xAI API key |
| `GROK_MODEL` | `grok-4-fast-reasoning` | Model name |
| `WORKSPACE` | current folder | Folder Grok may work in |
| `PORT` | `8000` | Web UI port |

## Try these prompts

- *"List the files in this project and tell me what it is."*
- *"Find where TODOs are in the code."*
- *"Write a README for this project."*
- *"Fix the failing tests and run them to verify."*
- *"What network am I connected to?"* / *"What devices are on my network?"* / *"Ping 8.8.8.8 — is my internet OK?"*

## Project layout

```
grok-agent/
├── grok_agent/
│   ├── agent.py      # Grok chat + tool-calling loop
│   ├── tools.py      # sandboxed file/shell tools
│   ├── config.py     # .env / env config
│   ├── settings.py   # settings + chat sessions persistence
│   ├── cli.py        # terminal chat (optional)
│   ├── server.py     # popup app server (FastAPI + SSE)
│   └── static/       # popup app UI (single HTML page)
├── tests/            # tool sandbox tests
├── requirements.txt
└── .env.example
```

## Tests

```bash
python -m unittest discover -s tests -v
```
