"""Built-in local helper tools exposed alongside windows-mcp to Ollama."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus

EDGE_TOOL_NAME = "OpenEdge"

LOCAL_OLLAMA_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": EDGE_TOOL_NAME,
            "description": (
                "Open Microsoft Edge browser and optionally navigate directly to a website URL or web search. "
                "Use this tool FIRST whenever the user asks to open Edge, open a website, go to a URL, or search the web. "
                'Examples: open Edge -> {}; open website -> {"url": "https://www.youtube.com"}; '
                'open domain -> {"url": "github.com"}; web search -> {"query": "weather today"}.'
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {
                        "type": "string",
                        "description": "Website URL or domain to open in Microsoft Edge (e.g. 'https://www.youtube.com' or 'google.com'). Omit to just open Edge.",
                    },
                    "query": {
                        "type": "string",
                        "description": "Optional search query to search in Edge when no specific URL is given (e.g. 'python docs').",
                    },
                    "inprivate": {
                        "type": "boolean",
                        "description": "Set true to open in an InPrivate window (default false).",
                    },
                    "new_window": {
                        "type": "boolean",
                        "description": "Set true to force a new browser window (default false).",
                    },
                },
            },
        },
    }
]


def normalize_web_url(url: str | None = None, query: str | None = None) -> str | None:
    """Normalize a website URL/domain or build a search URL from a query."""
    cleaned_url = (url or "").strip()
    if cleaned_url:
        lower = cleaned_url.lower()
        if lower.startswith(("http://", "https://", "edge://", "about:")):
            return cleaned_url
        if "://" in cleaned_url:
            raise ValueError(
                f"Unsupported URL scheme in '{cleaned_url}'. Use http://, https://, or a domain name."
            )
        if " " in cleaned_url and "." not in cleaned_url:
            # Model put a plain search phrase into url -> treat it as a web search
            return f"https://www.google.com/search?q={quote_plus(cleaned_url)}"
        return f"https://{cleaned_url}"

    cleaned_query = (query or "").strip()
    if cleaned_query:
        return f"https://www.google.com/search?q={quote_plus(cleaned_query)}"
    return None


def find_edge_executable() -> str | None:
    """Locate the Microsoft Edge executable on Windows (or macOS if installed)."""
    for name in ("msedge", "msedge.exe", "microsoft-edge"):
        found = shutil.which(name)
        if found:
            return found

    if sys.platform == "win32":
        program_files_x86 = os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")
        program_files = os.environ.get("PROGRAMFILES", r"C:\Program Files")
        local_app_data = os.environ.get("LOCALAPPDATA", "")
        candidates = [
            Path(program_files_x86) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
            Path(program_files) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        ]
        if local_app_data:
            candidates.append(
                Path(local_app_data) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
            )
        for candidate in candidates:
            if candidate.is_file():
                return str(candidate)
    elif sys.platform == "darwin":
        mac_edge = Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge")
        if mac_edge.is_file():
            return str(mac_edge)
    return None


def build_edge_launch_command(
    *,
    edge_executable: str | None,
    target_url: str | None = None,
    inprivate: bool = False,
    new_window: bool = False,
    platform: str | None = None,
) -> list[str]:
    """Build the argv list to launch Microsoft Edge."""
    plat = platform or sys.platform
    flags: list[str] = []
    if inprivate:
        flags.append("--inprivate")
    if new_window:
        flags.append("--new-window")

    if edge_executable:
        cmd = [edge_executable, *flags]
        if target_url:
            cmd.append(target_url)
        return cmd

    if plat == "win32":
        # Windows `start` resolves registered App Paths like `msedge` even when not on PATH.
        cmd = ["cmd", "/c", "start", "", "msedge", *flags]
        if target_url:
            cmd.append(target_url)
        return cmd

    raise FileNotFoundError(
        "Microsoft Edge was not found on this machine. Install Microsoft Edge to use OpenEdge."
    )


def open_edge(
    *,
    url: str | None = None,
    query: str | None = None,
    inprivate: bool = False,
    new_window: bool = False,
    launcher: Any | None = None,
) -> str:
    """Launch Microsoft Edge, optionally opening a URL or web search."""
    target_url = normalize_web_url(url=url, query=query)
    edge_exe = find_edge_executable()
    cmd = build_edge_launch_command(
        edge_executable=edge_exe,
        target_url=target_url,
        inprivate=bool(inprivate),
        new_window=bool(new_window),
    )

    if launcher is not None:
        launcher(cmd)
    else:
        subprocess.Popen(
            cmd,
            shell=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
        )

    if target_url:
        return f"Opened Microsoft Edge at {target_url}."
    return "Opened Microsoft Edge."


def is_local_tool(tool_name: str) -> bool:
    return tool_name == EDGE_TOOL_NAME


def execute_local_tool(tool_name: str, arguments: dict[str, Any]) -> str:
    if tool_name == EDGE_TOOL_NAME:
        return open_edge(
            url=arguments.get("url"),
            query=arguments.get("query"),
            inprivate=bool(arguments.get("inprivate", False)),
            new_window=bool(arguments.get("new_window", False)),
        )
    raise ValueError(f"Unknown local tool: {tool_name}")
