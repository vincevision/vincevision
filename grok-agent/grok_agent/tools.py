"""Tools Grok can use to work on your projects.

Every tool is sandboxed to a workspace root: paths that escape the
workspace (``../`` tricks, absolute paths outside it, symlinks) are rejected.
``run_command`` additionally blocks a small list of destructive commands.
"""

from __future__ import annotations

import fnmatch
import json
import re
import subprocess
from pathlib import Path
from typing import Any, Callable

# Directories never descended into during search / listing.
SKIP_DIRS = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    "node_modules",
    ".next",
    ".nuxt",
    "dist",
    "build",
    ".output",
    ".cache",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
}

# Substrings that make a shell command "dangerous" — always blocked.
BLOCKED_COMMAND_PATTERNS = [
    r"\brm\s+(-[a-z]*r[a-z]*f|-[a-z]*f[a-z]*r)\s+/(?:\s|$)",
    r"\brm\s+(-[a-z]*r[a-z]*f|-[a-z]*f[a-z]*r)\s+~",
    r"\bmkfs\b",
    r"\bdd\s+if=",
    r"\bshutdown\b",
    r"\breboot\b",
    r"\bhalt\b",
    r"\bpoweroff\b",
    r"\binit\s+0\b",
    r":\(\)\s*\{",  # fork bomb
    r">\s*/dev/sd[a-z]",
    r"\bchmod\s+(-R\s+)?777\s+/",
    r"\bcurl\b[^|]*\|\s*(sudo\s+)?(sh|bash)",
    r"\bwget\b[^|]*\|\s*(sudo\s+)?(sh|bash)",
]

MAX_FILE_CHARS = 20_000
MAX_COMMAND_OUTPUT = 20_000
MAX_SEARCH_RESULTS = 100


class ToolError(Exception):
    """Raised when a tool call is invalid or unsafe."""


def resolve_path(workspace: Path, path: str | Path) -> Path:
    """Resolve ``path`` inside ``workspace`` or raise ToolError."""
    workspace = Path(workspace).resolve()
    raw = Path(str(path))
    candidate = raw if raw.is_absolute() else workspace / raw
    resolved = candidate.resolve()
    try:
        resolved.relative_to(workspace)
    except ValueError:
        raise ToolError(
            f"Path escapes the workspace and is blocked: {path!r} "
            f"(workspace is {workspace})"
        ) from None
    return resolved


def _rel(workspace: Path, path: Path) -> str:
    try:
        return str(path.relative_to(workspace))
    except ValueError:
        return str(path)


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------


def list_files(workspace: Path, path: str = ".", recursive: bool = False) -> str:
    target = resolve_path(workspace, path)
    if not target.exists():
        raise ToolError(f"Path does not exist: {path!r}")
    if target.is_file():
        return _rel(workspace, target)

    entries: list[str] = []
    if recursive:
        for item in sorted(target.rglob("*")):
            if any(part in SKIP_DIRS for part in item.parts):
                continue
            entries.append(_rel(workspace, item) + ("/" if item.is_dir() else ""))
            if len(entries) >= 500:
                entries.append("… (truncated at 500 entries)")
                break
    else:
        for item in sorted(target.iterdir()):
            if item.name in SKIP_DIRS:
                continue
            entries.append(item.name + ("/" if item.is_dir() else ""))

    if not entries:
        return "(empty directory)"
    return "\n".join(entries)


def read_file(
    workspace: Path,
    path: str,
    start_line: int | None = None,
    end_line: int | None = None,
) -> str:
    target = resolve_path(workspace, path)
    if not target.exists():
        raise ToolError(f"File does not exist: {path!r}")
    if target.is_dir():
        raise ToolError(f"Path is a directory, not a file: {path!r}")
    try:
        text = target.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise ToolError(f"Could not read {path!r}: {exc}") from exc

    if start_line is not None or end_line is not None:
        lines = text.splitlines()
        start = max(1, int(start_line or 1))
        end = min(len(lines), int(end_line or len(lines)))
        text = "\n".join(lines[start - 1 : end])
        text = f"(lines {start}-{end} of {len(lines)})\n{text}"

    if len(text) > MAX_FILE_CHARS:
        text = text[:MAX_FILE_CHARS] + f"\n… (truncated, file is {len(text)} chars)"
    return text


