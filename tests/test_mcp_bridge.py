"""Unit tests for config and Ollama <-> windows-mcp bridge logic."""

from __future__ import annotations

import asyncio
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from voice_pc_controller.config import AppConfig
from voice_pc_controller.local_tools import (
    LOCAL_OLLAMA_TOOLS,
    build_edge_launch_command,
    format_windows_list,
    normalize_web_url,
    open_edge,
)
from voice_pc_controller.mcp_bridge import (
    OllamaMCPBridge,
    build_playwright_mcp_server_args,
    build_windows_mcp_server_args,
    build_windows_mcp_server_env,
    extract_eval_metrics,
    extract_mcp_result_text,
    extract_ollama_model_names,
    filter_mcp_tools,
    mcp_tools_to_ollama,
    parse_tool_arguments,
    shorten_thinking_text,
    split_inline_think_tags,
)
from voice_pc_controller.tool_schemas import (
    enrich_tool_schema,
    normalize_tool_arguments,
    simplify_property_schema,
    validate_tool_arguments,
)
from voice_pc_controller.tts import (
    SpeechEngine,
    build_tts_command,
    clean_text_for_speech,
)
from voice_pc_controller.voice_input import (
    UtteranceSegmenter,
    clean_transcript,
    compute_rms,
)


class _FakeMCPSession:
    def __init__(self, responses: dict[str, object]) -> None:
        self._responses = responses
        self.calls: list[tuple[str, dict]] = []

    async def call_tool(self, name: str, arguments: dict | None = None):
        self.calls.append((name, arguments or {}))
        outcome = self._responses[name]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class _FakeOllamaClient:
    def __init__(self, replies: list[dict]) -> None:
        self._replies = list(replies)
        self.requests: list[dict] = []

    async def chat(self, **kwargs):
        self.requests.append(kwargs)
        return self._replies.pop(0)


class ConfigTests(unittest.TestCase):
    def test_save_and_load_roundtrip(self) -> None:
        with TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            original = AppConfig(
                ollama_host="http://127.0.0.1:11434",
                model="qwen3:8b",
                num_ctx=32768,
                auto_minimize_on_run=True,
                overlay_x=120,
                overlay_y=340,
            )
            original.save(cfg_path)
            loaded = AppConfig.load(cfg_path)
            self.assertEqual(loaded.model, "qwen3:8b")
            self.assertEqual(loaded.num_ctx, 32768)
            self.assertTrue(loaded.auto_minimize_on_run)
            self.assertEqual(loaded.overlay_x, 120)
            self.assertEqual(loaded.overlay_y, 340)


class BridgeHelperTests(unittest.TestCase):
    def test_build_windows_mcp_server_args_with_and_without_tools(self) -> None:
        cfg = AppConfig(windows_mcp_dir="/tmp/windows-mcp", enabled_tools="App,Click")
        self.assertEqual(
            build_windows_mcp_server_args(cfg),
            ["--directory", "/tmp/windows-mcp", "run", "windows-mcp", "serve", "--tools", "App,Click"],
        )

        cfg_all = AppConfig(windows_mcp_dir="/tmp/windows-mcp", enabled_tools="   ")
        self.assertEqual(
            build_windows_mcp_server_args(cfg_all),
            ["--directory", "/tmp/windows-mcp", "run", "windows-mcp", "serve"],
        )

    def test_mcp_tools_to_ollama(self) -> None:
        tools = [
            SimpleNamespace(
                name="App",
                description="Launch or switch apps",
                inputSchema={"type": "object", "properties": {"name": {"type": "string"}}},
            ),
            {"name": "CustomTool", "description": "Custom desc", "inputSchema": None},
        ]
        converted = mcp_tools_to_ollama(tools)
        self.assertEqual(len(converted), 2)
        self.assertEqual(converted[0]["function"]["name"], "App")
        self.assertIn("Examples:", converted[0]["function"]["description"])
        self.assertEqual(converted[1]["function"]["description"], "Custom desc")
        self.assertEqual(converted[1]["function"]["parameters"], {"type": "object", "properties": {}})

    def test_parse_tool_arguments(self) -> None:
        self.assertEqual(parse_tool_arguments({"x": 10}), {"x": 10})
        self.assertEqual(parse_tool_arguments('{"name": "notepad"}'), {"name": "notepad"})
        self.assertEqual(parse_tool_arguments(""), {})
        self.assertEqual(parse_tool_arguments(None), {})
        self.assertEqual(parse_tool_arguments("not-json"), {"raw": "not-json"})

    def test_extract_mcp_result_text_and_truncation(self) -> None:
        result = SimpleNamespace(
            content=[
                SimpleNamespace(type="text", text="Opened Notepad"),
                SimpleNamespace(type="image", mimeType="image/png"),
            ]
        )
        text = extract_mcp_result_text(result)
        self.assertIn("Opened Notepad", text)
        self.assertIn("[image/png image returned by tool]", text)

        long_res = SimpleNamespace(content=[SimpleNamespace(type="text", text="a" * 100)])
        truncated = extract_mcp_result_text(long_res, max_chars=20)
        self.assertTrue(truncated.startswith("a" * 20))
        self.assertIn("truncated 80 characters", truncated)

    def test_extract_ollama_model_names(self) -> None:
        resp_obj = SimpleNamespace(
            models=[
                SimpleNamespace(model="qwen3:8b"),
                SimpleNamespace(model="llama3.1:8b"),
            ]
        )
        self.assertEqual(extract_ollama_model_names(resp_obj), ["llama3.1:8b", "qwen3:8b"])
        resp_dict = {"models": [{"name": "mistral:7b"}, {"model": "qwen2.5:7b"}]}
        self.assertEqual(extract_ollama_model_names(resp_dict), ["mistral:7b", "qwen2.5:7b"])


