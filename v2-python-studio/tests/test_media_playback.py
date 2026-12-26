from __future__ import annotations

import os
import time
import unittest
from pathlib import Path

import numpy as np
from PySide6.QtCore import QEventLoop, QTimer

from aether.config import ROOT
from aether.core.cache import FrameStore
from aether.core.gpu_ir import make_cube_program, make_pure_math_program
from aether.core.media import MediaError, load_image, load_program_asset, load_video, make_contact_sheet
from aether.core.playback import CachedPlayback
from tests.qt_env import app as _qt_app


SAMPLES = ROOT / "assets" / "samples"


class MediaTests(unittest.TestCase):
    def test_load_demo_image_and_program_assets(self) -> None:
        image = load_image(SAMPLES / "lakeshore_dusk.jpg")
        self.assertEqual((image.kind, image.task_count, image.width, image.height), ("image", 1, 960, 590))
        self.assertEqual(image.frames[0].dtype, np.uint8)
        self.assertTrue(image.frames[0].flags.c_contiguous)
        self.assertEqual(len(image.frames[0].shape), 3)
        small = load_image(SAMPLES / "lakeshore_dusk.jpg", max_side=480)
        self.assertEqual((small.width, small.height, small.task_count), (480, 294, 1))
        math_asset = load_program_asset(make_pure_math_program())
        self.assertEqual((math_asset.kind, math_asset.task_count, math_asset.width, math_asset.height), ("draw", 1, 8, 6))
        self.assertTrue(math_asset.pure_math)
        self.assertEqual(math_asset.hero.shape, (6, 8, 3))
        cube = load_program_asset(make_cube_program(320, 240, 12))
        self.assertEqual((cube.kind, cube.task_count, cube.hero.shape), ("draw", 12, (240, 320, 3)))
        self.assertTrue(cube.fingerprint)
        with self.assertRaises(MediaError):
            load_program_asset(None)
        with self.assertRaises(MediaError):
            load_image(SAMPLES / "missing.jpg")

    def test_load_video_duration_and_uniform_sampling(self) -> None:
        full = load_video(SAMPLES / "lakeshore_breathing.mp4", max_frames=36)
        self.assertEqual(full.task_count, 16)
        self.assertAlmostEqual(full.output_fps, 10.0, places=2)
        self.assertAlmostEqual(full.duration, 1.6, places=2)
        self.assertFalse(full.sampled)
        sampled = load_video(SAMPLES / "lakeshore_breathing.mp4", max_frames=5)
        self.assertEqual(sampled.task_count, 5)
        self.assertTrue(sampled.sampled)
        self.assertTrue(5 <= sampled.source_frames <= 16)
        self.assertAlmostEqual(sampled.duration, sampled.task_count / sampled.output_fps, places=2)
        self.assertAlmostEqual(sampled.duration, 1.6, delta=0.25)
        for frame in sampled.frames:
            self.assertEqual(frame.shape, (sampled.height, sampled.width, 3))
        sheet = make_contact_sheet(full.frames, 6, 120)
        self.assertEqual(sheet.shape[2], 3)
        self.assertEqual(sheet.dtype, np.uint8)


class PlaybackTests(unittest.TestCase):
    def _wait(self, ms: int) -> None:
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()

    def _setup(self, fps: float = 20.0, n: int = 6, loop_flag: bool = True) -> tuple[CachedPlayback, FrameStore]:
        store = FrameStore("ram", "play", Path("unused"), 64, 36, n, ram_limit_bytes=10_000_000)
        frames = []
        for i in range(n):
            arr = np.zeros((36, 64, 3), dtype=np.uint8)
            arr[:] = (i * 37 % 255, i * 17 % 255, 220 - i * 9)
            frames.append(arr)
            store.put_frame(i, arr)
        store.finalized = True
        manifest = {"asset": {"fps": fps, "frames": n}, "frames": []}
        playback = CachedPlayback()
        seen: list[int] = []
        playback.frameChanged.connect(lambda idx, fr: seen.append(idx))
        playback.load(store, manifest)
        playback._test_seen = seen  # type: ignore[attr-defined]
        playback.set_loop(loop_flag)
        return playback, store

    def test_load_and_zero_ai_playback_advances_and_pauses(self) -> None:
        playback, _ = self._setup(fps=20.0, n=12)
        seen: list[int] = playback._test_seen  # type: ignore[attr-defined]
        self.assertEqual(seen, [0])
        self.assertFalse(playback.is_playing)
        playback.play()
        self.assertTrue(playback.is_playing)
        self._wait(280)
        self.assertGreaterEqual(len(seen), 3)
        self.assertGreater(len(set(seen)), 1)
        self.assertTrue(all(0 <= i < 12 for i in seen))
        playback.pause()
        self.assertFalse(playback.is_playing)
        held = playback.snapshot()["index"]
        self._wait(160)
        self.assertEqual(playback.snapshot()["index"], held)

    def test_seek_step_loop_and_finish(self) -> None:
        playback, _ = self._setup(fps=25.0, n=5, loop_flag=False)
        playback.seek(4)
        self.assertEqual(playback.snapshot()["index"], 4)
        playback.step(-1)
        self.assertEqual(playback.snapshot()["index"], 3)
        playback.step(1)
        self.assertEqual(playback.snapshot()["index"], 4)
        playback.play()
        self._wait(120)
        self.assertFalse(playback.is_playing)
        self.assertTrue(playback.snapshot()["ended"])
        playback.seek(0)
        playback.play()
        self._wait(100)
        self.assertTrue(playback.snapshot()["playing"])
        playback.stop()
        self.assertFalse(playback.is_playing)
        self.assertEqual(playback.snapshot()["index"], 0)


if __name__ == "__main__":
    unittest.main()
