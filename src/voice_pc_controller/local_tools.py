"""Built-in local helper tools exposed alongside windows-mcp to Ollama."""

from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus

EDGE_TOOL_NAME = "OpenEdge"
LIST_WINDOWS_TOOL_NAME = "ListWindows"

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
    },
    {
        "type": "function",
        "function": {
            "name": LIST_WINDOWS_TOOL_NAME,
            "description": (
                "List EVERY open top-level window on Windows (focused, background, maximized, minimized, "
                "and terminal/host windows) with title, process name, status, and screen coordinates. "
                "Use this whenever you need a complete, reliable list of all open windows. "
                'Example: {} or {"include_minimized": true}.'
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "include_minimized": {
                        "type": "boolean",
                        "description": "Include minimized windows in the list (default true).",
                    },
                },
            },
        },
    },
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


def format_windows_list(rows: list[dict[str, Any]]) -> str:
    """Format enumerated window dicts into a compact, LLM-readable list."""
    if not rows:
        return "No open windows found."
    lines = [f"Open Windows ({len(rows)}):"]
    for idx, win in enumerate(rows, start=1):
        tags: list[str] = []
        if win.get("is_foreground"):
            tags.append("FOCUSED")
        status = win.get("status", "normal")
        tags.append(status)
        if win.get("cloaked"):
            tags.append("other-desktop/suspended")
        proc = win.get("process") or "unknown"
        bounds = win.get("bounds") or ""
        bounds_part = f" {bounds}" if bounds else ""
        lines.append(
            f"{idx}. {win['title']} | {proc} (PID {win.get('pid', '?')}) | "
            f"[{', '.join(tags)}]{bounds_part}"
        )
    return "\n".join(lines)


def _win32_process_name(pid: int) -> str:
    if sys.platform != "win32" or pid <= 0:
        return ""
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        buf_len = ctypes.c_ulong(512)
        buf = ctypes.create_unicode_buffer(512)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(buf_len)):
            return Path(buf.value).name
        return ""
    finally:
        kernel32.CloseHandle(handle)


def list_all_windows(*, include_minimized: bool = True) -> str:
    """Enumerate all titled visible top-level windows directly via Win32 EnumWindows."""
    if sys.platform != "win32":
        return "ListWindows is only supported on Windows."

    from ctypes import wintypes

    user32 = ctypes.windll.user32
    dwmapi = ctypes.windll.dwmapi
    DWMWA_CLOAKED = 14
    IGNORED_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"}

    foreground = user32.GetForegroundWindow()
    rows: list[dict[str, Any]] = []
    proc_cache: dict[int, str] = {}

    EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _callback(hwnd: int, _lparam: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True

        class_buf = ctypes.create_unicode_buffer(128)
        user32.GetClassNameW(hwnd, class_buf, 128)
        if class_buf.value in IGNORED_CLASSES:
            return True

        title_buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, title_buf, length + 1)
        title = title_buf.value.strip()
        if not title:
            return True

        minimized = bool(user32.IsIconic(hwnd))
        if minimized and not include_minimized:
            return True
        maximized = bool(user32.IsZoomed(hwnd))
        status = "minimized" if minimized else ("maximized" if maximized else "normal")

        cloaked_val = ctypes.c_int(0)
        try:
            dwmapi.DwmGetWindowAttribute(
                hwnd,
                DWMWA_CLOAKED,
                ctypes.byref(cloaked_val),
                ctypes.sizeof(cloaked_val),
            )
        except Exception:
            pass

        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        pid_int = int(pid.value)
        if pid_int not in proc_cache:
            proc_cache[pid_int] = _win32_process_name(pid_int)

        bounds = ""
        if not minimized:
            rect = wintypes.RECT()
            if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                w = rect.right - rect.left
                h = rect.bottom - rect.top
                if w < 20 or h < 20:
                    return True
                bounds = f"({rect.left},{rect.top} {w}x{h})"

        rows.append(
            {
                "title": title,
                "process": proc_cache[pid_int],
                "pid": pid_int,
                "status": status,
                "is_foreground": hwnd == foreground,
                "cloaked": cloaked_val.value != 0,
                "bounds": bounds,
            }
        )
        return True

    user32.EnumWindows(EnumWindowsProc(_callback), 0)
    return format_windows_list(rows)


def is_local_tool(tool_name: str) -> bool:
    return tool_name in {EDGE_TOOL_NAME, LIST_WINDOWS_TOOL_NAME}


def execute_local_tool(tool_name: str, arguments: dict[str, Any]) -> str:
    if tool_name == EDGE_TOOL_NAME:
        return open_edge(
            url=arguments.get("url"),
            query=arguments.get("query"),
            inprivate=bool(arguments.get("inprivate", False)),
            new_window=bool(arguments.get("new_window", False)),
        )
    if tool_name == LIST_WINDOWS_TOOL_NAME:
        return list_all_windows(
            include_minimized=bool(arguments.get("include_minimized", True)),
        )
    raise ValueError(f"Unknown local tool: {tool_name}")