class BridgeLoopTests(unittest.IsolatedAsyncioTestCase):
    async def test_multi_step_tool_call_and_final_answer(self) -> None:
        events: list[tuple[str, dict]] = []
        cfg = AppConfig(model="qwen3:8b", max_tool_steps=5)
        bridge = OllamaMCPBridge(cfg, lambda kind, payload: events.append((kind, payload)))

        fake_session = _FakeMCPSession(
            {
                "App": SimpleNamespace(
                    isError=False,
                    content=[SimpleNamespace(type="text", text="Launched Notepad")],
                )
            }
        )
        bridge._session = fake_session
        bridge._ollama_tools = mcp_tools_to_ollama(
            [{"name": "App", "description": "Launch app", "inputSchema": {"type": "object"}}]
        )

        fake_ollama = _FakeOllamaClient(
            [
                {
                    "message": {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [
                            {"function": {"name": "App", "arguments": '{"name": "notepad"}'}}
                        ],
                    }
                },
                {
                    "message": {
                        "role": "assistant",
                        "content": "Notepad is now open.",
                    }
                },
            ]
        )

        answer = await bridge.send_prompt("Open Notepad", chat_client=fake_ollama)
        self.assertEqual(answer, "Notepad is now open.")
        self.assertEqual(fake_session.calls, [("App", {"mode": "launch", "name": "notepad"})])
        event_kinds = [kind for kind, _ in events]
        self.assertIn("tool_call", event_kinds)
        self.assertIn("tool_result", event_kinds)
        self.assertIn("assistant_message", event_kinds)

    async def test_tool_exception_is_returned_to_model(self) -> None:
        events: list[tuple[str, dict]] = []
        bridge = OllamaMCPBridge(
            AppConfig(model="qwen3:8b"),
            lambda kind, payload: events.append((kind, payload)),
        )
        bridge._session = _FakeMCPSession({"Click": RuntimeError("element missing")})
        bridge._ollama_tools = []

        fake_ollama = _FakeOllamaClient(
            [
                {
                    "message": {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [{"function": {"name": "Click", "arguments": {"loc": [1, 2]}}}],
                    }
                },
                {
                    "message": {
                        "role": "assistant",
                        "content": "I could not click that element.",
                    }
                },
            ]
        )

        answer = await bridge.send_prompt("Click button", chat_client=fake_ollama)
        self.assertEqual(answer, "I could not click that element.")
        tool_results = [p for kind, p in events if kind == "tool_result"]
        self.assertEqual(len(tool_results), 1)
        self.assertTrue(tool_results[0]["is_error"])
        self.assertIn("element missing", tool_results[0]["output"])

    async def test_max_tool_steps_guard(self) -> None:
        events: list[tuple[str, dict]] = []
        bridge = OllamaMCPBridge(
            AppConfig(model="qwen3:8b", max_tool_steps=1),
            lambda kind, payload: events.append((kind, payload)),
        )
        bridge._session = _FakeMCPSession(
            {"App": SimpleNamespace(isError=False, content=[SimpleNamespace(type="text", text="ok")])}
        )
        fake_ollama = _FakeOllamaClient(
            [
                {
                    "message": {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [
                            {"function": {"name": "App", "arguments": {"mode": "launch", "name": "Notepad"}}}
                        ],
                    }
                }
            ]
        )

        result = await bridge.send_prompt("Loop forever", chat_client=fake_ollama)
        self.assertIn("maximum of 1 tool steps", result)

    async def test_streaming_thinking_emits_deltas_then_shortens_before_final_response(self) -> None:
        events: list[tuple[str, dict]] = []
        bridge = OllamaMCPBridge(
            AppConfig(model="qwen3:8b", thinking_enabled=True),
            lambda kind, payload: events.append((kind, payload)),
        )
        bridge._session = _FakeMCPSession({})

        class _StreamingOllamaClient:
            def __init__(self) -> None:
                self.requests: list[dict] = []

            async def chat(self, **kwargs):
                self.requests.append(kwargs)

                async def _gen():
                    yield {"message": {"role": "assistant", "thinking": "Step one: check "}}
                    yield {"message": {"role": "assistant", "thinking": "the desktop.\nStep two: answer clearly."}}
                    yield {"message": {"role": "assistant", "content": "All "}}
                    yield {"message": {"role": "assistant", "content": "done!"}}

                return _gen()

        client = _StreamingOllamaClient()
        answer = await bridge.send_prompt("Say hi", chat_client=client)
        self.assertEqual(answer, "All done!")
        self.assertTrue(client.requests[0]["think"])

        kinds = [k for k, _ in events]
        self.assertIn("thinking_start", kinds)
        self.assertIn("thinking_delta", kinds)
        self.assertIn("thinking_done", kinds)
        self.assertLess(kinds.index("thinking_done"), kinds.index("assistant_message"))

        done_payload = next(p for k, p in events if k == "thinking_done")
        self.assertIn("Step one", done_payload["full"])
        self.assertNotIn("\n", done_payload["short"])

    async def test_thinking_disabled_passes_think_false_and_falls_back_if_unsupported(self) -> None:
        events: list[tuple[str, dict]] = []
        bridge = OllamaMCPBridge(
            AppConfig(model="llama3.1:8b", thinking_enabled=False),
            lambda kind, payload: events.append((kind, payload)),
        )
        bridge._session = _FakeMCPSession({})

        class _UnsupportedThinkClient:
            def __init__(self) -> None:
                self.calls: list[dict] = []

            async def chat(self, **kwargs):
                self.calls.append(dict(kwargs))
                if "think" in kwargs:
                    raise RuntimeError("llama3.1:8b does not support thinking")
                return {"message": {"role": "assistant", "content": "Hello!"}}

        client = _UnsupportedThinkClient()
        answer = await bridge.send_prompt("Hi", chat_client=client)
        self.assertEqual(answer, "Hello!")
        self.assertFalse(client.calls[0]["think"])
        self.assertNotIn("think", client.calls[1])

    def test_shorten_thinking_and_inline_think_tags(self) -> None:
        short = shorten_thinking_text("Line 1\n\n   Line 2   " + ("x" * 200), max_chars=40)
        self.assertLessEqual(len(short), 40)
        self.assertTrue(short.endswith("…"))
        self.assertNotIn("\n", short)

        cleaned, thinking = split_inline_think_tags("<think>Plan A\nPlan B</think>\nFinal answer")
        self.assertEqual(cleaned, "Final answer")
        self.assertEqual(thinking, "Plan A\nPlan B")

    def test_extract_eval_metrics(self) -> None:
        count, tps = extract_eval_metrics({"eval_count": 100, "eval_duration": 2_000_000_000})
        self.assertEqual(count, 100)
        self.assertAlmostEqual(tps, 50.0, places=3)

        count2, tps2 = extract_eval_metrics(SimpleNamespace(eval_count=60, eval_duration=1_500_000_000))
        self.assertEqual(count2, 60)
        self.assertAlmostEqual(tps2, 40.0, places=3)

    def test_schema_simplification_and_enrichment(self) -> None:
        simplified = simplify_property_schema(
            {
                "anyOf": [
                    {"type": "array", "items": {"type": "integer"}},
                    {"type": "string"},
                    {"type": "null"},
                ],
                "default": None,
                "title": "Loc",
            }
        )
        self.assertEqual(simplified["type"], "array")
        self.assertEqual(simplified["items"], {"type": "integer"})
        self.assertNotIn("anyOf", simplified)

        desc, schema = enrich_tool_schema(
            "WaitFor",
            "short",
            {
                "type": "object",
                "properties": {
                    "condition": {"type": "string"},
                    "use_dom": {"anyOf": [{"type": "boolean"}, {"type": "string"}]},
                },
            },
        )
        self.assertIn("window_exists", desc)
        self.assertIn("enum", schema["properties"]["condition"])
        self.assertEqual(schema["properties"]["use_dom"]["type"], "boolean")

    def test_normalize_tool_arguments_repairs_common_llm_mistakes(self) -> None:
        _, click_schema = enrich_tool_schema(
            "Click",
            "",
            {
                "type": "object",
                "properties": {
                    "loc": {"anyOf": [{"type": "array", "items": {"type": "integer"}}, {"type": "null"}]},
                    "label": {"anyOf": [{"type": "integer"}, {"type": "null"}]},
                    "clicks": {"type": "integer"},
                },
            },
        )
        fixed_xy = normalize_tool_arguments(
            "Click", {"x": "120", "y": 340, "clicks": "2", "label": None, "bogus": 1}, click_schema
        )
        self.assertEqual(fixed_xy, {"loc": [120, 340], "clicks": 2})

        fixed_label = normalize_tool_arguments("Click", {"element_id": "7"}, click_schema)
        self.assertEqual(fixed_label, {"label": 7})

        fixed_hash_label = normalize_tool_arguments("Click", {"target": "[#5]"}, click_schema)
        self.assertEqual(fixed_hash_label, {"label": 5})

        fixed_wrapped = normalize_tool_arguments(
            "Click", {"arguments": {"label": "#5"}}, click_schema
        )
        self.assertEqual(fixed_wrapped, {"label": 5})

        _, app_schema = enrich_tool_schema(
            "App",
            "",
            {
                "type": "object",
                "properties": {
                    "mode": {"type": "string"},
                    "name": {"anyOf": [{"type": "string"}, {"type": "null"}]},
                    "executable": {"anyOf": [{"type": "string"}, {"type": "null"}]},
                },
            },
        )
        fixed_app = normalize_tool_arguments(
            "App",
            {"action": "launch", "app_name": "Notepad", "executable": "ignored.exe"},
            app_schema,
        )
        self.assertEqual(fixed_app, {"mode": "launch", "name": "Notepad"})

        _, sc_schema = enrich_tool_schema(
            "Shortcut",
            "",
            {"type": "object", "properties": {"shortcut": {"type": "string"}}},
        )
        self.assertEqual(
            normalize_tool_arguments("Shortcut", {"keys": ["ctrl", "s"]}, sc_schema),
            {"shortcut": "ctrl+s"},
        )

    async def test_bridge_normalizes_args_and_emits_tps_metrics(self) -> None:
        events: list[tuple[str, dict]] = []
        bridge = OllamaMCPBridge(
            AppConfig(model="qwen3:8b"),
            lambda kind, payload: events.append((kind, payload)),
        )
        fake_session = _FakeMCPSession(
            {"App": SimpleNamespace(isError=False, content=[SimpleNamespace(type="text", text="OK")])}
        )
        bridge._session = fake_session
        bridge._ollama_tools = mcp_tools_to_ollama(
            [
                {
                    "name": "App",
                    "description": "App",
                    "inputSchema": {
                        "type": "object",
                        "properties": {
                            "mode": {"type": "string"},
                            "name": {"anyOf": [{"type": "string"}, {"type": "null"}]},
                        },
                    },
                }
            ]
        )
        fake_ollama = _FakeOllamaClient(
            [
                {
                    "message": {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [
                            {"function": {"name": "App", "arguments": {"app_name": "Notepad"}}}
                        ],
                    },
                    "eval_count": 40,
                    "eval_duration": 1_000_000_000,
                },
                {
                    "message": {"role": "assistant", "content": "Opened Notepad."},
                    "eval_count": 50,
                    "eval_duration": 1_000_000_000,
                },
            ]
        )

        answer = await bridge.send_prompt("Open Notepad", chat_client=fake_ollama)
        self.assertEqual(answer, "Opened Notepad.")
        self.assertEqual(fake_session.calls, [("App", {"mode": "launch", "name": "Notepad"})])
        metric_events = [p for k, p in events if k == "metrics"]
        self.assertTrue(any(abs(p["tok_per_sec"] - 50.0) < 0.01 for p in metric_events))

    async def test_stream_empty_args_retries_non_streaming_and_validates(self) -> None:
        events: list[tuple[str, dict]] = []
        bridge = OllamaMCPBridge(
            AppConfig(model="granite4.2:8b", stream_responses=True),
            lambda kind, payload: events.append((kind, payload)),
        )
        fake_session = _FakeMCPSession(
            {"PowerShell": SimpleNamespace(isError=False, content=[SimpleNamespace(type="text", text="OK")])}
        )
        bridge._session = fake_session
        bridge._ollama_tools = mcp_tools_to_ollama(
            [
                {
                    "name": "PowerShell",
                    "description": "PowerShell",
                    "inputSchema": {
                        "type": "object",
                        "properties": {"command": {"type": "string"}},
                        "required": ["command"],
                    },
                }
            ]
        )

        class _RetryClient:
            def __init__(self) -> None:
                self.stream_flags: list[bool] = []
                self._turn = 0

            async def chat(self, **kwargs):
                self.stream_flags.append(bool(kwargs.get("stream")))
                self._turn += 1
                if self._turn == 1:
                    # First streamed attempt drops arguments -> {}
                    return {
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [{"function": {"name": "PowerShell", "arguments": {}}}],
                        }
                    }
                if self._turn == 2:
                    # Automatic retry with stream=False returns populated arguments
                    return {
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {"function": {"name": "PowerShell", "arguments": {"command": "Get-Date"}}}
                            ],
                        }
                    }
                return {"message": {"role": "assistant", "content": "Done."}}

        client = _RetryClient()
        answer = await bridge.send_prompt("Check date", chat_client=client)
        self.assertEqual(answer, "Done.")
        self.assertEqual(client.stream_flags[:2], [True, False])
        self.assertEqual(fake_session.calls, [("PowerShell", {"command": "Get-Date"})])

    def test_validate_tool_arguments_catches_empty_app(self) -> None:
        err = validate_tool_arguments("App", {})
        self.assertIsNotNone(err)
        self.assertIn("Notepad", err or "")
        self.assertIsNone(validate_tool_arguments("App", {"mode": "launch", "name": "Notepad"}))

    def test_open_edge_url_normalization_and_command_building(self) -> None:
        self.assertEqual(normalize_web_url(url="youtube.com"), "https://youtube.com")
        self.assertEqual(
            normalize_web_url(url="https://github.com/cursortouch/windows-mcp"),
            "https://github.com/cursortouch/windows-mcp",
        )
        self.assertEqual(
            normalize_web_url(query="weather today"),
            "https://www.google.com/search?q=weather+today",
        )
        self.assertEqual(
            normalize_web_url(url="weather today"),
            "https://www.google.com/search?q=weather+today",
        )
        self.assertIsNone(normalize_web_url())
        with self.assertRaises(ValueError):
            normalize_web_url(url="ftp://example.com")

        cmd = build_edge_launch_command(
            edge_executable=r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            target_url="https://youtube.com",
            inprivate=True,
            new_window=True,
            platform="win32",
        )
        self.assertEqual(
            cmd,
            [
                r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                "--inprivate",
                "--new-window",
                "https://youtube.com",
            ],
        )

        fallback_cmd = build_edge_launch_command(
            edge_executable=None,
            target_url="https://google.com",
            platform="win32",
        )
        self.assertEqual(fallback_cmd, ["cmd", "/c", "start", "", "msedge", "https://google.com"])

    def test_open_edge_argument_aliases(self) -> None:
        edge_schema = LOCAL_OLLAMA_TOOLS[0]["function"]["parameters"]
        normalized = normalize_tool_arguments(
            "OpenEdge",
            {"website": "youtube.com", "incognito": "true", "extra": "ignored"},
            edge_schema,
        )
        self.assertEqual(normalized, {"url": "youtube.com", "inprivate": True})

    def test_open_edge_invokes_launcher(self) -> None:
        launched: list[list[str]] = []
        import voice_pc_controller.local_tools as lt

        orig_find = lt.find_edge_executable
        try:
            lt.find_edge_executable = lambda: "/fake/msedge"
            msg = open_edge(url="example.com", launcher=launched.append)
        finally:
            lt.find_edge_executable = orig_find

        self.assertEqual(msg, "Opened Microsoft Edge at https://example.com.")
        self.assertEqual(launched, [["/fake/msedge", "https://example.com"]])

    def test_windows_mcp_env_includes_host_windows_and_list_windows_formatter(self) -> None:
        env = build_windows_mcp_server_env({})
        self.assertEqual(env["WINDOWS_MCP_EXCLUDE_HOST_PROCESS"], "0")

        preserved = build_windows_mcp_server_env({"WINDOWS_MCP_EXCLUDE_HOST_PROCESS": "1"})
        self.assertEqual(preserved["WINDOWS_MCP_EXCLUDE_HOST_PROCESS"], "1")

        formatted = format_windows_list(
            [
                {
                    "title": "YouTube - Microsoft Edge",
                    "process": "msedge.exe",
                    "pid": 1234,
                    "status": "maximized",
                    "is_foreground": True,
                    "cloaked": False,
                    "bounds": "(0,0 1920x1080)",
                },
                {
                    "title": "Notepad",
                    "process": "Notepad.exe",
                    "pid": 5678,
                    "status": "minimized",
                    "is_foreground": False,
                    "cloaked": False,
                    "bounds": "",
                },
            ]
        )
        self.assertIn("Open Windows (2):", formatted)
        self.assertIn("YouTube - Microsoft Edge | msedge.exe (PID 1234) | [FOCUSED, maximized]", formatted)
        self.assertIn("Notepad | Notepad.exe (PID 5678) | [minimized]", formatted)

    def test_playwright_args_filtering_and_routing(self) -> None:
        cfg = AppConfig(playwright_browser="msedge")
        self.assertEqual(
            build_playwright_mcp_server_args(cfg),
            ["-y", "@playwright/mcp@latest", "--browser=msedge"],
        )

        raw_tools = [
            SimpleNamespace(name="browser_navigate"),
            SimpleNamespace(name="browser_click"),
            SimpleNamespace(name="browser_console_messages"),
        ]
        filtered = filter_mcp_tools(raw_tools, "browser_navigate, browser_click")
        self.assertEqual([t.name for t in filtered], ["browser_navigate", "browser_click"])
        self.assertEqual(len(filter_mcp_tools(raw_tools, "")), 3)

        # Playwright tool argument normalization (bare domain + aliases)
        nav_schema = {
            "type": "object",
            "properties": {"url": {"type": "string"}},
            "required": ["url"],
        }
        self.assertEqual(
            normalize_tool_arguments("browser_navigate", {"website": "youtube.com"}, nav_schema),
            {"url": "https://youtube.com"},
        )

        # Click accepts either loc or label even though schema marks label required
        _, click_schema = enrich_tool_schema(
            "Click",
            "",
            {
                "type": "object",
                "properties": {
                    "label": {"anyOf": [{"type": "integer"}, {"type": "null"}]},
                    "loc": {"anyOf": [{"type": "array", "items": {"type": "integer"}}, {"type": "null"}]},
                },
            },
        )
        self.assertEqual(click_schema.get("required"), ["label"])
        self.assertIsNone(validate_tool_arguments("Click", {"loc": [100, 200]}, click_schema))
        self.assertIsNone(validate_tool_arguments("Click", {"label": 5}, click_schema))
        self.assertIsNotNone(validate_tool_arguments("Click", {}, click_schema))

    async def test_bridge_routes_playwright_calls_to_playwright_session(self) -> None:
        events: list[tuple[str, dict]] = []
        bridge = OllamaMCPBridge(
            AppConfig(model="qwen3:8b"),
            lambda kind, payload: events.append((kind, payload)),
        )
        win_session = _FakeMCPSession({})
        pw_session = _FakeMCPSession(
            {
                "browser_navigate": SimpleNamespace(
                    isError=False,
                    content=[SimpleNamespace(type="text", text="Navigated to https://youtube.com")],
                )
            }
        )
        bridge._session = win_session
        bridge._playwright_session = pw_session
        bridge._tool_routes = {"browser_navigate": "playwright"}
        bridge._ollama_tools = mcp_tools_to_ollama(
            [
                {
                    "name": "browser_navigate",
                    "description": "Navigate to URL",
                    "inputSchema": {
                        "type": "object",
                        "properties": {"url": {"type": "string"}},
                        "required": ["url"],
                    },
                }
            ]
        )
        fake_ollama = _FakeOllamaClient(
            [
                {
                    "message": {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [
                            {"function": {"name": "browser_navigate", "arguments": {"url": "youtube.com"}}}
                        ],
                    }
                },
                {"message": {"role": "assistant", "content": "Opened YouTube in Edge."}},
            ]
        )

        answer = await bridge.send_prompt("Open YouTube", chat_client=fake_ollama)
        self.assertEqual(answer, "Opened YouTube in Edge.")
        self.assertEqual(pw_session.calls, [("browser_navigate", {"url": "https://youtube.com"})])
        self.assertEqual(win_session.calls, [])


