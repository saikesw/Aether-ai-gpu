"""Zero-AI, zero-GPU video playback directly from cached uint8 RGB arrays."""

from __future__ import annotations

import time
import traceback
from typing import Any

from PySide6.QtCore import QObject, QTimer, Qt, Signal

from .cache import CacheError, FrameStore


class CachedPlayback(QObject):
    """A small, deterministic transport clock. It only reads FrameStore frames."""

    frameChanged = Signal(int, object)
    stateChanged = Signal(dict)
    error = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._tick)
        self._store: FrameStore | None = None
        self._manifest: dict[str, Any] = {}
        self._total = 0
        self._fps = 1.0
        self._index = 0
        self._playing = False
        self._loop = True
        self._anchor = 0.0
        self._ended = False
        self._source = ""
        self._read_count = 0

    @property
    def store(self) -> FrameStore | None:
        return self._store

    @property
    def is_playing(self) -> bool:
        return self._playing

    @property
    def total_frames(self) -> int:
        return self._total

    def load(self, store: FrameStore, manifest: dict[str, Any]) -> None:
        self._timer.stop()
        self._store = store
        self._manifest = manifest
        asset = manifest.get("asset") or {}
        self._total = store.total_frames
        self._fps = max(0.25, float(asset.get("fps") or 1.0))
        self._index = 0
        self._playing = False
        self._ended = False
        self._read_count = 0
        self._source = "ram" if store.mode == "ram" else "disk"
        self._emit_frame()
        self._emit_state()

    def unload(self) -> None:
        self._timer.stop()
        self._playing = False
        self._store = None
        self._manifest = {}
        self._total = 0
        self._index = 0
        self._ended = False
        self._emit_state()

    def play(self) -> None:
        if self._store is None or self._total <= 0:
            return
        if self._playing:
            return
        if self._ended:
            self._index = 0
            self._ended = False
            self._emit_frame()
        self._ended = False
        self._anchor = time.perf_counter() - self._index / self._fps
        self._playing = True
        self._timer.start(max(8, int(1000.0 / max(1.0, self._fps)) // 2 or 8))
        self._emit_state()

    def pause(self) -> None:
        if not self._playing:
            return
        self._playing = False
        self._timer.stop()
        self._emit_state()

    def toggle(self) -> None:
        if self._playing:
            self.pause()
        else:
            self.play()

    def stop(self) -> None:
        self._timer.stop()
        self._playing = False
        self._ended = False
        if self._store is not None and self._total:
            self._index = 0
            self._emit_frame()
        self._emit_state()

    def seek(self, index: int) -> None:
        if self._store is None or self._total <= 0:
            return
        self._index = max(0, min(self._total - 1, int(index)))
        self._ended = False
        if self._playing:
            self._anchor = time.perf_counter() - self._index / self._fps
        self._emit_frame()
        self._emit_state()

    def step(self, delta: int) -> None:
        if self._store is None or self._total <= 0:
            return
        if self._playing:
            self.pause()
        self.seek((self._index + delta) % self._total)

    def set_loop(self, enabled: bool) -> None:
        self._loop = bool(enabled)
        self._emit_state()

    def _tick(self) -> None:
        if not self._playing or self._store is None:
            return
        elapsed = time.perf_counter() - self._anchor
        index = int(elapsed * self._fps)
        if index >= self._total:
            if self._total == 1:
                self._timer.stop()
                self._playing = False
                self._ended = True
                self._emit_state()
                return
            if self._loop:
                # Keep the transport phase continuous across loops.
                loops = index // self._total
                index = index % self._total
                self._anchor += loops * self._total / self._fps
            else:
                self._timer.stop()
                self._playing = False
                self._ended = True
                self._index = self._total - 1
                self._emit_frame()
                self._emit_state()
                return
        if index != self._index:
            self._index = index
            self._emit_frame()
            self._emit_state()

    def _emit_frame(self) -> None:
        if self._store is None:
            return
        try:
            frame = self._store.get_frame(self._index)
        except (CacheError, OSError) as exc:
            self._timer.stop()
            self._playing = False
            self.error.emit(str(exc))
            self._emit_state()
            return
        self._read_count += 1
        self.frameChanged.emit(self._index, frame)

    def snapshot(self) -> dict[str, Any]:
        return {
            "loaded": self._store is not None, "playing": self._playing, "index": self._index,
            "total": self._total, "fps": self._fps, "loop": self._loop,
            "ended": self._ended, "source": self._source, "reads": self._read_count,
            "progress": (self._index + (1 if self._total == 1 else 0)) / max(1, self._total),
        }

    def _emit_state(self) -> None:
        self.stateChanged.emit(self.snapshot())
