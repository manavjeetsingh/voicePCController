"""Async bridge connecting a local Ollama model to the windows-mcp server."""

from __future__ import annotations

import asyncio
import json
import shutil
import threading
from collections.abc import Callable
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any

from voice_pc_controller.config import AppConfig

EventCallback = Callable[[str, dict[str, Any]], None]

MAX_TOOL_OUTPUT_CHARS = 24000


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


def mcp_tools_to_ollama(mcp_tools: list[Any]) -> list[dict[str, Any]]:
    """Convert MCP Tool descriptors into Ollama's OpenAI-compatible tool schema."""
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
        converted.append(
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": description,
                    "parameters": schema,
                },
            }
        )
    return converted


def parse_tool_arguments(raw_args: Any) -> dict[str, Any]:
    """Normalize tool arguments returned by Ollama into a dict."""
    if raw_args is None:
        return {}
    if isinstance(raw_args, dict):
        return raw_args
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
    """Extract (content, thinking, serialized_tool_calls) from an Ollama chat response."""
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


class OllamaMCPBridge:
    """Manages an MCP session to windows-mcp and an Ollama tool-calling chat loop."""

    def __init__(self, config: AppConfig, on_event: EventCallback) -> None:
        self.config = config
        self._on_event = on_event
        self._exit_stack: AsyncExitStack | None = None
        self._session: Any | None = None
        self._ollama_tools: list[dict[str, Any]] = []
        self._messages: list[dict[str, Any]] = []
        self._reset_messages()

    @property
    def is_connected(self) -> bool:
        return self._session is not None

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
                )
                read, write = await stack.enter_async_context(stdio_client(server_params))

            session = await stack.enter_async_context(ClientSession(read, write))
            await session.initialize()
            listed = await session.list_tools()
            self._ollama_tools = mcp_tools_to_ollama(listed.tools)
            self._exit_stack = stack
            self._session = session

            self._emit(
                "status",
                state="connected",
                message=f"Connected to windows-mcp ({len(self._ollama_tools)} tools)",
                tool_count=len(self._ollama_tools),
            )
            return len(self._ollama_tools)
        except Exception as exc:
            await stack.aclose()
            self._exit_stack = None
            self._session = None
            self._ollama_tools = []
            self._emit("status", state="error", message=f"MCP connection failed: {exc}")
            self._emit("error", content=f"Failed to connect to windows-mcp: {exc}")
            raise

    async def disconnect(self) -> None:
        if self._exit_stack is not None:
            try:
                await self._exit_stack.aclose()
            except Exception:
                pass
        self._exit_stack = None
        self._session = None
        self._ollama_tools = []
        self._emit("status", state="disconnected", message="Disconnected from windows-mcp")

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
            for step in range(1, max(1, self.config.max_tool_steps) + 1):
                response = await chat_client.chat(
                    model=self.config.model,
                    messages=self._messages,
                    tools=self._ollama_tools,
                    options={"num_ctx": int(self.config.num_ctx)},
                )
                content, thinking, tool_calls = _extract_message_fields(response)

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
                    )

                for call in tool_calls:
                    fn = call["function"]
                    fn_name = fn["name"]
                    fn_args = fn["arguments"]
                    self._emit("tool_call", name=fn_name, arguments=fn_args, step=step)
                    self._emit(
                        "status",
                        state="working",
                        message=f"Running {fn_name} (step {step})...",
                    )
                    try:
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
