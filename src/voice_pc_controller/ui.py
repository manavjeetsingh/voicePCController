"""Desktop chat UI for local Ollama + windows-mcp with touch overlay support."""

from __future__ import annotations

import json
import sys
import tkinter as tk
from tkinter import messagebox, scrolledtext, ttk
from typing import Any

from voice_pc_controller.config import SUPPORTED_VOICE_MODELS, AppConfig
from voice_pc_controller.mcp_bridge import AgentRuntime
from voice_pc_controller.overlay import TouchOverlay
from voice_pc_controller.tts import SpeechEngine
from voice_pc_controller.voice_input import VoiceInputEngine

BG_DARK = "#0F172A"
BG_PANEL = "#1E293B"
BG_INPUT = "#0B1220"
BORDER_SUBTLE = "#334155"
FG_PRIMARY = "#F8FAFC"
FG_MUTED = "#94A3B8"
ACCENT = "#4F46E5"
ACCENT_HOVER = "#4338CA"
DANGER = "#DC2626"
DANGER_HOVER = "#B91C1C"
SUCCESS = "#10B981"
WARNING = "#F59E0B"


class SettingsDialog(tk.Toplevel):
    """Modal dialog for editing Ollama and windows-mcp connection settings."""

    def __init__(self, parent: tk.Tk, config: AppConfig, on_save: Any) -> None:
        super().__init__(parent)
        self.title("Settings")
        self.configure(bg=BG_DARK)
        self.transient(parent)
        self.grab_set()
        self.resizable(True, True)
        self.geometry("650x740")

        self._config = config
        self._on_save = on_save
        font_family = "Segoe UI" if sys.platform == "win32" else "Helvetica"

        container = tk.Frame(self, bg=BG_DARK, padx=16, pady=14)
        container.pack(fill=tk.BOTH, expand=True)
        container.columnconfigure(1, weight=1)

        self._vars: dict[str, tk.StringVar] = {}
        fields = [
            ("ollama_host", "Ollama Host URL", config.ollama_host),
            ("num_ctx", "Context Length (num_ctx)", str(config.num_ctx)),
            ("max_tool_steps", "Max Tool Steps / Turn", str(config.max_tool_steps)),
            ("windows_mcp_dir", "windows-mcp Folder", config.windows_mcp_dir),
            ("mcp_http_url", "MCP HTTP URL (if HTTP)", config.mcp_http_url),
            ("mcp_auth_key", "MCP Auth Key (optional)", config.mcp_auth_key),
            ("enabled_tools", "Windows Tools CSV (blank=all)", config.enabled_tools),
            ("playwright_enabled_tools", "Playwright Tools CSV (blank=all)", config.playwright_enabled_tools),
            ("tts_rate", "Speech Rate (-10 to 10)", str(config.tts_rate)),
            ("voice_threshold", "Mic Threshold (RMS, e.g. 0.018)", str(config.voice_threshold)),
            ("voice_silence_seconds", "Mic Silence Timeout (sec)", str(config.voice_silence_seconds)),
        ]

        row = 0
        for key, label, initial in fields:
            tk.Label(
                container,
                text=label,
                bg=BG_DARK,
                fg=FG_PRIMARY,
                font=(font_family, 10),
                anchor="w",
            ).grid(row=row, column=0, sticky="w", pady=(0, 8), padx=(0, 12))

            var = tk.StringVar(value=initial)
            self._vars[key] = var
            entry = tk.Entry(
                container,
                textvariable=var,
                bg=BG_PANEL,
                fg=FG_PRIMARY,
                insertbackground=FG_PRIMARY,
                relief=tk.FLAT,
                highlightthickness=1,
                highlightbackground=BORDER_SUBTLE,
                highlightcolor=ACCENT,
                font=(font_family, 10),
            )
            entry.grid(row=row, column=1, sticky="ew", pady=(0, 8), ipady=5)
            row += 1

        tk.Label(
            container,
            text="MCP Transport",
            bg=BG_DARK,
            fg=FG_PRIMARY,
            font=(font_family, 10),
            anchor="w",
        ).grid(row=row, column=0, sticky="w", pady=(0, 8), padx=(0, 12))

        self._transport_var = tk.StringVar(value=config.mcp_transport)
        transport_box = ttk.Combobox(
            container,
            textvariable=self._transport_var,
            values=["stdio", "streamable-http"],
            state="readonly",
            font=(font_family, 10),
        )
        transport_box.grid(row=row, column=1, sticky="ew", pady=(0, 8))
        row += 1

        tk.Label(
            container,
            text="Playwright MCP",
            bg=BG_DARK,
            fg=FG_PRIMARY,
            font=(font_family, 10),
            anchor="w",
        ).grid(row=row, column=0, sticky="w", pady=(0, 8), padx=(0, 12))

        pw_row = tk.Frame(container, bg=BG_DARK)
        pw_row.grid(row=row, column=1, sticky="ew", pady=(0, 8))

        self._playwright_enabled_var = tk.BooleanVar(value=config.playwright_enabled)
        tk.Checkbutton(
            pw_row,
            text="Enable",
            variable=self._playwright_enabled_var,
            bg=BG_DARK,
            fg=FG_PRIMARY,
            activebackground=BG_DARK,
            activeforeground=FG_PRIMARY,
            selectcolor=BG_PANEL,
            font=(font_family, 10),
            cursor="hand2",
        ).pack(side=tk.LEFT, padx=(0, 10))

        self._playwright_browser_var = tk.StringVar(value=config.playwright_browser)
        ttk.Combobox(
            pw_row,
            textvariable=self._playwright_browser_var,
            values=["msedge", "chrome", "chromium", "firefox"],
            state="readonly",
            width=14,
            font=(font_family, 10),
        ).pack(side=tk.LEFT)
        row += 1

        tk.Label(
            container,
            text="Voice Model (STT)",
            bg=BG_DARK,
            fg=FG_PRIMARY,
            font=(font_family, 10),
            anchor="w",
        ).grid(row=row, column=0, sticky="w", pady=(0, 8), padx=(0, 12))

        self._voice_model_var = tk.StringVar(value=config.voice_model)
        ttk.Combobox(
            container,
            textvariable=self._voice_model_var,
            values=list(SUPPORTED_VOICE_MODELS),
            font=(font_family, 10),
        ).grid(row=row, column=1, sticky="ew", pady=(0, 8))
        row += 1

        tk.Label(
            container,
            text="System Prompt",
            bg=BG_DARK,
            fg=FG_PRIMARY,
            font=(font_family, 10),
            anchor="nw",
        ).grid(row=row, column=0, sticky="nw", pady=(4, 8), padx=(0, 12))

        self._prompt_text = scrolledtext.ScrolledText(
            container,
            width=1,
            height=5,
            wrap=tk.WORD,
            bg=BG_PANEL,
            fg=FG_PRIMARY,
            insertbackground=FG_PRIMARY,
            relief=tk.FLAT,
            highlightthickness=1,
            highlightbackground=BORDER_SUBTLE,
            highlightcolor=ACCENT,
            font=(font_family, 10),
        )
        self._prompt_text.insert("1.0", config.system_prompt)
        self._prompt_text.grid(row=row, column=1, sticky="nsew", pady=(4, 12))
        container.rowconfigure(row, weight=1)
        row += 1

        btn_bar = tk.Frame(container, bg=BG_DARK)
        btn_bar.grid(row=row, column=0, columnspan=2, sticky="e")

        tk.Button(
            btn_bar,
            text="Cancel",
            command=self.destroy,
            bg=BG_PANEL,
            fg=FG_PRIMARY,
            activebackground=BORDER_SUBTLE,
            activeforeground=FG_PRIMARY,
            relief=tk.FLAT,
            padx=14,
            pady=7,
            font=(font_family, 10),
            cursor="hand2",
        ).pack(side=tk.RIGHT, padx=(8, 0))

        tk.Button(
            btn_bar,
            text="Save & Apply",
            command=self._save,
            bg=ACCENT,
            fg=FG_PRIMARY,
            activebackground=ACCENT_HOVER,
            activeforeground=FG_PRIMARY,
            relief=tk.FLAT,
            padx=16,
            pady=7,
            font=(font_family, 10, "bold"),
            cursor="hand2",
        ).pack(side=tk.RIGHT)

    def _save(self) -> None:
        try:
            num_ctx = max(2048, int(self._vars["num_ctx"].get().strip()))
            max_steps = max(1, int(self._vars["max_tool_steps"].get().strip()))
            tts_rate = max(-10, min(10, int(self._vars["tts_rate"].get().strip())))
            voice_threshold = max(0.002, float(self._vars["voice_threshold"].get().strip()))
            voice_silence = max(0.3, float(self._vars["voice_silence_seconds"].get().strip()))
        except ValueError:
            messagebox.showerror(
                "Invalid Number",
                "Numeric settings (Context Length, Max Steps, Speech Rate, Mic Threshold, Silence Timeout) must be valid numbers.",
                parent=self,
            )
            return

        updated = AppConfig(
            ollama_host=self._vars["ollama_host"].get().strip() or "http://127.0.0.1:11434",
            model=self._config.model,
            num_ctx=num_ctx,
            max_tool_steps=max_steps,
            mcp_transport=self._transport_var.get().strip() or "stdio",
            mcp_http_url=self._vars["mcp_http_url"].get().strip() or "http://127.0.0.1:8000/mcp",
            mcp_auth_key=self._vars["mcp_auth_key"].get().strip(),
            windows_mcp_dir=self._vars["windows_mcp_dir"].get().strip(),
            enabled_tools=self._vars["enabled_tools"].get().strip(),
            playwright_enabled=bool(self._playwright_enabled_var.get()),
            playwright_browser=self._playwright_browser_var.get().strip() or "msedge",
            playwright_enabled_tools=self._vars["playwright_enabled_tools"].get().strip(),
            auto_minimize_on_run=self._config.auto_minimize_on_run,
            thinking_enabled=self._config.thinking_enabled,
            tts_enabled=self._config.tts_enabled,
            tts_rate=tts_rate,
            voice_input_enabled=self._config.voice_input_enabled,
            voice_model=self._voice_model_var.get().strip() or self._config.voice_model,
            voice_threshold=voice_threshold,
            voice_silence_seconds=voice_silence,
            stream_responses=self._config.stream_responses,
            system_prompt=self._prompt_text.get("1.0", tk.END).strip(),
            overlay_x=self._config.overlay_x,
            overlay_y=self._config.overlay_y,
        )
        self._on_save(updated)
        self.destroy()


