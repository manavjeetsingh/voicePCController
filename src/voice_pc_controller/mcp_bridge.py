"""Async bridge connecting a local Ollama model to the windows-mcp server."""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import sys
import threading
import time
from collections.abc import Callable, Mapping
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any

from voice_pc_controller.config import AppConfig
from voice_pc_controller.local_tools import (
    LOCAL_OLLAMA_TOOLS,
    execute_local_tool,
    is_local_tool,
)
from voice_pc_controller.tool_schemas import (
    enrich_tool_schema,
    normalize_tool_arguments,
    validate_tool_arguments,
)

EventCallback = Callable[[str, dict[str, Any]], None]

MAX_TOOL_OUTPUT_CHARS = 24000
_THINK_TAG_RE = re.compile(r"<think>(.*?)</think>", re.DOTALL | re.IGNORECASE)


def find_uv_executable() -> str | None:
    """Locate the `uv` executable on PATH or in standard user install directories."""
    found = shutil.which("uv")
    if found:
        return found
    exe_name = "uv.exe" if Path.home().drive else "uv"
    for candidate in (
        Path.home() / ".local" / "bin" / exe_name,
        Path.home() / ".cargo" / "bin" / exe_name,
    ):
        if candidate.is_file():
            return str(candidate)
    return None


def find_npx_executable() -> str | None:
    """Locate `npx` (for @playwright/mcp) on PATH or in standard Windows Node.js directories."""
    names = ("npx.cmd", "npx") if sys.platform == "win32" else ("npx",)
    for name in names:
        found = shutil.which(name)
        if found:
            return found

    if sys.platform == "win32":
        program_files = os.environ.get("PROGRAMFILES", r"C:\Program Files")
        program_files_x86 = os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")
        for candidate in (
            Path(program_files) / "nodejs" / "npx.cmd",
            Path(program_files_x86) / "nodejs" / "npx.cmd",
        ):
            if candidate.is_file():
                return str(candidate)
    return None


def build_playwright_mcp_server_args(config: AppConfig) -> list[str]:
    """Build the `npx` argument list to launch @playwright/mcp over stdio."""
    browser = (config.playwright_browser or "msedge").strip() or "msedge"
    return ["-y", "@playwright/mcp@latest", f"--browser={browser}"]


def filter_mcp_tools(mcp_tools: list[Any], enabled_csv: str) -> list[Any]:
    """Filter an MCP tool list by a comma-separated allowlist (blank keeps all)."""
    allow = {item.strip().lower() for item in enabled_csv.split(",") if item.strip()}
    if not allow:
        return list(mcp_tools)
    filtered: list[Any] = []
    for tool in mcp_tools:
        name = tool.get("name", "") if isinstance(tool, dict) else getattr(tool, "name", "")
        if str(name).lower() in allow:
            filtered.append(tool)
    return filtered


def build_windows_mcp_server_args(config: AppConfig) -> list[str]:
    """Build the `uv` argument list to launch windows-mcp over stdio."""
    args = [
        "--directory",
        str(Path(config.windows_mcp_dir).expanduser()),
        "run",
        "windows-mcp",
        "serve",
    ]
    tools_csv = config.enabled_tools.strip()
    if tools_csv:
        args.extend(["--tools", tools_csv])
    return args


def build_windows_mcp_server_env(base_env: Mapping[str, str] | None = None) -> dict[str, str]:
    """Build the environment for windows-mcp so host/terminal windows are not hidden."""
    env = dict(os.environ if base_env is None else base_env)
    # By default over stdio, windows-mcp hides every window owned by ancestor processes
    # (our app, PowerShell, Windows Terminal, VS Code). Disable that so Snapshot/Screenshot
    # list all desktop windows accurately.
    env.setdefault("WINDOWS_MCP_EXCLUDE_HOST_PROCESS", "0")
    return env


def shorten_thinking_text(thinking: str, max_chars: int = 120) -> str:
    """Collapse multi-line thinking text into a compact single-line preview."""
    collapsed = " ".join(thinking.split())
    if not collapsed:
        return ""
    if len(collapsed) <= max_chars:
        return collapsed
    return collapsed[: max_chars - 1].rstrip() + "…"