class TTSTests(unittest.TestCase):
    def test_clean_text_for_speech_strips_markdown_and_code(self) -> None:
        raw = "**Done!** Opened [YouTube](https://youtube.com) with `OpenEdge`.\n```python\nprint(1)\n```"
        cleaned = clean_text_for_speech(raw)
        self.assertEqual(cleaned, "Done! Opened YouTube with OpenEdge.")

    def test_build_tts_command_windows(self) -> None:
        built = build_tts_command(rate=2, platform="win32")
        self.assertIsNotNone(built)
        argv, uses_stdin = built
        self.assertTrue(uses_stdin)
        self.assertEqual(argv[0], "powershell.exe")
        self.assertIn("System.Speech", argv[-1])
        self.assertIn("$s.Rate = 2", argv[-1])

    def test_speech_engine_speaks_when_enabled_and_skips_when_disabled(self) -> None:
        import threading

        spoken: list[tuple[str, int]] = []
        flag = threading.Event()

        def _fake_speaker(text: str, rate: int) -> None:
            spoken.append((text, rate))
            flag.set()

        engine = SpeechEngine(enabled=True, rate=3, speaker_fn=_fake_speaker)
        try:
            engine.speak("**Hello** world")
            self.assertTrue(flag.wait(timeout=2.0))
            self.assertEqual(spoken, [("Hello world", 3)])

            engine.set_enabled(False)
            engine.speak("Should not be spoken")
            engine.shutdown()
            self.assertEqual(len(spoken), 1)
        finally:
            engine.shutdown()