class ControllerApp:
    """Main Tkinter desktop window split into two resizable halves + touch overlay."""

    def __init__(self, config: AppConfig | None = None) -> None:
        self.config = config or AppConfig.load()
        self._is_working = False
        self._split_ratio = 0.5
        self._last_paned_height = 0
        self._dragging_sash = False
        self._think_counter = 0
        self._active_think_tag: str | None = None
        self._think_blocks: dict[str, dict[str, Any]] = {}
        self._font_family = "Segoe UI" if sys.platform == "win32" else "Helvetica"
        self._mono_family = "Consolas" if sys.platform == "win32" else "Menlo"

        self.root = tk.Tk()
        self.root.title("Local LLM PC Controller")
        self.root.geometry("760x640")
        self.root.minsize(420, 360)
        self.root.configure(bg=BG_DARK)

        self._configure_ttk_styles()
        self._build_ui()

        self.overlay = TouchOverlay(
            self.root,
            on_tap=self._on_overlay_tap,
            on_position_changed=self._on_overlay_moved,
            initial_x=self.config.overlay_x,
            initial_y=self.config.overlay_y,
        )

        self.tts = SpeechEngine(
            enabled=self.config.tts_enabled,
            rate=self.config.tts_rate,
        )
        self.runtime = AgentRuntime(self.config, self._on_runtime_event)
        self.voice = VoiceInputEngine(
            model_name=self.config.voice_model,
            enabled=self.config.voice_input_enabled,
            threshold=self.config.voice_threshold,
            silence_seconds=self.config.voice_silence_seconds,
            on_transcript=self._on_voice_transcript,
            on_status=self._on_voice_status,
            should_pause=lambda: self._is_working or self.tts.is_speaking,
        )
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.bind("<Unmap>", self._on_main_unmap)

        self._append_system(
            "Ready. Speak out loud or type in the lower box to control Windows with your local Ollama model. "
            "Drag the divider between the two halves to resize them, or tap the floating AI button "
            "anytime to return when minimized."
        )
        self.runtime.refresh_models()
        self.runtime.connect()

    def _configure_ttk_styles(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(
            "TCombobox",
            fieldbackground=BG_INPUT,
            background=BG_PANEL,
            foreground=FG_PRIMARY,
            arrowcolor=FG_PRIMARY,
            bordercolor=BORDER_SUBTLE,
        )

    def _build_ui(self) -> None:
        # Grid layout on root guarantees header, toolbar, and split panes never clip
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=0)  # Top header
        self.root.rowconfigure(1, weight=0)  # Model toolbar
        self.root.rowconfigure(2, weight=1)  # 50/50 split PanedWindow (responses / input)

        # Row 0: Compact header bar
        header = tk.Frame(self.root, bg=BG_PANEL, padx=10, pady=7)
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(0, weight=1)

        self._status_dot = tk.Label(
            header,
            text="● Disconnected",
            bg=BG_PANEL,
            fg=FG_MUTED,
            anchor="w",
            font=(self._font_family, 10, "bold"),
        )
        self._status_dot.grid(row=0, column=0, sticky="w")

        header_btns = tk.Frame(header, bg=BG_PANEL)
        header_btns.grid(row=0, column=1, sticky="e")

        self._make_button(
            header_btns,
            "Reconnect",
            self._reconnect_mcp,
            bg=BORDER_SUBTLE,
            hover="#475569",
            padx=9,
            pady=4,
            font_size=9,
        ).pack(side=tk.LEFT, padx=(0, 6))

        self._make_button(
            header_btns,
            "Settings",
            self._open_settings,
            bg=BORDER_SUBTLE,
            hover="#475569",
            padx=9,
            pady=4,
            font_size=9,
        ).pack(side=tk.LEFT, padx=(0, 6))

        self._make_button(
            header_btns,
            "Overlay",
            self.minimize_to_overlay,
            bg=ACCENT,
            hover=ACCENT_HOVER,
            bold=True,
            padx=11,
            pady=4,
            font_size=9,
        ).pack(side=tk.LEFT)

        # Row 1: Compact model & option bar
        toolbar = tk.Frame(self.root, bg=BG_DARK, padx=10, pady=6)
        toolbar.grid(row=1, column=0, sticky="ew")
        toolbar.columnconfigure(1, weight=1)

        tk.Label(
            toolbar,
            text="Model:",
            bg=BG_DARK,
            fg=FG_MUTED,
            font=(self._font_family, 9),
        ).grid(row=0, column=0, sticky="w", padx=(0, 6))

        self._model_var = tk.StringVar(value=self.config.model)
        self._model_combo = ttk.Combobox(
            toolbar,
            textvariable=self._model_var,
            values=[self.config.model],
            width=16,
            font=(self._font_family, 9),
        )
        self._model_combo.grid(row=0, column=1, sticky="ew", padx=(0, 6))
        self._model_combo.bind("<<ComboboxSelected>>", self._on_model_changed)
        self._model_combo.bind("<FocusOut>", self._on_model_changed)

        self._make_button(
            toolbar,
            "Refresh",
            lambda: self.runtime.refresh_models(),
            bg=BG_PANEL,
            hover=BORDER_SUBTLE,
            padx=8,
            pady=3,
            font_size=9,
        ).grid(row=0, column=2, padx=(0, 8))

        self._voice_var = tk.BooleanVar(value=self.config.voice_input_enabled)
        tk.Checkbutton(
            toolbar,
            text="Voice",
            variable=self._voice_var,
            command=self._on_voice_toggled,
            bg=BG_DARK,
            fg=FG_PRIMARY,
            activebackground=BG_DARK,
            activeforeground=FG_PRIMARY,
            selectcolor=BG_PANEL,
            font=(self._font_family, 9),
            cursor="hand2",
        ).grid(row=0, column=3, sticky="e", padx=(0, 6))

        self._tts_var = tk.BooleanVar(value=self.config.tts_enabled)
        tk.Checkbutton(
            toolbar,
            text="Speak",
            variable=self._tts_var,
            command=self._on_tts_toggled,
            bg=BG_DARK,
            fg=FG_PRIMARY,
            activebackground=BG_DARK,
            activeforeground=FG_PRIMARY,
            selectcolor=BG_PANEL,
            font=(self._font_family, 9),
            cursor="hand2",
        ).grid(row=0, column=4, sticky="e", padx=(0, 6))

        self._thinking_var = tk.BooleanVar(value=self.config.thinking_enabled)
        tk.Checkbutton(
            toolbar,
            text="Thinking",
            variable=self._thinking_var,
            command=self._on_thinking_toggled,
            bg=BG_DARK,
            fg=FG_PRIMARY,
            activebackground=BG_DARK,
            activeforeground=FG_PRIMARY,
            selectcolor=BG_PANEL,
            font=(self._font_family, 9),
            cursor="hand2",
        ).grid(row=0, column=5, sticky="e", padx=(0, 6))

        self._auto_min_var = tk.BooleanVar(value=self.config.auto_minimize_on_run)
        tk.Checkbutton(
            toolbar,
            text="Auto-min",
            variable=self._auto_min_var,
            command=self._on_auto_minimize_toggled,
            bg=BG_DARK,
            fg=FG_PRIMARY,
            activebackground=BG_DARK,
            activeforeground=FG_PRIMARY,
            selectcolor=BG_PANEL,
            font=(self._font_family, 9),
            cursor="hand2",
        ).grid(row=0, column=6, sticky="e")

        # Row 2: Two independently resizable halves (Upper = Responses, Lower = Text Field)
        self._paned = tk.PanedWindow(
            self.root,
            orient=tk.VERTICAL,
            bg=BORDER_SUBTLE,
            sashwidth=8,
            sashrelief=tk.FLAT,
            bd=0,
            opaqueresize=True,
            cursor="sb_v_double_arrow",
        )
        self._paned.grid(row=2, column=0, sticky="nsew", padx=10, pady=(0, 10))
        self._paned.bind("<Configure>", self._on_paned_configure)
        self._paned.bind("<ButtonPress-1>", self._on_sash_press)
        self._paned.bind("<ButtonRelease-1>", self._on_sash_release)

        # --- UPPER HALF: Model Responses ---
        upper_pane = tk.Frame(self._paned, bg=BG_DARK, cursor="arrow")
        upper_pane.columnconfigure(0, weight=1)
        upper_pane.rowconfigure(0, weight=0)
        upper_pane.rowconfigure(1, weight=1)

        upper_header = tk.Frame(upper_pane, bg=BG_PANEL, padx=10, pady=4)
        upper_header.grid(row=0, column=0, sticky="ew")

        tk.Label(
            upper_header,
            text="Model Responses",
            bg=BG_PANEL,
            fg=FG_MUTED,
            font=(self._font_family, 9, "bold"),
        ).pack(side=tk.LEFT)

        self._make_button(
            upper_header,
            "Clear",
            self._clear_chat,
            bg=BG_DARK,
            hover=BORDER_SUBTLE,
            padx=8,
            pady=2,
            font_size=8,
        ).pack(side=tk.RIGHT)

        self._tps_var = tk.StringVar(value="-- tok/s")
        tk.Label(
            upper_header,
            textvariable=self._tps_var,
            bg=BG_PANEL,
            fg="#38BDF8",
            font=(self._mono_family, 9, "bold"),
        ).pack(side=tk.RIGHT, padx=(0, 10))

        self._chat_log = scrolledtext.ScrolledText(
            upper_pane,
            width=1,
            height=1,
            wrap=tk.WORD,
            state=tk.DISABLED,
            bg=BG_INPUT,
            fg=FG_PRIMARY,
            relief=tk.FLAT,
            highlightthickness=1,
            highlightbackground=BORDER_SUBTLE,
            padx=10,
            pady=8,
            font=(self._font_family, 10),
        )
        self._chat_log.grid(row=1, column=0, sticky="nsew")

        self._chat_log.tag_configure(
            "user_label", foreground="#38BDF8", font=(self._font_family, 9, "bold")
        )
        self._chat_log.tag_configure(
            "user_body", foreground=FG_PRIMARY, font=(self._font_family, 10)
        )
        self._chat_log.tag_configure(
            "assistant_label", foreground="#A78BFA", font=(self._font_family, 9, "bold")
        )
        self._chat_log.tag_configure(
            "assistant_body", foreground=FG_PRIMARY, font=(self._font_family, 10)
        )
        self._chat_log.tag_configure(
            "tool_label", foreground="#FBBF24", font=(self._mono_family, 9, "bold")
        )
        self._chat_log.tag_configure(
            "tool_body", foreground="#CBD5E1", font=(self._mono_family, 9)
        )
        self._chat_log.tag_configure(
            "thinking_label", foreground="#818CF8", font=(self._font_family, 9, "bold")
        )
        self._chat_log.tag_configure(
            "thinking_body", foreground="#94A3B8", font=(self._font_family, 9, "italic")
        )
        self._chat_log.tag_configure(
            "thinking_short", foreground="#94A3B8", font=(self._font_family, 9, "italic")
        )
        self._chat_log.tag_configure(
            "thinking_toggle",
            foreground="#60A5FA",
            font=(self._font_family, 9, "underline"),
        )
        self._chat_log.tag_configure(
            "system", foreground=FG_MUTED, font=(self._font_family, 9, "italic")
        )
        self._chat_log.tag_configure(
            "error", foreground="#FCA5A5", font=(self._font_family, 9, "bold")
        )

        # --- LOWER HALF: Text Input Field + Controls ---
        lower_pane = tk.Frame(self._paned, bg=BG_DARK, cursor="arrow")
        lower_pane.columnconfigure(0, weight=1)
        lower_pane.rowconfigure(0, weight=0)
        lower_pane.rowconfigure(1, weight=1)
        lower_pane.rowconfigure(2, weight=0)

        lower_header = tk.Frame(lower_pane, bg=BG_PANEL, padx=10, pady=4)
        lower_header.grid(row=0, column=0, sticky="ew")

        tk.Label(
            lower_header,
            text="Your Prompt",
            bg=BG_PANEL,
            fg=FG_MUTED,
            font=(self._font_family, 9, "bold"),
        ).pack(side=tk.LEFT)

        self._voice_status_label = tk.Label(
            lower_header,
            text="● Mic: Starting...",
            bg=BG_PANEL,
            fg=FG_MUTED,
            font=(self._font_family, 8, "bold"),
        )
        self._voice_status_label.pack(side=tk.LEFT, padx=(12, 0))

        tk.Label(
            lower_header,
            text="Enter: Send · Shift+Enter: Newline",
            bg=BG_PANEL,
            fg="#64748B",
            font=(self._font_family, 8),
        ).pack(side=tk.RIGHT)

        self._input_box = scrolledtext.ScrolledText(
            lower_pane,
            width=1,
            height=1,
            wrap=tk.WORD,
            bg=BG_INPUT,
            fg=FG_PRIMARY,
            insertbackground=FG_PRIMARY,
            relief=tk.FLAT,
            highlightthickness=1,
            highlightbackground=BORDER_SUBTLE,
            highlightcolor=ACCENT,
            padx=10,
            pady=8,
            font=(self._font_family, 11),
        )
        self._input_box.grid(row=1, column=0, sticky="nsew")
        self._input_box.bind("<Return>", self._on_enter_key)
        self._input_box.bind("<Shift-Return>", lambda _e: None)

        action_bar = tk.Frame(lower_pane, bg=BG_PANEL, padx=10, pady=6)
        action_bar.grid(row=2, column=0, sticky="ew")
        action_bar.columnconfigure(0, weight=1)

        self._status_text = tk.StringVar(value="Starting...")
        tk.Label(
            action_bar,
            textvariable=self._status_text,
            bg=BG_PANEL,
            fg=FG_MUTED,
            anchor="w",
            font=(self._font_family, 9),
        ).grid(row=0, column=0, sticky="ew", padx=(0, 8))

        btn_group = tk.Frame(action_bar, bg=BG_PANEL)
        btn_group.grid(row=0, column=1, sticky="e")

        self._stop_btn = self._make_button(
            btn_group,
            "Stop",
            self._stop_generation,
            bg=DANGER,
            hover=DANGER_HOVER,
            padx=14,
            pady=6,
            font_size=10,
        )
        self._stop_btn.configure(state=tk.DISABLED)
        self._stop_btn.pack(side=tk.LEFT, padx=(0, 6))

        self._send_btn = self._make_button(
            btn_group,
            "Send",
            self._send_message,
            bg=ACCENT,
            hover=ACCENT_HOVER,
            bold=True,
            padx=18,
            pady=6,
            font_size=10,
        )
        self._send_btn.pack(side=tk.LEFT)

        # Add both panes with stretch="always" and guaranteed minsize so both scale
        # independently and neither half is ever hidden when shrinking the window.
        self._paned.add(upper_pane, minsize=95, stretch="always")
        self._paned.add(lower_pane, minsize=110, stretch="always")

        self._input_box.focus_set()

    def _on_sash_press(self, _event: tk.Event) -> None:
        self._dragging_sash = True

    def _on_sash_release(self, _event: tk.Event) -> None:
        self._dragging_sash = False
        try:
            height = self._paned.winfo_height()
            if height > 0:
                _, sash_y = self._paned.sash_coord(0)
                self._split_ratio = max(0.2, min(0.8, sash_y / height))
        except tk.TclError:
            pass

    def _on_paned_configure(self, event: tk.Event) -> None:
        if self._dragging_sash or event.height <= 0:
            return
        if event.height != self._last_paned_height:
            self._last_paned_height = event.height
            self.root.after_idle(lambda h=event.height: self._apply_split_ratio(h))

    def _apply_split_ratio(self, height: int) -> None:
        try:
            min_upper = 95
            min_lower = 110
            sash_w = 8
            max_y = max(min_upper, height - min_lower - sash_w)
            target_y = max(min_upper, min(max_y, int(height * self._split_ratio)))
            self._paned.sash_place(0, 0, target_y)
        except tk.TclError:
            pass

    def _make_button(
        self,
        parent: tk.Widget,
        text: str,
        command: Any,
        *,
        bg: str,
        hover: str,
        bold: bool = False,
        padx: int = 12,
        pady: int = 6,
        font_size: int = 10,
    ) -> tk.Button:
        weight = "bold" if bold else "normal"
        return tk.Button(
            parent,
            text=text,
            command=command,
            bg=bg,
            fg=FG_PRIMARY,
            activebackground=hover,
            activeforeground=FG_PRIMARY,
            disabledforeground="#64748B",
            relief=tk.FLAT,
            padx=padx,
            pady=pady,
            font=(self._font_family, font_size, weight),
            cursor="hand2",
        )

    def _append_log(self, chunks: list[tuple[str, str]]) -> None:
        self._chat_log.configure(state=tk.NORMAL)
        for text, tag in chunks:
            self._chat_log.insert(tk.END, text, tag)
        self._chat_log.see(tk.END)
        self._chat_log.configure(state=tk.DISABLED)

    def _append_system(self, text: str) -> None:
        self._append_log([(f"{text}\n\n", "system")])

    def _on_enter_key(self, event: tk.Event) -> str:
        # Shift+Enter inserts a newline; plain Enter sends
        if event.state & 0x0001:
            return ""
        self._send_message()
        return "break"

    def _send_message(self) -> None:
        if self._is_working:
            return
        text = self._input_box.get("1.0", tk.END).strip()
        if not text:
            return
        self._input_box.delete("1.0", tk.END)
        self._submit_prompt(text, source="You")

    def _submit_prompt(self, text: str, *, source: str = "You") -> None:
        if self._is_working or not text.strip():
            return

        self._sync_model_from_ui()
        self.tts.stop()
        self._append_log([(f"{source}\n", "user_label"), (f"{text.strip()}\n\n", "user_body")])
        self._set_working(True)

        if self.config.auto_minimize_on_run:
            self.root.after(120, self.minimize_to_overlay)

        self.runtime.send_prompt(text.strip())

    def _stop_generation(self) -> None:
        self.tts.stop()
        self.runtime.stop_active()

    def _clear_chat(self) -> None:
        self.tts.stop()
        self.runtime.clear_history()
        self._active_think_tag = None
        self._think_blocks.clear()
        self._chat_log.configure(state=tk.NORMAL)
        self._chat_log.delete("1.0", tk.END)
        self._chat_log.configure(state=tk.DISABLED)
        self._append_system("Conversation cleared.")

    def _sync_model_from_ui(self) -> None:
        selected = self._model_var.get().strip()
        if selected and selected != self.config.model:
            self.config.model = selected
            self.config.save()
            self.runtime.update_config(self.config)

    def _on_model_changed(self, _event: Any = None) -> None:
        self._sync_model_from_ui()

    def _on_voice_toggled(self) -> None:
        self.config.voice_input_enabled = bool(self._voice_var.get())
        self.config.save()
        self.voice.set_enabled(self.config.voice_input_enabled)

    def _on_tts_toggled(self) -> None:
        self.config.tts_enabled = bool(self._tts_var.get())
        self.config.save()
        self.tts.set_enabled(self.config.tts_enabled)

    def _on_thinking_toggled(self) -> None:
        self.config.thinking_enabled = bool(self._thinking_var.get())
        self.config.save()
        self.runtime.update_config(self.config)

    def _on_auto_minimize_toggled(self) -> None:
        self.config.auto_minimize_on_run = bool(self._auto_min_var.get())
        self.config.save()
        self.runtime.update_config(self.config)

    def _reconnect_mcp(self) -> None:
        self._sync_model_from_ui()
        self.runtime.connect()

    def _open_settings(self) -> None:
        self._sync_model_from_ui()
        SettingsDialog(self.root, self.config, self._apply_settings)

    def _apply_settings(self, updated: AppConfig) -> None:
        mcp_changed = (
            updated.mcp_transport != self.config.mcp_transport
            or updated.windows_mcp_dir != self.config.windows_mcp_dir
            or updated.mcp_http_url != self.config.mcp_http_url
            or updated.mcp_auth_key != self.config.mcp_auth_key
            or updated.enabled_tools != self.config.enabled_tools
            or updated.playwright_enabled != self.config.playwright_enabled
            or updated.playwright_browser != self.config.playwright_browser
            or updated.playwright_enabled_tools != self.config.playwright_enabled_tools
        )
        host_changed = updated.ollama_host != self.config.ollama_host
        self.config = updated
        self.config.save()
        self.tts.set_rate(self.config.tts_rate)
        self.voice.configure(
            model_name=self.config.voice_model,
            threshold=self.config.voice_threshold,
            silence_seconds=self.config.voice_silence_seconds,
        )
        self.runtime.update_config(self.config)
        self._append_system("Settings saved.")
        if host_changed:
            self.runtime.refresh_models()
        if mcp_changed:
            self.runtime.connect()

    def _set_working(self, working: bool) -> None:
        self._is_working = working
        self._send_btn.configure(state=tk.DISABLED if working else tk.NORMAL)
        self._stop_btn.configure(state=tk.NORMAL if working else tk.DISABLED)

    def minimize_to_overlay(self) -> None:
        self.root.iconify()
        self.overlay.bring_to_front()

    def restore_from_overlay(self) -> None:
        self.root.deiconify()
        if sys.platform == "win32":
            try:
                self.root.state("normal")
            except tk.TclError:
                pass
        self.root.lift()
        self.root.attributes("-topmost", True)
        self.root.after(150, self._release_main_topmost)
        self.root.focus_force()
        self._input_box.focus_set()

    def _release_main_topmost(self) -> None:
        try:
            self.root.attributes("-topmost", False)
        except tk.TclError:
            pass
        self.overlay.bring_to_front()

    def _on_main_unmap(self, event: tk.Event) -> None:
        if event.widget is self.root:
            self.root.after(50, self.overlay.bring_to_front)

    def _on_overlay_tap(self) -> None:
        # Always restore (if minimized) and bring the main app straight to the front
        # with the cursor focused in the text box.
        self.restore_from_overlay()

    def _on_overlay_moved(self, x: int, y: int) -> None:
        self.config.overlay_x = x
        self.config.overlay_y = y
        self.config.save()

    def _on_runtime_event(self, event_type: str, payload: dict[str, Any]) -> None:
        # Marshal all runtime callbacks onto the Tk main thread
        try:
            self.root.after(0, self._handle_event, event_type, payload)
        except tk.TclError:
            pass

    def _handle_event(self, event_type: str, payload: dict[str, Any]) -> None:
        if event_type == "status":
            state = payload.get("state", "idle")
            message = payload.get("message", "")
            self._status_text.set(message)
            self.overlay.set_state(state)

            if state in {"connected", "idle"}:
                count = payload.get("tool_count", self.runtime.bridge.tool_count)
                has_pw = payload.get(
                    "playwright_connected",
                    self.runtime.bridge.playwright_connected,
                )
                label = (
                    f"● MCP + Edge ({count} tools)" if has_pw else f"● MCP ({count} tools)"
                )
                self._status_dot.configure(text=label, fg=SUCCESS)
                self._set_working(False)
            elif state == "working":
                self._status_dot.configure(text="● Running...", fg=WARNING)
                self._set_working(True)
            elif state == "connecting":
                self._status_dot.configure(text="● Connecting...", fg="#38BDF8")
            elif state == "disconnected":
                self._status_dot.configure(text="● Disconnected", fg=FG_MUTED)
                self._set_working(False)
            elif state == "error":
                self._status_dot.configure(text="● Error", fg="#EF4444")
                self._set_working(False)

        elif event_type == "models_loaded":
            models = payload.get("models") or []
            if models:
                self._model_combo.configure(values=models)
                if self._model_var.get().strip() not in models:
                    self._model_var.set(models[0])
                    self._sync_model_from_ui()

        elif event_type == "metrics":
            tps = payload.get("tok_per_sec")
            count = payload.get("eval_count")
            live = bool(payload.get("live", False))
            if isinstance(tps, (int, float)):
                prefix = "~" if live else ""
                if isinstance(count, int) and count > 0 and not live:
                    self._tps_var.set(f"{tps:.1f} tok/s · {count} tok")
                else:
                    self._tps_var.set(f"{prefix}{tps:.1f} tok/s")

        elif event_type == "thinking_start":
            self._start_thinking_block()

        elif event_type == "thinking_delta":
            self._append_thinking_delta(str(payload.get("delta", "")))

        elif event_type == "thinking_done":
            self._finalize_thinking_block(
                full=str(payload.get("full", "")),
                short=str(payload.get("short", "")),
            )

        elif event_type == "tool_call":
            if self._active_think_tag:
                self._finalize_active_think_if_open()
            name = payload.get("name", "")
            args = payload.get("arguments", {})
            args_preview = json.dumps(args, ensure_ascii=False)
            if len(args_preview) > 220:
                args_preview = args_preview[:220] + "..."
            self._append_log([(f"-> Tool: {name}({args_preview})\n", "tool_label")])

        elif event_type == "tool_result":
            output = str(payload.get("output", "")).strip()
            preview = output if len(output) <= 320 else output[:320] + "..."
            tag = "error" if payload.get("is_error") else "tool_body"
            self._append_log([(f"   {preview}\n\n", tag)])

        elif event_type == "assistant_message":
            if self._active_think_tag:
                self._finalize_active_think_if_open()
            content = payload.get("content", "")
            tps = payload.get("tok_per_sec")
            header_line = (
                f"{self.config.model}  ({tps:.1f} tok/s)\n"
                if isinstance(tps, (int, float))
                else f"{self.config.model}\n"
            )
            self._append_log(
                [
                    (header_line, "assistant_label"),
                    (f"{content}\n\n", "assistant_body"),
                ]
            )
            self.tts.speak(content)

        elif event_type == "system_message":
            if self._active_think_tag:
                self._finalize_active_think_if_open()
            self._append_system(payload.get("content", ""))

        elif event_type == "error":
            if self._active_think_tag:
                self._finalize_active_think_if_open()
            self._append_log([(f"{payload.get('content', '')}\n\n", "error")])

    def _start_thinking_block(self) -> None:
        self._think_counter += 1
        tag = f"think_block_{self._think_counter}"
        self._active_think_tag = tag
        self._think_blocks[tag] = {"full": "", "short": "", "expanded": True}
        self._chat_log.tag_bind(tag, "<Button-1>", lambda _e, t=tag: self._toggle_think_block(t))
        self._chat_log.tag_bind(
            tag, "<Enter>", lambda _e: self._chat_log.configure(cursor="hand2")
        )
        self._chat_log.tag_bind(
            tag, "<Leave>", lambda _e: self._chat_log.configure(cursor="xterm")
        )
        self._chat_log.configure(state=tk.NORMAL)
        self._chat_log.insert(tk.END, "Thinking…\n", ("thinking_label", tag))
        self._chat_log.see(tk.END)
        self._chat_log.configure(state=tk.DISABLED)

    def _append_thinking_delta(self, delta: str) -> None:
        if not delta:
            return
        if not self._active_think_tag:
            self._start_thinking_block()
        tag = self._active_think_tag
        assert tag is not None
        self._think_blocks[tag]["full"] += delta
        self._chat_log.configure(state=tk.NORMAL)
        self._chat_log.insert(tk.END, delta, ("thinking_body", tag))
        self._chat_log.see(tk.END)
        self._chat_log.configure(state=tk.DISABLED)

    def _finalize_active_think_if_open(self) -> None:
        tag = self._active_think_tag
        if not tag:
            return
        full = self._think_blocks.get(tag, {}).get("full", "").strip()
        from voice_pc_controller.mcp_bridge import shorten_thinking_text

        self._finalize_thinking_block(full=full, short=shorten_thinking_text(full))

    def _finalize_thinking_block(self, *, full: str, short: str) -> None:
        tag = self._active_think_tag
        if not tag or tag not in self._think_blocks:
            return
        self._active_think_tag = None
        full_text = full.strip() or self._think_blocks[tag]["full"].strip()
        short_text = short.strip() or full_text
        self._think_blocks[tag]["full"] = full_text
        self._think_blocks[tag]["short"] = short_text
        self._think_blocks[tag]["expanded"] = False
        self._replace_think_block(tag, expanded=False)

    def _toggle_think_block(self, tag: str) -> None:
        if tag == self._active_think_tag:
            return
        info = self._think_blocks.get(tag)
        if not info:
            return
        info["expanded"] = not info["expanded"]
        self._replace_think_block(tag, expanded=info["expanded"])

    def _replace_think_block(self, tag: str, *, expanded: bool) -> None:
        info = self._think_blocks.get(tag)
        if not info:
            return
        ranges = self._chat_log.tag_ranges(tag)
        if not ranges:
            return
        start, end = ranges[0], ranges[-1]
        self._chat_log.configure(state=tk.NORMAL)
        self._chat_log.delete(start, end)
        self._chat_log.mark_set("think_ins", start)
        self._chat_log.mark_gravity("think_ins", tk.RIGHT)
        if expanded:
            self._chat_log.insert("think_ins", "Thinking ", ("thinking_label", tag))
            self._chat_log.insert("think_ins", "[hide]\n", ("thinking_toggle", tag))
            self._chat_log.insert("think_ins", f"{info['full']}\n\n", ("thinking_body", tag))
        else:
            self._chat_log.insert("think_ins", "Thinking: ", ("thinking_label", tag))
            self._chat_log.insert("think_ins", f"{info['short']} ", ("thinking_short", tag))
            self._chat_log.insert("think_ins", "[show]\n\n", ("thinking_toggle", tag))
        self._chat_log.mark_unset("think_ins")
        self._chat_log.see(tk.END)
        self._chat_log.configure(state=tk.DISABLED)

    def _on_voice_status(self, state: str, message: str) -> None:
        try:
            self.root.after(0, self._handle_voice_status, state, message)
        except tk.TclError:
            pass

    def _handle_voice_status(self, state: str, message: str) -> None:
        colors = {
            "listening": SUCCESS,
            "hearing": "#22D3EE",
            "transcribing": WARNING,
            "loading": "#38BDF8",
            "paused": FG_MUTED,
            "off": "#64748B",
            "error": "#EF4444",
        }
        self._voice_status_label.configure(
            text=f"● {message}",
            fg=colors.get(state, FG_MUTED),
        )
        if state == "hearing" and not self._is_working:
            self.overlay.set_state("hearing")
        elif state == "listening" and not self._is_working:
            self.overlay.set_state("idle" if self.runtime.bridge.is_connected else "disconnected")
        elif state == "error":
            self._voice_var.set(False)
            self._append_system(message)

    def _on_voice_transcript(self, text: str) -> None:
        try:
            self.root.after(0, self._handle_voice_transcript, text)
        except tk.TclError:
            pass

    def _handle_voice_transcript(self, text: str) -> None:
        if self._is_working or not text.strip():
            return
        self._submit_prompt(text, source="You (Voice)")

    def _on_close(self) -> None:
        self._sync_model_from_ui()
        self.voice.shutdown()
        self.tts.shutdown()
        self.overlay.destroy()
        self.runtime.shutdown()
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()
