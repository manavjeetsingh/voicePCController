"""Desktop chat UI for local Ollama + windows-mcp with touch overlay support."""

from __future__ import annotations

import json
import sys
import tkinter as tk
from tkinter import messagebox, scrolledtext, ttk
from typing import Any

from voice_pc_controller.config import AppConfig
from voice_pc_controller.mcp_bridge import AgentRuntime
from voice_pc_controller.overlay import TouchOverlay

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
        self.geometry("620x560")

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
            ("enabled_tools", "Enabled Tools CSV (blank=all)", config.enabled_tools),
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
            text="System Prompt",
            bg=BG_DARK,
            fg=FG_PRIMARY,
            font=(font_family, 10),
            anchor="nw",
        ).grid(row=row, column=0, sticky="nw", pady=(4, 8), padx=(0, 12))

        self._prompt_text = scrolledtext.ScrolledText(
            container,
            height=6,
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
        except ValueError:
            messagebox.showerror(
                "Invalid Number",
                "Context Length and Max Tool Steps must be valid integers.",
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
            auto_minimize_on_run=self._config.auto_minimize_on_run,
            system_prompt=self._prompt_text.get("1.0", tk.END).strip(),
            overlay_x=self._config.overlay_x,
            overlay_y=self._config.overlay_y,
        )
        self._on_save(updated)
        self.destroy()


class ControllerApp:
    """Main Tkinter desktop window with chat interface and floating touch overlay."""

    def __init__(self, config: AppConfig | None = None) -> None:
        self.config = config or AppConfig.load()
        self._is_working = False
        self._font_family = "Segoe UI" if sys.platform == "win32" else "Helvetica"
        self._mono_family = "Consolas" if sys.platform == "win32" else "Menlo"

        self.root = tk.Tk()
        self.root.title("Local LLM PC Controller (Ollama + Windows-MCP)")
        self.root.geometry("860x660")
        self.root.minsize(640, 480)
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

        self.runtime = AgentRuntime(self.config, self._on_runtime_event)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.bind("<Unmap>", self._on_main_unmap)

        self._append_system(
            "Ready. Type a request below to control Windows with your local Ollama model. "
            "Tap the floating AI button anytime to return when this window is minimized."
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
        # Top header bar
        header = tk.Frame(self.root, bg=BG_PANEL, padx=14, pady=10)
        header.pack(fill=tk.X)

        title_frame = tk.Frame(header, bg=BG_PANEL)
        title_frame.pack(side=tk.LEFT, fill=tk.Y)

        tk.Label(
            title_frame,
            text="Local LLM PC Controller",
            bg=BG_PANEL,
            fg=FG_PRIMARY,
            font=(self._font_family, 13, "bold"),
        ).pack(side=tk.LEFT)

        self._status_dot = tk.Label(
            title_frame,
            text="  ● Disconnected",
            bg=BG_PANEL,
            fg=FG_MUTED,
            font=(self._font_family, 10, "bold"),
        )
        self._status_dot.pack(side=tk.LEFT, padx=(10, 0))

        header_btns = tk.Frame(header, bg=BG_PANEL)
        header_btns.pack(side=tk.RIGHT)

        self._make_button(
            header_btns,
            "Minimize to Overlay",
            self.minimize_to_overlay,
            bg=ACCENT,
            hover=ACCENT_HOVER,
            bold=True,
        ).pack(side=tk.RIGHT, padx=(8, 0))

        self._make_button(
            header_btns,
            "Settings",
            self._open_settings,
            bg=BORDER_SUBTLE,
            hover="#475569",
        ).pack(side=tk.RIGHT, padx=(8, 0))

        self._make_button(
            header_btns,
            "Reconnect MCP",
            self._reconnect_mcp,
            bg=BORDER_SUBTLE,
            hover="#475569",
        ).pack(side=tk.RIGHT)

        # Toolbar row (model selector + toggles)
        toolbar = tk.Frame(self.root, bg=BG_DARK, padx=14, pady=8)
        toolbar.pack(fill=tk.X)

        tk.Label(
            toolbar,
            text="Ollama Model:",
            bg=BG_DARK,
            fg=FG_MUTED,
            font=(self._font_family, 10),
        ).pack(side=tk.LEFT)

        self._model_var = tk.StringVar(value=self.config.model)
        self._model_combo = ttk.Combobox(
            toolbar,
            textvariable=self._model_var,
            values=[self.config.model],
            width=24,
            font=(self._font_family, 10),
        )
        self._model_combo.pack(side=tk.LEFT, padx=(8, 6))
        self._model_combo.bind("<<ComboboxSelected>>", self._on_model_changed)
        self._model_combo.bind("<FocusOut>", self._on_model_changed)

        self._make_button(
            toolbar,
            "Refresh",
            lambda: self.runtime.refresh_models(),
            bg=BG_PANEL,
            hover=BORDER_SUBTLE,
            padx=10,
            pady=4,
        ).pack(side=tk.LEFT)

        self._auto_min_var = tk.BooleanVar(value=self.config.auto_minimize_on_run)
        tk.Checkbutton(
            toolbar,
            text="Auto-minimize while running",
            variable=self._auto_min_var,
            command=self._on_auto_minimize_toggled,
            bg=BG_DARK,
            fg=FG_PRIMARY,
            activebackground=BG_DARK,
            activeforeground=FG_PRIMARY,
            selectcolor=BG_PANEL,
            font=(self._font_family, 10),
            cursor="hand2",
        ).pack(side=tk.LEFT, padx=(16, 0))

        self._make_button(
            toolbar,
            "Clear Chat",
            self._clear_chat,
            bg=BG_PANEL,
            hover=BORDER_SUBTLE,
            padx=10,
            pady=4,
        ).pack(side=tk.RIGHT)

        # Chat log area
        chat_frame = tk.Frame(self.root, bg=BG_DARK, padx=14, pady=(0, 8))
        chat_frame.pack(fill=tk.BOTH, expand=True)

        self._chat_log = scrolledtext.ScrolledText(
            chat_frame,
            wrap=tk.WORD,
            state=tk.DISABLED,
            bg=BG_INPUT,
            fg=FG_PRIMARY,
            relief=tk.FLAT,
            highlightthickness=1,
            highlightbackground=BORDER_SUBTLE,
            padx=12,
            pady=10,
            font=(self._font_family, 11),
        )
        self._chat_log.pack(fill=tk.BOTH, expand=True)

        self._chat_log.tag_configure(
            "user_label", foreground="#38BDF8", font=(self._font_family, 10, "bold")
        )
        self._chat_log.tag_configure(
            "user_body", foreground=FG_PRIMARY, font=(self._font_family, 11)
        )
        self._chat_log.tag_configure(
            "assistant_label", foreground="#A78BFA", font=(self._font_family, 10, "bold")
        )
        self._chat_log.tag_configure(
            "assistant_body", foreground=FG_PRIMARY, font=(self._font_family, 11)
        )
        self._chat_log.tag_configure(
            "tool_label", foreground="#FBBF24", font=(self._mono_family, 9, "bold")
        )
        self._chat_log.tag_configure(
            "tool_body", foreground="#CBD5E1", font=(self._mono_family, 9)
        )
        self._chat_log.tag_configure(
            "system", foreground=FG_MUTED, font=(self._font_family, 10, "italic")
        )
        self._chat_log.tag_configure(
            "error", foreground="#FCA5A5", font=(self._font_family, 10, "bold")
        )

        # Input panel
        input_panel = tk.Frame(self.root, bg=BG_PANEL, padx=14, pady=10)
        input_panel.pack(fill=tk.X)

        self._input_box = tk.Text(
            input_panel,
            height=3,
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
        self._input_box.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self._input_box.bind("<Return>", self._on_enter_key)
        self._input_box.bind("<Shift-Return>", lambda _e: None)

        action_btns = tk.Frame(input_panel, bg=BG_PANEL, padx=10)
        action_btns.pack(side=tk.RIGHT, fill=tk.Y)

        self._send_btn = self._make_button(
            action_btns,
            "Send",
            self._send_message,
            bg=ACCENT,
            hover=ACCENT_HOVER,
            bold=True,
            padx=22,
            pady=10,
        )
        self._send_btn.pack(fill=tk.X, pady=(0, 6))

        self._stop_btn = self._make_button(
            action_btns,
            "Stop",
            self._stop_generation,
            bg=DANGER,
            hover=DANGER_HOVER,
            padx=22,
            pady=6,
        )
        self._stop_btn.configure(state=tk.DISABLED)
        self._stop_btn.pack(fill=tk.X)

        # Bottom status bar
        status_bar = tk.Frame(self.root, bg=BG_DARK, padx=14, pady=6)
        status_bar.pack(fill=tk.X)

        self._status_text = tk.StringVar(
            value="Starting... Tap the floating AI button anytime to return to this window."
        )
        tk.Label(
            status_bar,
            textvariable=self._status_text,
            bg=BG_DARK,
            fg=FG_MUTED,
            anchor="w",
            font=(self._font_family, 9),
        ).pack(side=tk.LEFT, fill=tk.X, expand=True)

        self._input_box.focus_set()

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
            font=(self._font_family, 10, weight),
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

        self._sync_model_from_ui()
        self._input_box.delete("1.0", tk.END)
        self._append_log([("You\n", "user_label"), (f"{text}\n\n", "user_body")])
        self._set_working(True)

        if self.config.auto_minimize_on_run:
            self.root.after(120, self.minimize_to_overlay)

        self.runtime.send_prompt(text)

    def _stop_generation(self) -> None:
        self.runtime.stop_active()

    def _clear_chat(self) -> None:
        self.runtime.clear_history()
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
        )
        host_changed = updated.ollama_host != self.config.ollama_host
        self.config = updated
        self.config.save()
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
                self._status_dot.configure(text=f"  ● MCP Connected ({count} tools)", fg=SUCCESS)
                self._set_working(False)
            elif state == "working":
                self._status_dot.configure(text="  ● Running...", fg=WARNING)
                self._set_working(True)
            elif state == "connecting":
                self._status_dot.configure(text="  ● Connecting...", fg="#38BDF8")
            elif state == "disconnected":
                self._status_dot.configure(text="  ● Disconnected", fg=FG_MUTED)
                self._set_working(False)
            elif state == "error":
                self._status_dot.configure(text="  ● Error", fg="#EF4444")
                self._set_working(False)

        elif event_type == "models_loaded":
            models = payload.get("models") or []
            if models:
                self._model_combo.configure(values=models)
                if self._model_var.get().strip() not in models:
                    self._model_var.set(models[0])
                    self._sync_model_from_ui()

        elif event_type == "tool_call":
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
            content = payload.get("content", "")
            self._append_log(
                [
                    (f"{self.config.model}\n", "assistant_label"),
                    (f"{content}\n\n", "assistant_body"),
                ]
            )

        elif event_type == "system_message":
            self._append_system(payload.get("content", ""))

        elif event_type == "error":
            self._append_log([(f"{payload.get('content', '')}\n\n", "error")])

    def _on_close(self) -> None:
        self._sync_model_from_ui()
        self.overlay.destroy()
        self.runtime.shutdown()
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()