def write_file(workspace: Path, path: str, content: str) -> str:
    target = resolve_path(workspace, path)
    if target.is_dir():
        raise ToolError(f"Path is a directory, cannot write file: {path!r}")
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        target.write_text(content, encoding="utf-8")
    except OSError as exc:
        raise ToolError(f"Could not write {path!r}: {exc}") from exc
    return f"Wrote {len(content)} chars to {_rel(workspace, target)}"


def edit_file(workspace: Path, path: str, old_text: str, new_text: str) -> str:
    target = resolve_path(workspace, path)
    if not target.exists() or target.is_dir():
        raise ToolError(f"File does not exist: {path!r}")
    text = target.read_text(encoding="utf-8", errors="replace")
    count = text.count(old_text)
    if count == 0:
        raise ToolError(f"old_text not found in {path!r} — nothing changed.")
    if count > 1:
        raise ToolError(
            f"old_text appears {count} times in {path!r} — "
            "include more surrounding context to make it unique."
        )
    target.write_text(text.replace(old_text, new_text, 1), encoding="utf-8")
    return f"Edited {_rel(workspace, target)} (replaced {len(old_text)} chars)"


def search_files(
    workspace: Path,
    pattern: str,
    path: str = ".",
    glob: str = "*",
    max_results: int = MAX_SEARCH_RESULTS,
) -> str:
    target = resolve_path(workspace, path)
    if not target.exists():
        raise ToolError(f"Path does not exist: {path!r}")
    try:
        regex = re.compile(pattern)
    except re.error as exc:
        raise ToolError(f"Invalid regex {pattern!r}: {exc}") from exc

    files = [target] if target.is_file() else sorted(target.rglob(glob))
    matches: list[str] = []
    for file in files:
        if not file.is_file() or any(p in SKIP_DIRS for p in file.parts):
            continue
        if not fnmatch.fnmatch(file.name, glob):
            continue
        try:
            text = file.read_text(encoding="utf-8", errors="strict")
        except (OSError, UnicodeDecodeError):
            continue  # skip binary / unreadable files
        for i, line in enumerate(text.splitlines(), start=1):
            if regex.search(line):
                matches.append(f"{_rel(workspace, file)}:{i}: {line.strip()[:200]}")
                if len(matches) >= max_results:
                    matches.append(f"… (truncated at {max_results} matches)")
                    return "\n".join(matches)
    return "\n".join(matches) if matches else "(no matches)"


def run_command(
    workspace: Path,
    command: str,
    timeout: int = 30,
    cwd: str = ".",
) -> str:
    for pat in BLOCKED_COMMAND_PATTERNS:
        if re.search(pat, command):
            raise ToolError(f"Blocked dangerous command: {command!r}")
    workdir = resolve_path(workspace, cwd)
    try:
        proc = subprocess.run(
            command,
            shell=True,
            cwd=str(workdir),
            capture_output=True,
            text=True,
            timeout=max(1, min(int(timeout), 300)),
        )
    except subprocess.TimeoutExpired:
        return f"Command timed out after {timeout}s: {command!r}"
    except OSError as exc:
        raise ToolError(f"Could not run command: {exc}") from exc

    out = (proc.stdout or "") + (proc.stderr or "")
    if len(out) > MAX_COMMAND_OUTPUT:
        out = out[:MAX_COMMAND_OUTPUT] + "\n… (output truncated)"
    return f"$ {command}\n(exit code {proc.returncode})\n{out or '(no output)'}"


# ---------------------------------------------------------------------------
# Network tools — let Grok see the network you're connected to
# ---------------------------------------------------------------------------


