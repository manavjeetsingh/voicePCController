"""Touch-friendly always-on-top floating overlay button to return to the app."""

from __future__ import annotations

import sys
import tkinter as tk
from collections.abc import Callable

TRANSPARENT_KEY = "#010203"
OVERLAY_SIZE = 74
DRAG_THRESHOLD_PX = 10

STATE_STYLES: dict[str, dict[str, str]] = {
    "idle": {
        "ring": "#6366F1",
        "fill": "#1E293B",
        "text": "#F8FAFC",
        "dot": "#10B981",
        "label": "AI",
    },
    "connected": {
        "ring": "#6366F1",
        "fill": "#1E293B",
        "text": "#F8FAFC",
        "dot": "#10B981",
        "label": "AI",
    },
    "disconnected": {
        "ring": "#475569",
        "fill": "#1E293B",
        "text": "#CBD5E1",
        "dot": "#94A3B8",
        "label": "AI",
    },
    "connecting": {
        "ring": "#38BDF8",
        "fill": "#1E293B",
        "text": "#F8FAFC",
        "dot": "#38BDF8",
        "label": "...",
    },
    "working": {
        "ring": "#F59E0B",
        "fill": "#1E293B",
        "text": "#FEF3C7",
        "dot": "#F59E0B",
        "label": "RUN",
    },
    "hearing": {
        "ring": "#22D3EE",
        "fill": "#1E293B",
        "text": "#ECFEFF",
        "dot": "#22D3EE",
        "label": "MIC",
    },
    "error": {
        "ring": "#EF4444",
        "fill": "#1E293B",
        "text": "#FEE2E2",
        "dot": "#EF4444",
        "label": "!",
    },
}