def split_inline_think_tags(content: str, thinking: str = "") -> tuple[str, str]:
    """Extract `<think>...</think>` tags from content if thinking wasn't provided separately."""
    if thinking.strip() or "<think>" not in content.lower():
        return content, thinking

    matches = _THINK_TAG_RE.findall(content)
    if not matches:
        return content, thinking

    extracted = "\n".join(m.strip() for m in matches if m.strip())
    cleaned = _THINK_TAG_RE.sub("", content).strip()
    return cleaned, extracted


def mcp_tools_to_ollama(mcp_tools: list[Any]) -> list[dict[str, Any]]:
    """Convert MCP Tool descriptors into enriched Ollama-friendly tool schemas."""
    converted: list[dict[str, Any]] = []
    for tool in mcp_tools:
        if isinstance(tool, dict):
            name = tool.get("name", "")
            description = tool.get("description") or ""
            schema = tool.get("inputSchema") or {"type": "object", "properties": {}}
        else:
            name = getattr(tool, "name", "")
            description = getattr(tool, "description", None) or ""
            schema = getattr(tool, "inputSchema", None) or {
                "type": "object",
                "properties": {},
            }
        if not name:
            continue
        enriched_desc, enriched_schema = enrich_tool_schema(name, description, schema)
        converted.append(
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": enriched_desc,
                    "parameters": enriched_schema,
                },
            }
        )
    return converted


def extract_eval_metrics(response: Any) -> tuple[int | None, float | None]:
    """Extract (eval_count, tokens_per_sec) from an Ollama response/final chunk."""
    if isinstance(response, dict):
        eval_count = response.get("eval_count")
        eval_duration = response.get("eval_duration")
    else:
        eval_count = getattr(response, "eval_count", None)
        eval_duration = getattr(response, "eval_duration", None)

    if (
        isinstance(eval_count, int)
        and eval_count > 0
        and isinstance(eval_duration, (int, float))
        and eval_duration > 0
    ):
        tps = eval_count / (eval_duration / 1_000_000_000.0)
        return eval_count, tps
    return (eval_count if isinstance(eval_count, int) and eval_count > 0 else None), None


def parse_tool_arguments(raw_args: Any) -> dict[str, Any]:
    """Normalize tool arguments returned by Ollama into a dict."""
    if raw_args is None:
        return {}
    if isinstance(raw_args, Mapping):
        return dict(raw_args)
    if isinstance(raw_args, str):
        text = raw_args.strip()
        if not text:
            return {}
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                return parsed
            return {"value": parsed}
        except json.JSONDecodeError:
            return {"raw": text}
    return {"value": raw_args}


def extract_mcp_result_text(result: Any, max_chars: int = MAX_TOOL_OUTPUT_CHARS) -> str:
    """Extract a readable text representation from an MCP CallToolResult."""
    content_blocks = getattr(result, "content", None)
    if content_blocks is None and isinstance(result, dict):
        content_blocks = result.get("content", [])
    if not content_blocks:
        return "(no output)"

    parts: list[str] = []
    for block in content_blocks:
        if isinstance(block, dict):
            btype = block.get("type")
            if btype == "text" or "text" in block:
                parts.append(str(block.get("text", "")))
            elif btype == "image":
                mime = block.get("mimeType", "image")
                parts.append(f"[{mime} image returned by tool]")
            else:
                parts.append(json.dumps(block, ensure_ascii=False))
        else:
            btype = getattr(block, "type", None)
            if hasattr(block, "text") and getattr(block, "text") is not None:
                parts.append(str(block.text))
            elif btype == "image":
                mime = getattr(block, "mimeType", "image")
                parts.append(f"[{mime} image returned by tool]")
            else:
                parts.append(str(block))

    combined = "\n".join(p for p in parts if p)
    if not combined:
        return "(no output)"
    if len(combined) > max_chars:
        omitted = len(combined) - max_chars
        return f"{combined[:max_chars]}\n\n...[truncated {omitted} characters]"
    return combined