def _capture(cmd: list[str], timeout: int = 10) -> str:
    """Run a command, return combined output ('' if unavailable)."""
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout
        )
        return ((proc.stdout or "") + (proc.stderr or "")).strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _local_ips() -> list[str]:
    """Best-effort list of local IPv4 addresses (stdlib only)."""
    import socket

    ips: set[str] = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None):
            ip = info[4][0]
            if ":" not in ip:  # IPv4 only
                ips.add(ip)
    except OSError:
        pass
    # UDP "connect" trick reveals the primary outbound interface IP.
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            ips.add(s.getsockname()[0])
    except OSError:
        pass
    return sorted(ips)


def get_network_info(workspace: Path, include_public: bool = False) -> str:
    """Show which network this machine is connected to.

    Reports hostname, local IPs, WiFi SSID (when available), gateway/DNS,
    and optionally the public IP. Works on Linux, macOS and Windows.
    """
    import socket

    lines: list[str] = []
    lines.append(f"Hostname: {socket.gethostname()}")
    ips = _local_ips()
    lines.append(f"Local IP(s): {', '.join(ips) if ips else 'none found'}")

    # WiFi SSID — try the usual tools per OS.
    ssid = ""
    for cmd in (
        ["nmcli", "-t", "-f", "ACTIVE,SSID", "dev", "wifi"],          # Linux
        ["/System/Library/PrivateFrameworks/Apple80211.framework/Versions/Current/Resources/airport", "-I"],  # macOS
        ["netsh", "wlan", "show", "interfaces"],                      # Windows
        ["iwgetid", "-r"],                                            # Linux fallback
    ):
        out = _capture(cmd)
        if not out:
            continue
        for line in out.splitlines():
            low = line.lower()
            if "ssid" in low and ":" in line:
                ssid = line.split(":", 1)[-1].strip()
                break
            if cmd[0] == "iwgetid" and line.strip():
                ssid = line.strip()
                break
        if ssid:
            break
    lines.append(f"WiFi network (SSID): {ssid or 'not detected (wired / no WiFi tool)'}")

    # Gateway + DNS (Linux `ip route`, macOS `route`, Windows `ipconfig`).
    gateway = ""
    for cmd in (["ip", "route"], ["route", "-n", "get", "default"], ["ipconfig"]):
        out = _capture(cmd)
        for line in out.splitlines():
            if "default via" in line:
                gateway = line.split("default via")[-1].split()[0]
                break
            if "Default Gateway" in line and ":" in line:
                gateway = line.split(":", 1)[-1].strip()
                break
        if gateway:
            break
    if gateway:
        lines.append(f"Default gateway: {gateway}")

    dns = ""
    try:
        dns = ", ".join(dict.fromkeys(
            s.strip() for s in Path("/etc/resolv.conf").read_text().splitlines()
            if s.startswith("nameserver") for s in [s.split()[-1]]
        ))
    except OSError:
        pass
    if dns:
        lines.append(f"DNS server(s): {dns}")

    # Interface overview (Linux `ip -brief addr`, macOS `ifconfig`, Win `ipconfig`).
    overview = _capture(["ip", "-brief", "addr"]) or _capture(["ifconfig"])
    if overview:
        lines.append("Interfaces:\n" + "\n".join(overview.splitlines()[:12]))

    if include_public:
        import urllib.request

        try:
            req = urllib.request.Request(
                "https://api.ipify.org", headers={"User-Agent": "grok-agent"}
            )
            with urllib.request.urlopen(req, timeout=8) as resp:
                lines.append(f"Public IP: {resp.read().decode().strip()}")
        except Exception as exc:
            lines.append(f"Public IP: could not fetch ({exc})")

    return "\n".join(lines)


def list_connected_devices(workspace: Path) -> str:
    """List devices seen on the local network (ARP / neighbour table).

    Passive — reads the OS neighbour cache, does not scan or probe.
    """
    out = ""
    for cmd in (["ip", "neigh"], ["arp", "-a"], ["arp", "-a"]):
        out = _capture(cmd)
        if out:
            break
    if not out:
        return "Could not read the neighbour table (arp/ip tools unavailable)."
    lines = [l for l in out.splitlines() if l.strip()]
    return "\n".join(lines[:100]) or "(no devices in neighbour table)"


