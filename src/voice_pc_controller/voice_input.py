"""Local multi-accent voice input engine using onnx-asr + sounddevice."""

from __future__ import annotations

import math
import queue
import re
import threading
from collections import deque
from collections.abc import Callable, Sequence
from typing import Any

SAMPLE_RATE = 16000
FRAME_SECONDS = 0.05  # 50 ms chunks = 800 samples at 16 kHz
FRAME_SAMPLES = int(SAMPLE_RATE * FRAME_SECONDS)

_NOISE_MARKER_RE = re.compile(r"^[\s.,!?;:\-–—'\"()\[\]]*$")
_BRACKET_TAG_RE = re.compile(r"\[[^\]]*\]|\([^)]*\)")


def compute_rms(samples: Sequence[float] | Any) -> float:
    """Compute root-mean-square amplitude for a 1-D float audio frame."""
    if hasattr(samples, "size"):
        if samples.size == 0:
            return 0.0
        # Fast NumPy path
        return float(math.sqrt(float((samples * samples).mean())))
    n = len(samples)
    if n == 0:
        return 0.0
    total = sum(float(x) * float(x) for x in samples)
    return math.sqrt(total / n)


def clean_transcript(text: str) -> str:
    """Normalize ASR output and discard empty or noise-only hallucinations."""
    cleaned = _BRACKET_TAG_RE.sub(" ", str(text or ""))
    cleaned = " ".join(cleaned.split()).strip()
    if not cleaned or _NOISE_MARKER_RE.match(cleaned):
        return ""
    return cleaned


class UtteranceSegmenter:
    """Energy-based Voice Activity Detector with pre-roll buffer and silence timeout."""

    def __init__(
        self,
        *,
        sample_rate: int = SAMPLE_RATE,
        frame_seconds: float = FRAME_SECONDS,
        threshold: float = 0.018,
        silence_seconds: float = 1.2,
        min_speech_seconds: float = 0.45,
        max_utterance_seconds: float = 20.0,
        pre_roll_seconds: float = 0.35,
    ) -> None:
        self.sample_rate = sample_rate
        self.frame_seconds = frame_seconds
        self.threshold = max(0.002, float(threshold))
        self.silence_frames = max(2, int(round(silence_seconds / frame_seconds)))
        self.min_speech_frames = max(1, int(round(min_speech_seconds / frame_seconds)))
        self.max_frames = max(10, int(round(max_utterance_seconds / frame_seconds)))
        pre_roll_frames = max(1, int(round(pre_roll_seconds / frame_seconds)))

        self._pre_roll: deque[Any] = deque(maxlen=pre_roll_frames)
        self._buffer: list[Any] = []
        self._in_speech = False
        self._speech_frames = 0
        self._silent_frames = 0

    @property
    def is_hearing_speech(self) -> bool:
        return self._in_speech

    def update_params(self, *, threshold: float, silence_seconds: float) -> None:
        self.threshold = max(0.002, float(threshold))
        self.silence_frames = max(2, int(round(silence_seconds / self.frame_seconds)))

    def reset(self) -> None:
        self._pre_roll.clear()
        self._buffer.clear()
        self._in_speech = False
        self._speech_frames = 0
        self._silent_frames = 0

    def push_frame(self, frame: Any) -> list[Any] | None:
        """Feed one audio frame. Returns list of buffered frames when an utterance finishes."""
        rms = compute_rms(frame)
        is_voiced = rms >= self.threshold

        if not self._in_speech:
            if is_voiced:
                self._in_speech = True
                self._buffer = [*self._pre_roll, frame]
                self._pre_roll.clear()
                self._speech_frames = 1
                self._silent_frames = 0
            else:
                self._pre_roll.append(frame)
            return None

        self._buffer.append(frame)
        if is_voiced:
            self._speech_frames += 1
            self._silent_frames = 0
        else:
            self._silent_frames += 1

        if self._silent_frames >= self.silence_frames or len(self._buffer) >= self.max_frames:
            completed = (
                list(self._buffer) if self._speech_frames >= self.min_speech_frames else None
            )
            self.reset()
            return completed

        return None


def load_asr_model(model_name: str) -> Any:
    """Load an onnx-asr model, preferring int8 quantization for fast CPU inference."""
    try:
        import onnx_asr
    except ImportError as exc:
        raise RuntimeError(
            "Voice input requires 'onnx-asr' and 'sounddevice'. "
            "Run .\\install_windows.ps1 or: uv sync"
        ) from exc

    try:
        return onnx_asr.load_model(model_name, quantization="int8")
    except Exception:
        # Fallback if a custom model does not publish an int8 ONNX variant
        return onnx_asr.load_model(model_name)