class VoiceInputTests(unittest.TestCase):
    def test_compute_rms_and_clean_transcript(self) -> None:
        self.assertEqual(compute_rms([]), 0.0)
        self.assertAlmostEqual(compute_rms([0.5, -0.5, 0.5, -0.5]), 0.5, places=5)
        self.assertEqual(clean_transcript("  [BLANK_AUDIO]  "), "")
        self.assertEqual(clean_transcript("..."), "")
        self.assertEqual(clean_transcript("  Open  YouTube (pause) please "), "Open YouTube please")

    def test_utterance_segmenter_captures_speech_with_preroll_and_ignores_short_clicks(self) -> None:
        seg = UtteranceSegmenter(
            frame_seconds=0.1,
            threshold=0.05,
            silence_seconds=0.3,
            min_speech_seconds=0.2,
            pre_roll_seconds=0.2,
        )
        quiet = [0.001] * 10
        loud = [0.2] * 10

        # Brief 1-frame click (< min_speech_seconds) should be discarded after silence
        self.assertIsNone(seg.push_frame(quiet))
        self.assertIsNone(seg.push_frame(loud))
        self.assertTrue(seg.is_hearing_speech)
        self.assertIsNone(seg.push_frame(quiet))
        self.assertIsNone(seg.push_frame(quiet))
        self.assertIsNone(seg.push_frame(quiet))  # discarded because only 1 speech frame
        self.assertFalse(seg.is_hearing_speech)

        # Real utterance: 2 pre-roll quiet frames + 3 loud frames + 3 trailing silence frames
        self.assertIsNone(seg.push_frame(quiet))
        self.assertIsNone(seg.push_frame(quiet))
        self.assertIsNone(seg.push_frame(loud))
        self.assertIsNone(seg.push_frame(loud))
        self.assertIsNone(seg.push_frame(loud))
        self.assertIsNone(seg.push_frame(quiet))
        self.assertIsNone(seg.push_frame(quiet))
        completed = seg.push_frame(quiet)
        self.assertIsNotNone(completed)
        # Pre-roll (2) + speech (3) + trailing silence (3) = 8 frames
        self.assertEqual(len(completed or []), 8)
        self.assertFalse(seg.is_hearing_speech)


if __name__ == "__main__":
    unittest.main()