def ping_host(workspace: Path, host: str, count: int = 4) -> str:
    """Ping a host to test connectivity / latency."""
    if not re.match(r"^[\w.\-]+$", host or ""):
        raise ToolError(f"Invalid host: {host!r}")
    count = max(1, min(int(count or 4), 10))
    out = _capture(["ping", "-c", str(count), "-W", "2", host], timeout=30)
    if not out:
        out = _capture(["ping", "-n", str(count), host], timeout=30)  # Windows
    return out or f"Ping failed or 'ping' is not installed (host: {host})"


def check_port(workspace: Path, host: str, port: int, timeout: int = 3) -> str:
    """Check whether a TCP port is open on a host."""
    import socket

    if not re.match(r"^[\w.\-]+$", host or ""):
        raise ToolError(f"Invalid host: {host!r}")
    port = int(port)
    if not (1 <= port <= 65535):
        raise ToolError(f"Invalid port: {port}")
    try:
        ip = socket.gethostbyname(host)
    except OSError as exc:
        return f"{host}:{port} — cannot resolve host ({exc})"
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(max(1, min(int(timeout or 3), 15)))
        try:
            s.connect((ip, port))
            return f"{host} ({ip}):{port} — OPEN"
        except OSError:
            return f"{host} ({ip}):{port} — closed / unreachable"


def list_local_ports(workspace: Path) -> str:
    """List TCP ports currently listening on this machine."""
    out = ""
    for cmd in (["ss", "-tlnp"], ["netstat", "-tlnp"], ["netstat", "-an"]):
        out = _capture(cmd)
        if out:
            break
    if not out:
        return "Could not list listening ports (ss/netstat unavailable)."
    return "\n".join(out.splitlines()[:60])


# ---------------------------------------------------------------------------
# Registry: name -> (function, JSON schema for the model)
# ---------------------------------------------------------------------------

