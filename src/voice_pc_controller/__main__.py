"""CLI entry point for the Local LLM PC Controller desktop app."""

from __future__ import annotations

import sys


def _enable_windows_dpi_awareness() -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            import ctypes

            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def main() -> None:
    _enable_windows_dpi_awareness()
    from voice_pc_controller.ui import ControllerApp

    app = ControllerApp()
    app.run()


if __name__ == "__main__":
    main()