class TouchOverlay:
    """Floating draggable circular touch button that restores/toggles the main window."""

    def __init__(
        self,
        master: tk.Tk,
        *,
        on_tap: Callable[[], None],
        on_position_changed: Callable[[int, int], None] | None = None,
        initial_x: int | None = None,
        initial_y: int | None = None,
    ) -> None:
        self._master = master
        self._on_tap = on_tap
        self._on_position_changed = on_position_changed
        self._state = "disconnected"
        self._pulse_phase = False
        self._pulse_job: str | None = None
        self._keep_top_job: str | None = None

        self._press_root_x = 0
        self._press_root_y = 0
        self._win_start_x = 0
        self._win_start_y = 0
        self._dragged = False

        self.window = tk.Toplevel(master)
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)

        bg_color = TRANSPARENT_KEY if sys.platform == "win32" else "#0F172A"
        self.window.configure(bg=bg_color)
        if sys.platform == "win32":
            try:
                self.window.attributes("-transparentcolor", TRANSPARENT_KEY)
            except tk.TclError:
                bg_color = "#0F172A"
                self.window.configure(bg=bg_color)

        self._canvas = tk.Canvas(
            self.window,
            width=OVERLAY_SIZE,
            height=OVERLAY_SIZE,
            bg=bg_color,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self._canvas.pack(fill=tk.BOTH, expand=True)

        pad = 5
        self._ring_id = self._canvas.create_oval(
            pad,
            pad,
            OVERLAY_SIZE - pad,
            OVERLAY_SIZE - pad,
            fill="#1E293B",
            outline="#6366F1",
            width=4,
        )
        font_family = "Segoe UI" if sys.platform == "win32" else "Helvetica"
        self._label_id = self._canvas.create_text(
            OVERLAY_SIZE // 2,
            OVERLAY_SIZE // 2,
            text="AI",
            fill="#F8FAFC",
            font=(font_family, 13, "bold"),
        )
        # Small connection/status dot in top-right of the button
        self._dot_id = self._canvas.create_oval(
            OVERLAY_SIZE - 22,
            10,
            OVERLAY_SIZE - 10,
            22,
            fill="#94A3B8",
            outline="#0F172A",
            width=2,
        )

        self._canvas.bind("<ButtonPress-1>", self._on_press)
        self._canvas.bind("<B1-Motion>", self._on_motion)
        self._canvas.bind("<ButtonRelease-1>", self._on_release)

        self._place_initial(initial_x, initial_y)
        self.set_state("disconnected")
        self._schedule_keep_on_top()

    def _place_initial(self, initial_x: int | None, initial_y: int | None) -> None:
        screen_w = self._master.winfo_screenwidth()
        screen_h = self._master.winfo_screenheight()

        if initial_x is not None and initial_y is not None:
            x = self._clamp(initial_x, 0, max(0, screen_w - OVERLAY_SIZE))
            y = self._clamp(initial_y, 0, max(0, screen_h - OVERLAY_SIZE))
        else:
            x = max(0, screen_w - OVERLAY_SIZE - 24)
            y = max(0, screen_h - OVERLAY_SIZE - 96)

        self.window.geometry(f"{OVERLAY_SIZE}x{OVERLAY_SIZE}+{x}+{y}")

    @staticmethod
    def _clamp(value: int, low: int, high: int) -> int:
        return max(low, min(high, value))

    def _on_press(self, event: tk.Event) -> None:
        self._press_root_x = event.x_root
        self._press_root_y = event.y_root
        self._win_start_x = self.window.winfo_x()
        self._win_start_y = self.window.winfo_y()
        self._dragged = False
        # Subtle visual press feedback
        self._canvas.itemconfigure(self._ring_id, fill="#334155")

    def _on_motion(self, event: tk.Event) -> None:
        dx = event.x_root - self._press_root_x
        dy = event.y_root - self._press_root_y
        if not self._dragged and (abs(dx) >= DRAG_THRESHOLD_PX or abs(dy) >= DRAG_THRESHOLD_PX):
            self._dragged = True
        if self._dragged:
            screen_w = self._master.winfo_screenwidth()
            screen_h = self._master.winfo_screenheight()
            new_x = self._clamp(self._win_start_x + dx, 0, max(0, screen_w - OVERLAY_SIZE))
            new_y = self._clamp(self._win_start_y + dy, 0, max(0, screen_h - OVERLAY_SIZE))
            self.window.geometry(f"{OVERLAY_SIZE}x{OVERLAY_SIZE}+{new_x}+{new_y}")

    def _on_release(self, _event: tk.Event) -> None:
        self._apply_style()
        if self._dragged:
            if self._on_position_changed:
                self._on_position_changed(self.window.winfo_x(), self.window.winfo_y())
        else:
            self._on_tap()

    def set_state(self, state: str) -> None:
        self._state = state if state in STATE_STYLES else "idle"
        self._apply_style()
        if self._state in {"working", "connecting"}:
            self._start_pulse()
        else:
            self._stop_pulse()

    def _apply_style(self) -> None:
        style = STATE_STYLES.get(self._state, STATE_STYLES["idle"])
        ring_color = style["ring"]
        if self._state in {"working", "connecting"} and self._pulse_phase:
            ring_color = "#FDE68A" if self._state == "working" else "#BAE6FD"
        self._canvas.itemconfigure(self._ring_id, fill=style["fill"], outline=ring_color)
        self._canvas.itemconfigure(self._label_id, text=style["label"], fill=style["text"])
        self._canvas.itemconfigure(self._dot_id, fill=style["dot"])

    def _start_pulse(self) -> None:
        if self._pulse_job is not None:
            return
        self._tick_pulse()

    def _tick_pulse(self) -> None:
        if not self.window.winfo_exists():
            return
        self._pulse_phase = not self._pulse_phase
        self._apply_style()
        self._pulse_job = self.window.after(450, self._tick_pulse)

    def _stop_pulse(self) -> None:
        if self._pulse_job is not None:
            try:
                self.window.after_cancel(self._pulse_job)
            except tk.TclError:
                pass
            self._pulse_job = None
        self._pulse_phase = False

    def _schedule_keep_on_top(self) -> None:
        if not self.window.winfo_exists():
            return
        try:
            self.window.attributes("-topmost", True)
            self.window.lift()
        except tk.TclError:
            return
        self._keep_top_job = self.window.after(2000, self._schedule_keep_on_top)

    def bring_to_front(self) -> None:
        if self.window.winfo_exists():
            self.window.deiconify()
            self.window.attributes("-topmost", True)
            self.window.lift()

    def destroy(self) -> None:
        self._stop_pulse()
        if self._keep_top_job is not None:
            try:
                self.window.after_cancel(self._keep_top_job)
            except tk.TclError:
                pass
            self._keep_top_job = None
        if self.window.winfo_exists():
            self.window.destroy()