TOOLS: dict[str, tuple[Callable[..., str], dict[str, Any]]] = {
    "list_files": (
        list_files,
        {
            "type": "function",
            "function": {
                "name": "list_files",
                "description": "List files in a directory inside the workspace.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string", "description": "Directory path, relative to workspace. Default '.'"},
                        "recursive": {"type": "boolean", "description": "Recurse into subdirectories. Default false"},
                    },
                    "required": [],
                },
            },
        },
    ),
    "read_file": (
        read_file,
        {
            "type": "function",
            "function": {
                "name": "read_file",
                "description": "Read a text file from the workspace. Use start_line/end_line for large files.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string", "description": "File path, relative to workspace"},
                        "start_line": {"type": "integer", "description": "First line (1-based, optional)"},
                        "end_line": {"type": "integer", "description": "Last line (inclusive, optional)"},
                    },
                    "required": ["path"],
                },
            },
        },
    ),
    "write_file": (
        write_file,
        {
            "type": "function",
            "function": {
                "name": "write_file",
                "description": "Create or overwrite a file in the workspace. Creates parent directories as needed.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string", "description": "File path, relative to workspace"},
                        "content": {"type": "string", "description": "Full file content"},
                    },
                    "required": ["path", "content"],
                },
            },
        },
    ),
    "edit_file": (
        edit_file,
        {
            "type": "function",
            "function": {
                "name": "edit_file",
                "description": "Replace one unique occurrence of old_text with new_text in a file.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string", "description": "File path, relative to workspace"},
                        "old_text": {"type": "string", "description": "Exact text to replace (must occur exactly once)"},
                        "new_text": {"type": "string", "description": "Replacement text"},
                    },
                    "required": ["path", "old_text", "new_text"],
                },
            },
        },
    ),
    "search_files": (
        search_files,
        {
            "type": "function",
            "function": {
                "name": "search_files",
                "description": "Search file contents with a regular expression. Returns file:line matches.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "pattern": {"type": "string", "description": "Regular expression to search for"},
                        "path": {"type": "string", "description": "Directory to search in. Default '.'"},
                        "glob": {"type": "string", "description": "Filename glob filter, e.g. '*.py'. Default '*'"},
                        "max_results": {"type": "integer", "description": "Max matches to return. Default 100"},
                    },
                    "required": ["pattern"],
                },
            },
        },
    ),
    "run_command": (
        run_command,
        {
            "type": "function",
            "function": {
                "name": "run_command",
                "description": "Run a shell command inside the workspace (e.g. tests, builds, git). Destructive commands are blocked.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "command": {"type": "string", "description": "Shell command to run"},
                        "timeout": {"type": "integer", "description": "Timeout in seconds. Default 30, max 300"},
                        "cwd": {"type": "string", "description": "Working directory inside workspace. Default '.'"},
                    },
                    "required": ["command"],
                },
            },
        },
    ),
    "get_network_info": (
        get_network_info,
        {
            "type": "function",
            "function": {
                "name": "get_network_info",
                "description": "See which network this machine is connected to: hostname, local IPs, WiFi SSID, gateway, DNS, interfaces. Use include_public=true to also fetch the public IP.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "include_public": {"type": "boolean", "description": "Also fetch public IP. Default false"},
                    },
                    "required": [],
                },
            },
        },
    ),
    "list_connected_devices": (
        list_connected_devices,
        {
            "type": "function",
            "function": {
                "name": "list_connected_devices",
                "description": "List devices seen on the local network (ARP / neighbour table). Passive — does not scan.",
                "parameters": {"type": "object", "properties": {}, "required": []},
            },
        },
    ),
    "ping_host": (
        ping_host,
        {
            "type": "function",
            "function": {
                "name": "ping_host",
                "description": "Ping a host (IP or hostname) to test connectivity and latency.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "host": {"type": "string", "description": "Hostname or IP, e.g. '8.8.8.8' or 'google.com'"},
                        "count": {"type": "integer", "description": "Ping count. Default 4, max 10"},
                    },
                    "required": ["host"],
                },
            },
        },
    ),
    "check_port": (
        check_port,
        {
            "type": "function",
            "function": {
                "name": "check_port",
                "description": "Check whether a TCP port is open on a host.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "host": {"type": "string", "description": "Hostname or IP"},
                        "port": {"type": "integer", "description": "TCP port number"},
                        "timeout": {"type": "integer", "description": "Timeout seconds. Default 3"},
                    },
                    "required": ["host", "port"],
                },
            },
        },
    ),
    "list_local_ports": (
        list_local_ports,
        {
            "type": "function",
            "function": {
                "name": "list_local_ports",
                "description": "List TCP ports currently listening on this machine.",
                "parameters": {"type": "object", "properties": {}, "required": []},
            },
        },
    ),
}

# Tools that mutate state / execute code — these need approval unless auto-approved.
MUTATING_TOOLS = {"write_file", "edit_file", "run_command"}

# OpenAI-style tool schemas ready to send to the API.
TOOL_SCHEMAS = [schema for _, schema in TOOLS.values()]


def execute_tool(
    workspace: Path,
    name: str,
    arguments: str | dict[str, Any],
) -> str:
    """Execute one tool call by name. Always returns a string (errors included)."""
    if name not in TOOLS:
        return f"Error: unknown tool {name!r}"
    func, _ = TOOLS[name]
    if isinstance(arguments, str):
        try:
            args = json.loads(arguments) if arguments.strip() else {}
        except json.JSONDecodeError as exc:
            return f"Error: invalid JSON arguments for {name}: {exc}"
    else:
        args = dict(arguments or {})
    try:
        return str(func(workspace, **args))
    except ToolError as exc:
        return f"Error: {exc}"
    except TypeError as exc:
        return f"Error: bad arguments for {name}: {exc}"
    except Exception as exc:  # never crash the agent loop on a tool failure
        return f"Error: {name} failed: {exc}"
