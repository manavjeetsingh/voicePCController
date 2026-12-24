"""Unit tests for config and Ollama <-> windows-mcp bridge logic."""

from __future__ import annotations

import asyncio
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from voice_pc_controller.config import AppConfig
from voice_pc_controller.mcp_bridge import (
    OllamaMCPBridge,
    build_windows_mcp_server_args,
    extract_mcp_result_text,
    extract_ollama_model_names,
    mcp_tools_to_ollama,
    parse_tool_arguments,
    shorten_thinking_text,
    split_inline_think_tags,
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
            {"name": "Click", "description": None, "inputSchema": None},
        ]
        converted = mcp_tools_to_ollama(tools)
        self.assertEqual(len(converted), 2)
        self.assertEqual(converted[0]["function"]["name"], "App")
        self.assertEqual(converted[0]["function"]["description"], "Launch or switch apps")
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
        self.assertEqual(fake_session.calls, [("App", {"name": "notepad"})])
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
                        "tool_calls": [{"function": {"name": "App", "arguments": {}}}],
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


if __name__ == "__main__":
    unittest.main()