class VoiceInputEngine:
    """Continuous background microphone listener + local onnx-asr transcriber."""

    def __init__(
        self,
        *,
        model_name: str,
        enabled: bool = True,
        threshold: float = 0.018,
        silence_seconds: float = 1.2,
        on_transcript: Callable[[str], None],
        on_status: Callable[[str, str], None],
        should_pause: Callable[[], bool] | None = None,
    ) -> None:
        self._model_name = model_name
        self._enabled = enabled
        self._on_transcript = on_transcript
        self._on_status = on_status
        self._should_pause = should_pause or (lambda: False)

        self._segmenter = UtteranceSegmenter(
            threshold=threshold,
            silence_seconds=silence_seconds,
        )
        self._utterance_queue: queue.Queue[Any] = queue.Queue(maxsize=4)
        self._lock = threading.Lock()
        self._model: Any | None = None
        self._loaded_model_name: str | None = None
        self._stream: Any | None = None
        self._closed = False
        self._paused_reported = False
        self._hearing_reported = False

        self._worker_thread = threading.Thread(
            target=self._transcribe_worker,
            name="voice-input-worker",
            daemon=True,
        )
        self._worker_thread.start()

        if self._enabled:
            self.start()
        else:
            self._emit_status("off", "Mic off")

    @property
    def enabled(self) -> bool:
        return self._enabled

    def _emit_status(self, state: str, message: str) -> None:
        if not self._closed:
            self._on_status(state, message)

    def configure(
        self,
        *,
        model_name: str,
        threshold: float,
        silence_seconds: float,
    ) -> None:
        model_changed = model_name != self._model_name
        self._model_name = model_name
        self._segmenter.update_params(
            threshold=threshold,
            silence_seconds=silence_seconds,
        )
        if model_changed:
            with self._lock:
                self._model = None
                self._loaded_model_name = None
            if self._enabled:
                self.stop()
                self.start()

    def set_enabled(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == self._enabled:
            return
        self._enabled = enabled
        if enabled:
            self.start()
        else:
            self.stop()

    def start(self) -> None:
        self._enabled = True
        threading.Thread(
            target=self._start_background,
            name="voice-input-start",
            daemon=True,
        ).start()

    def _start_background(self) -> None:
        if not self._enabled or self._closed:
            return

        # 1. Load model once (downloads on first use if not cached)
        with self._lock:
            needs_load = self._model is None or self._loaded_model_name != self._model_name
            target_model = self._model_name

        if needs_load:
            self._emit_status("loading", f"Mic: Loading {target_model}...")
            try:
                loaded = load_asr_model(target_model)
            except Exception as exc:
                self._enabled = False
                self._emit_status("error", f"Mic unavailable: {exc}")
                return
            with self._lock:
                if self._closed or not self._enabled:
                    return
                self._model = loaded
                self._loaded_model_name = target_model

        # 2. Open 16 kHz mono microphone stream
        try:
            import sounddevice as sd
        except ImportError:
            self._enabled = False
            self._emit_status(
                "error",
                "Mic unavailable: 'sounddevice' not installed. Run .\\install_windows.ps1.",
            )
            return

        with self._lock:
            if self._stream is not None or not self._enabled or self._closed:
                return
            self._segmenter.reset()
            self._paused_reported = False
            self._hearing_reported = False
            try:
                stream = sd.InputStream(
                    samplerate=SAMPLE_RATE,
                    channels=1,
                    dtype="float32",
                    blocksize=FRAME_SAMPLES,
                    callback=self._audio_callback,
                )
                stream.start()
                self._stream = stream
            except Exception as exc:
                self._enabled = False
                self._emit_status("error", f"Mic error: {exc}")
                return

        self._emit_status("listening", "Mic: Listening")

    def stop(self) -> None:
        self._enabled = False
        self._close_stream()
        self._segmenter.reset()
        self._drain_queue()
        self._emit_status("off", "Mic off")

    def shutdown(self) -> None:
        self._closed = True
        self._enabled = False
        self._close_stream()
        self._drain_queue()
        try:
            self._utterance_queue.put_nowait(None)
        except queue.Full:
            pass
        self._worker_thread.join(timeout=2.0)

    def _close_stream(self) -> None:
        with self._lock:
            stream = self._stream
            self._stream = None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass

    def _drain_queue(self) -> None:
        while True:
            try:
                self._utterance_queue.get_nowait()
            except queue.Empty:
                break

    def _audio_callback(self, indata: Any, _frames: int, _time_info: Any, _status: Any) -> None:
        if not self._enabled or self._closed:
            return

        if self._should_pause():
            if self._segmenter.is_hearing_speech:
                self._segmenter.reset()
            self._hearing_reported = False
            if not self._paused_reported:
                self._paused_reported = True
                self._emit_status("paused", "Mic: Paused")
            return

        if self._paused_reported:
            self._paused_reported = False
            self._emit_status("listening", "Mic: Listening")

        mono = indata[:, 0].copy() if getattr(indata, "ndim", 1) > 1 else indata.copy()
        completed = self._segmenter.push_frame(mono)

        if self._segmenter.is_hearing_speech and not self._hearing_reported:
            self._hearing_reported = True
            self._emit_status("hearing", "Mic: Hearing you...")
        elif not self._segmenter.is_hearing_speech and self._hearing_reported and completed is None:
            self._hearing_reported = False
            self._emit_status("listening", "Mic: Listening")

        if completed is not None:
            self._hearing_reported = False
            try:
                self._utterance_queue.put_nowait(completed)
            except queue.Full:
                pass

    def _transcribe_worker(self) -> None:
        while True:
            frames = self._utterance_queue.get()
            if frames is None:
                return
            if not self._enabled or self._closed:
                continue

            with self._lock:
                model = self._model
            if model is None:
                continue

            self._emit_status("transcribing", "Mic: Transcribing...")
            try:
                import numpy as np

                waveform = np.concatenate(frames).astype(np.float32, copy=False)
                raw_text = model.recognize(waveform, sample_rate=SAMPLE_RATE)
                if isinstance(raw_text, list):
                    raw_text = " ".join(str(x) for x in raw_text)
                text = clean_transcript(str(raw_text))
                if text and self._enabled and not self._closed:
                    self._on_transcript(text)
            except Exception as exc:
                self._emit_status("error", f"Transcription error: {exc}")
                continue

            if self._enabled and not self._closed:
                if self._should_pause():
                    self._paused_reported = True
                    self._emit_status("paused", "Mic: Paused")
                else:
                    self._emit_status("listening", "Mic: Listening")
