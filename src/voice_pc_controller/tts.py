"""Non-blocking, interruptible native Text-to-Speech engine (Windows SAPI / macOS say)."""

from __future__ import annotations

import queue
import re
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from typing import Any

_CODE_BLOCK_RE = re.compile(r"```[\s\S]*?```")
_INLINE_CODE_RE = re.compile(r"`([^`]+)`")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_URL_RE = re.compile(r"https?://\S+")
_MD_SYMBOLS_RE = re.compile(r"[*_~#>]+")
_WHITESPACE_RE = re.compile(r"\s+")

MAX_SPEECH_CHARS = 1500


def clean_text_for_speech(text: str, max_chars: int = MAX_SPEECH_CHARS) -> str:
    """Strip markdown formatting and noisy URLs so spoken responses sound natural."""
    cleaned = text.strip()
    if not cleaned:
        return ""
    cleaned = _CODE_BLOCK_RE.sub(" ", cleaned)
    cleaned = _MD_LINK_RE.sub(r"\1", cleaned)
    cleaned = _INLINE_CODE_RE.sub(r"\1", cleaned)
    cleaned = _URL_RE.sub("link", cleaned)
    cleaned = _MD_SYMBOLS_RE.sub(" ", cleaned)
    cleaned = _WHITESPACE_RE.sub(" ", cleaned).strip()
    if len(cleaned) > max_chars:
        cleaned = cleaned[:max_chars].rsplit(" ", 1)[0].rstrip(".,;:") + "."
    return cleaned


def build_tts_command(
    *,
    rate: int = 1,
    platform: str | None = None,
) -> tuple[list[str], bool] | None:
    """Return (argv, expects_stdin) for the host OS TTS engine, or None if unavailable."""
    plat = platform or sys.platform
    clamped_rate = max(-10, min(10, int(rate)))

    if plat == "win32":
        ps_script = (
            "[Console]::InputEncoding = [System.Text.Encoding]::UTF8; "
            "Add-Type -AssemblyName System.Speech; "
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            f"$s.Rate = {clamped_rate}; "
            "$t = [Console]::In.ReadToEnd(); "
            "if (-not [string]::IsNullOrWhiteSpace($t)) { $s.Speak($t) }"
        )
        return (
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-WindowStyle",
                "Hidden",
                "-Command",
                ps_script,
            ],
            True,
        )

    if plat == "darwin":
        say_bin = shutil.which("say")
        if say_bin:
            # Map SAPI rate (-10..10) roughly to macOS words-per-minute (120..260)
            wpm = max(120, min(280, 185 + clamped_rate * 12))
            return ([say_bin, "-r", str(wpm)], True)
        return None

    for candidate in ("espeak-ng", "espeak"):
        bin_path = shutil.which(candidate)
        if bin_path:
            wpm = max(110, min(260, 175 + clamped_rate * 10))
            return ([bin_path, "-s", str(wpm), "--stdin"], True)
    return None


class SpeechEngine:
    """Background queued TTS player with immediate stop/interrupt support."""

    def __init__(
        self,
        *,
        enabled: bool = True,
        rate: int = 1,
        speaker_fn: Callable[[str, int], None] | None = None,
    ) -> None:
        self._enabled = enabled
        self._rate = max(-10, min(10, int(rate)))
        self._speaker_fn = speaker_fn
        self._queue: queue.Queue[str | None] = queue.Queue()
        self._lock = threading.Lock()
        self._active_proc: subprocess.Popen[Any] | None = None
        self._speaking_now = False
        self._last_spoke_at = 0.0
        self._closed = False
        self._thread = threading.Thread(
            target=self._worker,
            name="tts-speech-worker",
            daemon=True,
        )
        self._thread.start()

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def is_speaking(self) -> bool:
        """True while audio is playing, queued, or within a brief post-speech echo cooldown."""
        with self._lock:
            active = self._speaking_now or (
                self._active_proc is not None and self._active_proc.poll() is None
            )
            recent = (time.monotonic() - self._last_spoke_at) < 0.45
        return active or recent or not self._queue.empty()

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        if not self._enabled:
            self.stop()

    def set_rate(self, rate: int) -> None:
        self._rate = max(-10, min(10, int(rate)))

    def speak(self, text: str) -> None:
        """Queue text to be spoken out loud (no-op if disabled or empty after cleaning)."""
        if not self._enabled or self._closed:
            return
        cleaned = clean_text_for_speech(text)
        if not cleaned:
            return
        self._queue.put(cleaned)

    def stop(self) -> None:
        """Immediately silence active speech and clear any queued utterances."""
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break
        with self._lock:
            proc = self._active_proc
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                pass

    def shutdown(self) -> None:
        self._closed = True
        self.stop()
        self._queue.put(None)
        self._thread.join(timeout=2.0)

    def _worker(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                return
            if not self._enabled or self._closed:
                continue
            with self._lock:
                self._speaking_now = True
            try:
                if self._speaker_fn is not None:
                    self._speaker_fn(item, self._rate)
                else:
                    self._speak_native(item, self._rate)
            except Exception:
                # Never crash the worker thread if host audio/TTS fails temporarily.
                pass
            finally:
                with self._lock:
                    self._speaking_now = False
                    self._last_spoke_at = time.monotonic()

    def _speak_native(self, text: str, rate: int) -> None:
        built = build_tts_command(rate=rate)
        if built is None:
            return
        argv, _ = built
        popen_kwargs: dict[str, Any] = {
            "stdin": subprocess.PIPE,
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
        }
        if sys.platform == "win32":
            popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        proc = subprocess.Popen(argv, **popen_kwargs)
        with self._lock:
            self._active_proc = proc
        try:
            if proc.stdin is not None:
                proc.stdin.write(text.encode("utf-8"))
                proc.stdin.close()
            proc.wait()
        finally:
            with self._lock:
                if self._active_proc is proc:
                    self._active_proc = None