def extract_ollama_model_names(response: Any) -> list[str]:
    """Extract sorted model names from an Ollama `list()` response."""
    models = getattr(response, "models", None)
    if models is None and isinstance(response, dict):
        models = response.get("models", [])
    if not models:
        return []

    names: list[str] = []
    for item in models:
        if isinstance(item, dict):
            name = item.get("model") or item.get("name")
        else:
            name = getattr(item, "model", None) or getattr(item, "name", None)
        if name:
            names.append(str(name))
    return sorted(set(names))


def _extract_message_fields(response: Any) -> tuple[str, str, list[dict[str, Any]]]:
    """Extract (content, thinking, serialized_tool_calls) from an Ollama chat chunk/response."""
    msg = getattr(response, "message", None)
    if msg is None and isinstance(response, dict):
        msg = response.get("message", {})

    if isinstance(msg, dict):
        content = str(msg.get("content") or "")
        thinking = str(msg.get("thinking") or "")
        raw_calls = msg.get("tool_calls") or []
    else:
        content = str(getattr(msg, "content", None) or "")
        thinking = str(getattr(msg, "thinking", None) or "")
        raw_calls = getattr(msg, "tool_calls", None) or []

    tool_calls: list[dict[str, Any]] = []
    for call in raw_calls:
        if isinstance(call, dict):
            fn = call.get("function") or {}
            fn_name = str(fn.get("name") or "")
            fn_args = parse_tool_arguments(fn.get("arguments"))
        else:
            fn = getattr(call, "function", None)
            fn_name = str(getattr(fn, "name", "") or "")
            fn_args = parse_tool_arguments(getattr(fn, "arguments", None))
        if fn_name:
            tool_calls.append(
                {
                    "type": "function",
                    "function": {"name": fn_name, "arguments": fn_args},
                }
            )
    return content, thinking, tool_calls


def _is_unsupported_think_error(exc: Exception) -> bool:
    """Detect whether an Ollama error indicates `think` is unsupported by the model or SDK."""
    if isinstance(exc, TypeError) and "think" in str(exc):
        return True
    msg = str(exc).lower()
    return "does not support thinking" in msg or ("think" in msg and "unsupported" in msg)


