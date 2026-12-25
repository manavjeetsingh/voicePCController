"""Persistent application configuration."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path

DEFAULT_ENABLED_TOOLS = (
    "App,Snapshot,Screenshot,Click,Type,Shortcut,Scroll,WaitFor,PowerShell,FileSystem,Clipboard"
)

DEFAULT_PLAYWRIGHT_TOOLS = (
    "browser_navigate,browser_snapshot,browser_click,browser_type,"
    "browser_press_key,browser_navigate_back,browser_wait_for,browser_tabs"
)

DEFAULT_VOICE_MODEL = "nemo-parakeet-tdt-0.6b-v3"
SUPPORTED_VOICE_MODELS = (
    "nemo-parakeet-tdt-0.6b-v3",
    "nemo-parakeet-tdt-0.6b-v2",
    "whisper-base",
    "onnx-community/whisper-small",
)

DEFAULT_SYSTEM_PROMPT = (
    "You are a local Windows desktop and web assistant connected to Windows-MCP and Playwright MCP tools. "
    "Rules for tool calls: "
    "(1) Always pass the exact required parameter names from each tool's schema and omit unused optional parameters. "
    "(2) For opening websites, searching, clicking links/buttons, or filling forms in Microsoft Edge, "
    "use Playwright tools: browser_navigate(url=...) -> browser_snapshot() -> browser_click(element=..., ref=...) "
    "or browser_type(element=..., ref=..., text=..., submit=true). "
    "(3) For Windows desktop apps, files, or commands, use App (e.g. {\"mode\": \"launch\", \"name\": \"Notepad\"}), "
    "PowerShell, FileSystem, or Snapshot + Click(label=...) / Type(label=..., text=...). "
    "(4) Avoid Screenshot unless vision is explicitly needed. "
    "Be concise when reporting what you did."
)


def default_repo_root() -> Path:
    """Return the repository root containing the windows-mcp submodule."""
    return Path(__file__).resolve().parents[2]


def default_windows_mcp_dir() -> str:
    return str(default_repo_root() / "windows-mcp")


def default_config_path() -> Path:
    return Path.home() / ".voice_pc_controller" / "config.json"


@dataclass
class AppConfig:
    ollama_host: str = ""
    model: str = "qwen3:8b"
    num_ctx: int = 16384
    max_tool_steps: int = 25
    mcp_transport: str = "stdio"  # "stdio" or "streamable-http"
    mcp_http_url: str = "http://127.0.0.1:8000/mcp"
    mcp_auth_key: str = ""
    windows_mcp_dir: str = ""
    enabled_tools: str = DEFAULT_ENABLED_TOOLS
    playwright_enabled: bool = True
    playwright_browser: str = "msedge"
    playwright_enabled_tools: str = DEFAULT_PLAYWRIGHT_TOOLS
    auto_minimize_on_run: bool = False
    thinking_enabled: bool = True
    tts_enabled: bool = True
    tts_rate: int = 1
    voice_input_enabled: bool = True
    voice_model: str = DEFAULT_VOICE_MODEL
    voice_threshold: float = 0.018
    voice_silence_seconds: float = 1.2
    stream_responses: bool = True
    system_prompt: str = DEFAULT_SYSTEM_PROMPT
    overlay_x: int | None = None
    overlay_y: int | None = None

    def __post_init__(self) -> None:
        if not self.ollama_host:
            self.ollama_host = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")
        if not self.windows_mcp_dir:
            self.windows_mcp_dir = default_windows_mcp_dir()

    @classmethod
    def load(cls, path: Path | None = None) -> AppConfig:
        cfg_path = path or default_config_path()
        if not cfg_path.exists():
            return cls()
        try:
            raw = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            return cls()
        if not isinstance(raw, dict):
            return cls()
        valid_fields = cls.__dataclass_fields__.keys()
        filtered = {k: v for k, v in raw.items() if k in valid_fields}
        return cls(**filtered)

    def save(self, path: Path | None = None) -> None:
        cfg_path = path or default_config_path()
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        cfg_path.write_text(
            json.dumps(asdict(self), indent=2),
            encoding="utf-8",
        )