class OllamaMCPBridge:
    """Manages an MCP session to windows-mcp and an Ollama tool-calling chat loop."""

    def __init__(self, config: AppConfig, on_event: EventCallback) -> None:
        self.config = config
        self._on_event = on_event
        self._exit_stack: AsyncExitStack | None = None
        self._playwright_stack: AsyncExitStack | None = None
        self._session: Any | None = None
        self._playwright_session: Any | None = None
        self._tool_routes: dict[str, str] = {}
        self._ollama_tools: list[dict[str, Any]] = []
        self._messages: list[dict[str, Any]] = []
        self._reset_messages()

    @property
    def is_connected(self) -> bool:
        return self._session is not None

    @property
    def playwright_connected(self) -> bool:
        return self._playwright_session is not None

    @property
    def tool_count(self) -> int:
        return len(self._ollama_tools)

    def _emit(self, event_type: str, **payload: Any) -> None:
        self._on_event(event_type, payload)

    def _reset_messages(self) -> None:
        self._messages = []
        prompt = self.config.system_prompt.strip()
        if prompt:
            self._messages.append({"role": "system", "content": prompt})

    def clear_history(self) -> None:
        self._reset_messages()

    def update_config(self, config: AppConfig) -> None:
        old_prompt = self.config.system_prompt.strip()
        self.config = config
        new_prompt = config.system_prompt.strip()
        if old_prompt != new_prompt:
            if self._messages and self._messages[0].get("role") == "system":
                if new_prompt:
                    self._messages[0]["content"] = new_prompt
                else:
                    self._messages.pop(0)
            elif new_prompt:
                self._messages.insert(0, {"role": "system", "content": new_prompt})

    async def list_ollama_models(self) -> list[str]:
        try:
            import ollama
        except ImportError as exc:
            raise RuntimeError(
                "The 'ollama' Python package is not installed. Run: pip install ollama mcp"
            ) from exc

        client = ollama.AsyncClient(host=self.config.ollama_host)
        response = await client.list()
        models = extract_ollama_model_names(response)
        self._emit("models_loaded", models=models)
        return models

    async def connect(self) -> int:
        """Connect to windows-mcp over stdio or streamable-http."""
        await self.disconnect()
        self._emit("status", state="connecting", message="Connecting to windows-mcp...")

        try:
            from mcp import ClientSession, StdioServerParameters
            from mcp.client.stdio import stdio_client
        except ImportError as exc:
            msg = "The 'mcp' Python package is not installed. Run: pip install mcp ollama"
            self._emit("status", state="error", message=msg)
            self._emit("error", content=msg)
            raise RuntimeError(msg) from exc

        stack = AsyncExitStack()
        try:
            if self.config.mcp_transport == "streamable-http":
                from mcp.client.streamable_http import streamablehttp_client

                headers: dict[str, str] = {}
                if self.config.mcp_auth_key.strip():
                    headers["Authorization"] = f"Bearer {self.config.mcp_auth_key.strip()}"
                read, write, _ = await stack.enter_async_context(
                    streamablehttp_client(
                        self.config.mcp_http_url.strip(),
                        headers=headers or None,
                    )
                )
            else:
                mcp_dir = Path(self.config.windows_mcp_dir).expanduser()
                if not mcp_dir.exists():
                    raise FileNotFoundError(
                        f"windows-mcp directory not found: {mcp_dir}. "
                        "Run update_windows_mcp.ps1 (or .sh) first."
                    )
                uv_bin = find_uv_executable()
                if not uv_bin:
                    raise FileNotFoundError(
                        "'uv' was not found on PATH. Install uv to launch windows-mcp."
                    )
                server_params = StdioServerParameters(
                    command=uv_bin,
                    args=build_windows_mcp_server_args(self.config),
                    env=build_windows_mcp_server_env(),
                )
                read, write = await stack.enter_async_context(stdio_client(server_params))

            session = await stack.enter_async_context(ClientSession(read, write))
            await session.initialize()
            listed = await session.list_tools()
            win_converted = mcp_tools_to_ollama(listed.tools)
            self._exit_stack = stack
            self._session = session

            routes: dict[str, str] = {}
            all_tools: list[dict[str, Any]] = []
            seen_names: set[str] = set()

            for entry in win_converted:
                tname = entry["function"]["name"]
                seen_names.add(tname)
                routes[tname] = "windows-mcp"
                all_tools.append(entry)

            pw_tool_count = 0
            if self.config.playwright_enabled:
                pw_tools = await self._connect_playwright()
                for entry in pw_tools:
                    tname = entry["function"]["name"]
                    if tname not in seen_names:
                        seen_names.add(tname)
                        routes[tname] = "playwright"
                        all_tools.append(entry)
                        pw_tool_count += 1

            for entry in LOCAL_OLLAMA_TOOLS:
                tname = entry["function"]["name"]
                if tname not in seen_names:
                    seen_names.add(tname)
                    routes[tname] = "local"
                    all_tools.append(entry)

            self._tool_routes = routes
            self._ollama_tools = all_tools

            if pw_tool_count > 0:
                status_msg = (
                    f"Connected: windows-mcp ({len(win_converted)}) + "
                    f"Playwright ({pw_tool_count})"
                )
            else:
                status_msg = f"Connected to windows-mcp ({len(self._ollama_tools)} tools)"

            self._emit(
                "status",
                state="connected",
                message=status_msg,
                tool_count=len(self._ollama_tools),
                playwright_connected=pw_tool_count > 0,
                playwright_tool_count=pw_tool_count,
                windows_tool_count=len(win_converted),
            )
            return len(self._ollama_tools)
        except Exception as exc:
            await stack.aclose()
            self._exit_stack = None
            self._session = None
            self._ollama_tools = []
            self._tool_routes = {}
            self._emit("status", state="error", message=f"MCP connection failed: {exc}")
            self._emit("error", content=f"Failed to connect to windows-mcp: {exc}")
            raise

    async def _connect_playwright(self) -> list[dict[str, Any]]:
        """Connect to @playwright/mcp in a separate exit stack so failures never block windows-mcp."""
        npx_bin = find_npx_executable()
        if not npx_bin:
            self._emit(
                "system_message",
                content=(
                    "Playwright MCP skipped: 'npx' (Node.js) was not found on PATH. "
                    "Install Node.js LTS (https://nodejs.org) or re-run install_windows.ps1 "
                    "to enable browser clicking with Playwright MCP."
                ),
            )
            return []

        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        self._emit(
            "status",
            state="connecting",
            message=f"Connecting to Playwright MCP ({self.config.playwright_browser})...",
        )
        pw_stack = AsyncExitStack()
        try:
            server_params = StdioServerParameters(
                command=npx_bin,
                args=build_playwright_mcp_server_args(self.config),
            )
            read, write = await pw_stack.enter_async_context(stdio_client(server_params))
            pw_session = await pw_stack.enter_async_context(ClientSession(read, write))
            await pw_session.initialize()
            listed = await pw_session.list_tools()
            filtered = filter_mcp_tools(listed.tools, self.config.playwright_enabled_tools)
            converted = mcp_tools_to_ollama(filtered)
            self._playwright_stack = pw_stack
            self._playwright_session = pw_session
            return converted
        except Exception as exc:
            await pw_stack.aclose()
            self._playwright_stack = None
            self._playwright_session = None
            self._emit(
                "system_message",
                content=(
                    f"Playwright MCP could not start ({exc}). "
                    "Continuing with windows-mcp + OpenEdge."
                ),
            )
            return []

    async def disconnect(self) -> None:
        if self._playwright_stack is not None:
            try:
                await self._playwright_stack.aclose()
            except Exception:
                pass
        self._playwright_stack = None
        self._playwright_session = None
        if self._exit_stack is not None:
            try:
                await self._exit_stack.aclose()
            except Exception:
                pass
        self._exit_stack = None
        self._session = None
        self._ollama_tools = []
        self._tool_routes = {}
        self._emit("status", state="disconnected", message="Disconnected from MCP servers")

    def _schema_for_tool(self, tool_name: str) -> dict[str, Any] | None:
        for entry in self._ollama_tools:
            fn = entry.get("function") or {}
            if fn.get("name") == tool_name:
                params = fn.get("parameters")
                if isinstance(params, dict):
                    return params
        return None

    async def _call_ollama_turn(
        self,
        chat_client: Any,
        *,
        force_non_streaming: bool = False,
    ) -> tuple[str, str, list[dict[str, Any]], dict[str, Any]]:
        """Run one Ollama chat turn (streaming when supported), emitting thinking & tok/s metrics."""
        use_stream = bool(self.config.stream_responses) and not force_non_streaming
        kwargs: dict[str, Any] = {
            "model": self.config.model,
            "messages": self._messages,
            "tools": self._ollama_tools,
            "options": {"num_ctx": int(self.config.num_ctx)},
            "think": bool(self.config.thinking_enabled),
            "stream": use_stream,
        }

        async def _invoke(
            call_kwargs: dict[str, Any],
        ) -> tuple[str, str, list[dict[str, Any]], dict[str, Any]]:
            started_at = time.monotonic()
            response = await chat_client.chat(**call_kwargs)
            if hasattr(response, "__aiter__"):
                content_parts: list[str] = []
                thinking_parts: list[str] = []
                tool_calls: list[dict[str, Any]] = []
                thinking_started = False
                thinking_finalized = False
                first_token_at: float | None = None
                last_metric_emit = 0.0
                streamed_chunks = 0
                eval_count: int | None = None
                tok_per_sec: float | None = None

                async for chunk in response:
                    c_delta, t_delta, calls = _extract_message_fields(chunk)
                    now = time.monotonic()
                    if t_delta or c_delta or calls:
                        if first_token_at is None:
                            first_token_at = now
                        streamed_chunks += 1
                        if now - last_metric_emit >= 0.25 and now > first_token_at:
                            live_tps = streamed_chunks / (now - first_token_at)
                            last_metric_emit = now
                            self._emit(
                                "metrics",
                                tok_per_sec=live_tps,
                                eval_count=streamed_chunks,
                                live=True,
                            )

                    chunk_count, chunk_tps = extract_eval_metrics(chunk)
                    if chunk_count is not None:
                        eval_count = chunk_count
                    if chunk_tps is not None:
                        tok_per_sec = chunk_tps

                    if t_delta:
                        thinking_parts.append(t_delta)
                        if not thinking_started:
                            thinking_started = True
                            self._emit("thinking_start")
                        self._emit("thinking_delta", delta=t_delta)
                    if c_delta:
                        if thinking_started and not thinking_finalized:
                            thinking_finalized = True
                            full_think = "".join(thinking_parts).strip()
                            self._emit(
                                "thinking_done",
                                full=full_think,
                                short=shorten_thinking_text(full_think),
                            )
                        content_parts.append(c_delta)
                    if calls:
                        if thinking_started and not thinking_finalized:
                            thinking_finalized = True
                            full_think = "".join(thinking_parts).strip()
                            self._emit(
                                "thinking_done",
                                full=full_think,
                                short=shorten_thinking_text(full_think),
                            )
                        tool_calls.extend(calls)

                if tok_per_sec is None and streamed_chunks > 0:
                    elapsed = max(0.001, time.monotonic() - (first_token_at or started_at))
                    tok_per_sec = (eval_count or streamed_chunks) / elapsed
                if eval_count is None and streamed_chunks > 0:
                    eval_count = streamed_chunks

                metrics = {"tok_per_sec": tok_per_sec, "eval_count": eval_count}
                if tok_per_sec is not None:
                    self._emit(
                        "metrics",
                        tok_per_sec=tok_per_sec,
                        eval_count=eval_count,
                        live=False,
                    )

                full_content = "".join(content_parts)
                full_thinking = "".join(thinking_parts)
                if thinking_started and not thinking_finalized:
                    full_think = full_thinking.strip()
                    self._emit(
                        "thinking_done",
                        full=full_think,
                        short=shorten_thinking_text(full_think),
                    )
                full_content, full_thinking = split_inline_think_tags(full_content, full_thinking)
                if not thinking_started and full_thinking.strip():
                    self._emit("thinking_start")
                    self._emit("thinking_delta", delta=full_thinking.strip())
                    self._emit(
                        "thinking_done",
                        full=full_thinking.strip(),
                        short=shorten_thinking_text(full_thinking.strip()),
                    )
                return full_content, full_thinking, tool_calls, metrics

            # Non-streaming response fallback (e.g., custom/mocked clients)
            content, thinking, tool_calls = _extract_message_fields(response)
            content, thinking = split_inline_think_tags(content, thinking)
            eval_count, tok_per_sec = extract_eval_metrics(response)
            if tok_per_sec is None and eval_count:
                elapsed = max(0.001, time.monotonic() - started_at)
                tok_per_sec = eval_count / elapsed
            metrics = {"tok_per_sec": tok_per_sec, "eval_count": eval_count}
            if tok_per_sec is not None:
                self._emit(
                    "metrics",
                    tok_per_sec=tok_per_sec,
                    eval_count=eval_count,
                    live=False,
                )
            if thinking.strip():
                self._emit("thinking_start")
                self._emit("thinking_delta", delta=thinking.strip())
                self._emit(
                    "thinking_done",
                    full=thinking.strip(),
                    short=shorten_thinking_text(thinking.strip()),
                )
            return content, thinking, tool_calls, metrics

        try:
            return await _invoke(kwargs)
        except Exception as exc:
            if _is_unsupported_think_error(exc):
                fallback_kwargs = dict(kwargs)
                fallback_kwargs.pop("think", None)
                return await _invoke(fallback_kwargs)
            raise

    async def send_prompt(
        self,
        user_text: str,
        *,
        chat_client: Any | None = None,
    ) -> str:
        """Send a user prompt through Ollama and execute any requested MCP tool calls."""
        if not self._session:
            await self.connect()

        if chat_client is None:
            try:
                import ollama
            except ImportError as exc:
                raise RuntimeError(
                    "The 'ollama' Python package is not installed. Run: pip install ollama mcp"
                ) from exc
            chat_client = ollama.AsyncClient(host=self.config.ollama_host)

        self._messages.append({"role": "user", "content": user_text})
        self._emit("status", state="working", message=f"Thinking with {self.config.model}...")

        try:
            empty_arg_warned = False
            for step in range(1, max(1, self.config.max_tool_steps) + 1):
                content, thinking, tool_calls, metrics = await self._call_ollama_turn(chat_client)

                # Some Ollama models/templates drop tool arguments when stream=True.
                # If a streamed turn returns empty {} for a tool that requires arguments,
                # retry that turn once with stream=False.
                if (
                    self.config.stream_responses
                    and tool_calls
                    and any(
                        not call["function"]["arguments"]
                        and validate_tool_arguments(
                            call["function"]["name"],
                            {},
                            self._schema_for_tool(call["function"]["name"]),
                        )
                        is not None
                        for call in tool_calls
                    )
                ):
                    content, thinking, tool_calls, metrics = await self._call_ollama_turn(
                        chat_client,
                        force_non_streaming=True,
                    )

                assistant_msg: dict[str, Any] = {
                    "role": "assistant",
                    "content": content,
                }
                if tool_calls:
                    assistant_msg["tool_calls"] = tool_calls
                self._messages.append(assistant_msg)

                if not tool_calls:
                    final_text = content.strip() or "(empty response)"
                    self._emit(
                        "assistant_message",
                        content=final_text,
                        thinking=thinking.strip(),
                        tok_per_sec=metrics.get("tok_per_sec"),
                        eval_count=metrics.get("eval_count"),
                    )
                    self._emit(
                        "status",
                        state="idle",
                        message=f"Ready ({len(self._ollama_tools)} tools)",
                        tool_count=len(self._ollama_tools),
                    )
                    return final_text

                if content.strip():
                    self._emit(
                        "assistant_message",
                        content=content.strip(),
                        thinking=thinking.strip(),
                        tok_per_sec=metrics.get("tok_per_sec"),
                        eval_count=metrics.get("eval_count"),
                    )

                for call in tool_calls:
                    fn = call["function"]
                    fn_name = fn["name"]
                    raw_fn_args = fn["arguments"]
                    tool_schema = self._schema_for_tool(fn_name)
                    fn_args = normalize_tool_arguments(
                        fn_name,
                        raw_fn_args,
                        tool_schema,
                    )
                    self._emit("tool_call", name=fn_name, arguments=fn_args, step=step)

                    validation_error = validate_tool_arguments(fn_name, fn_args, tool_schema)
                    if validation_error:
                        if raw_fn_args and not fn_args:
                            self._emit(
                                "system_message",
                                content=(
                                    f"Raw arguments from '{self.config.model}' for {fn_name} "
                                    f"did not match schema: {json.dumps(raw_fn_args, ensure_ascii=False)}"
                                ),
                            )
                        elif not raw_fn_args and not empty_arg_warned:
                            empty_arg_warned = True
                            self._emit(
                                "system_message",
                                content=(
                                    f"Note: Ollama returned raw arguments {{}} from '{self.config.model}' for {fn_name}. "
                                    "This is an Ollama model/template tool-calling bug (common with granite4.2). "
                                    "Please switch to qwen3:8b, qwen2.5:7b, or llama3.1:8b."
                                ),
                            )
                        self._emit(
                            "tool_result",
                            name=fn_name,
                            output=validation_error,
                            is_error=True,
                        )
                        self._messages.append(
                            {
                                "role": "tool",
                                "tool_name": fn_name,
                                "content": validation_error,
                            }
                        )
                        continue

                    self._emit(
                        "status",
                        state="working",
                        message=f"Running {fn_name} (step {step})...",
                    )
                    try:
                        if is_local_tool(fn_name):
                            output_text = execute_local_tool(fn_name, fn_args)
                            is_error = False
                        elif (
                            self._tool_routes.get(fn_name) == "playwright"
                            and self._playwright_session is not None
                        ):
                            tool_result = await self._playwright_session.call_tool(
                                fn_name,
                                arguments=fn_args,
                            )
                            is_error = bool(getattr(tool_result, "isError", False))
                            output_text = extract_mcp_result_text(tool_result)
                        else:
                            tool_result = await self._session.call_tool(
                                fn_name,
                                arguments=fn_args,
                            )
                            is_error = bool(getattr(tool_result, "isError", False))
                            output_text = extract_mcp_result_text(tool_result)
                    except Exception as tool_exc:
                        is_error = True
                        output_text = f"Tool execution error: {tool_exc}"

                    self._emit(
                        "tool_result",
                        name=fn_name,
                        output=output_text,
                        is_error=is_error,
                    )
                    self._messages.append(
                        {
                            "role": "tool",
                            "tool_name": fn_name,
                            "content": output_text,
                        }
                    )

                self._emit(
                    "status",
                    state="working",
                    message=f"Thinking with {self.config.model}...",
                )

            limit_msg = (
                f"Stopped after reaching the maximum of {self.config.max_tool_steps} tool steps."
            )
            self._emit("system_message", content=limit_msg)
            self._emit(
                "status",
                state="idle",
                message=f"Ready ({len(self._ollama_tools)} tools)",
                tool_count=len(self._ollama_tools),
            )
            return limit_msg
        except asyncio.CancelledError:
            self._emit("system_message", content="Stopped by user.")
            self._emit(
                "status",
                state="idle",
                message=f"Stopped ({len(self._ollama_tools)} tools)",
                tool_count=len(self._ollama_tools),
            )
            raise
        except Exception as exc:
            self._emit("error", content=f"Error: {exc}")
            self._emit("status", state="error", message=f"Error: {exc}")
            raise


class AgentRuntime:
    """Runs OllamaMCPBridge inside a dedicated background asyncio thread."""

    def __init__(self, config: AppConfig, on_event: EventCallback) -> None:
        self.bridge = OllamaMCPBridge(config, on_event)
        self._loop = asyncio.new_event_loop()
        self._active_task: asyncio.Task[Any] | None = None
        self._thread = threading.Thread(
            target=self._run_loop,
            name="ollama-mcp-runtime",
            daemon=True,
        )
        self._thread.start()

    def _run_loop(self) -> None:
        asyncio.set_event_loop(self._loop)
        self._loop.run_forever()

    def _submit(self, coro: Any) -> Any:
        return asyncio.run_coroutine_threadsafe(coro, self._loop)

    def update_config(self, config: AppConfig) -> None:
        self._loop.call_soon_threadsafe(self.bridge.update_config, config)

    def clear_history(self) -> None:
        self._loop.call_soon_threadsafe(self.bridge.clear_history)

    def refresh_models(self) -> None:
        async def _task() -> None:
            try:
                await self.bridge.list_ollama_models()
            except Exception as exc:
                self.bridge._emit("system_message", content=f"Could not list Ollama models: {exc}")

        self._submit(_task())

    def connect(self) -> None:
        async def _task() -> None:
            try:
                await self.bridge.connect()
            except Exception:
                pass

        self._submit(_task())

    def disconnect(self) -> None:
        async def _task() -> None:
            await self.bridge.disconnect()

        self._submit(_task())

    def send_prompt(self, user_text: str) -> None:
        async def _runner() -> None:
            self._active_task = asyncio.current_task()
            try:
                await self.bridge.send_prompt(user_text)
            except (asyncio.CancelledError, Exception):
                pass
            finally:
                self._active_task = None

        self._submit(_runner())

    def stop_active(self) -> None:
        def _cancel() -> None:
            if self._active_task and not self._active_task.done():
                self._active_task.cancel()

        self._loop.call_soon_threadsafe(_cancel)

    def shutdown(self) -> None:
        async def _close() -> None:
            if self._active_task and not self._active_task.done():
                self._active_task.cancel()
            await self.bridge.disconnect()

        try:
            future = self._submit(_close())
            future.result(timeout=5.0)
        except Exception:
            pass
        finally:
            self._loop.call_soon_threadsafe(self._loop.stop)
            self._thread.join(timeout=2.0)
