from __future__ import annotations

import asyncio
import re
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from aether.config import AppSettings
from aether.core import engine as engine_module
from aether.core.ai_client import AIClientError, AIUsage, ModelReply
from aether.core.cache import list_disk_caches
from aether.core.engine import RenderEngine
from aether.core.gpu_ir import make_cube_program, make_pure_math_program
from aether.core.media import RenderAsset, load_program_asset
from aether.core.native_gpu import render_3d
from aether.core.schema import TOOL_DRAW, TOOL_MEDIA, TOOL_PURE_MATH
from tests.qt_env import app as _qt_app


class FakeModelClient:
    """Protocol-faithful async model double: returns deterministic tool-call envelopes, no network."""

    delay = 0.08
    fail_frames = False
    active = 0
    max_active = 0
    calls = 0
    lock = threading.Lock()

    def __init__(self, settings: AppSettings, on_event=None):
        self.settings = settings
        self.on_event = on_event

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return None

    @classmethod
    def _enter(cls) -> None:
        with cls.lock:
            cls.active += 1
            cls.calls += 1
            cls.max_active = max(cls.max_active, cls.active)

    @classmethod
    def _leave(cls) -> None:
        with cls.lock:
            cls.active -= 1

    @classmethod
    def reset(cls) -> None:
        cls.active = 0
        cls.max_active = 0
        cls.calls = 0
        cls.fail_frames = False
        cls.delay = 0.08

    @staticmethod
    def _usage(completion: int = 50) -> AIUsage:
        return AIUsage(prompt_tokens=100, completion_tokens=completion, reasoning_tokens=10, total_tokens=100 + completion, cost_cny=0.001, requests=1)

    async def compile_deterministic_tool(self, *, user_text: str, task_type: str = "GPU tool call") -> ModelReply:
        self._enter()
        try:
            await asyncio.sleep(self.delay)
            if self.fail_frames:
                raise AIClientError("模拟的 AI 网关失败", status=503, retryable=False)
            if "DRAW-CALL" in user_text:
                index = int(re.search(r"frame_index=(\d+)", user_text).group(1))
                width, height, gamma, cull = [int(x) for x in re.search(r"width=(\d+), height=(\d+), gamma_mode=(-?\d+), cull_mode=(-?\d+)", user_text).groups()]
                vc = int(re.search(r"vertex_count=(\d+)", user_text).group(1))
                tc, ic, lc = [int(x) for x in re.search(r"triangle_count=(\d+), index_count=(\d+), light_count=(\d+)", user_text).groups()]
                shading = re.search(r"shading=(\w+)", user_text).group(1)
                data = {"tool": TOOL_DRAW, "frame_index": index, "shading": shading, "vertex_count": vc, "triangle_count": tc,
                        "light_count": lc, "gamma_mode": gamma, "cull_mode": cull, "note": f"模拟工具解析第{index + 1}帧"}
            else:
                index = int(re.search(r"frame_index=(\d+)", user_text).group(1))
                w, h = [int(x) for x in re.search(r"width=(\d+), height=(\d+)", user_text).groups()]
                data = {"tool": TOOL_MEDIA, "frame_index": index, "pixel_format": "YUV444P", "color_space": "BT.709", "range": "limited",
                        "width": w, "height": h, "gamma": 1.0, "note": f"模拟媒体工具解析第{index + 1}帧"}
            return ModelReply(data=data, usage=self._usage(), latency=self.delay, model=self.settings.model)
        finally:
            self._leave()

    async def solve_pure_math(self, *, user_text: str, task_type: str = "Pure math raster") -> ModelReply:
        self._enter()
        try:
            await asyncio.sleep(self.delay)
            if self.fail_frames:
                raise AIClientError("模拟的 AI 网关失败", status=503, retryable=False)
            # The double plays the model's pure reasoning role: it emits pixels, not a tool call to C.
            pixels = render_3d(make_pure_math_program().frames[0]).tolist()
            data = {"tool": TOOL_PURE_MATH, "frame_index": 0, "screen_vertices": [[1, 1], [7, 1], [1, 6]], "pixels": pixels, "note": "模拟纯数学逐像素推理"}
            return ModelReply(data=data, usage=self._usage(2400), latency=self.delay, model=self.settings.model)
        finally:
            self._leave()


def _video_asset(frames: int = 8, w: int = 96, h: int = 64) -> RenderAsset:
    y = np.linspace(0, 1, h, dtype=np.float32)[:, None, None]
    x = np.linspace(0, 1, w, dtype=np.float32)[None, :, None]
    all_frames = []
    for i in range(frames):
        phase = i / max(1, frames)
        img = np.clip(0.12 + 0.7 * y + 0.35 * np.sin((x + phase) * 18.0) * 0.25, 0, 1)
        rgb = np.repeat(img, 3, axis=2).astype(np.float32)
        rgb[..., 0] = np.clip(rgb[..., 0] + 0.2 * phase, 0, 1)
        rgb[..., 2] = np.clip(rgb[..., 2] + 0.25 * (1 - y[..., 0]), 0, 1)
        all_frames.append((rgb * 255).astype(np.uint8))
    return RenderAsset(kind="video", name="unit.mp4", frames=all_frames, width=w, height=h, fps=8.0, output_fps=8.0,
                       duration=frames / 8.0, path="unit.mp4", source_frames=frames, source_width=w, source_height=h,
                       source_fps=8.0, fingerprint="unit")


class EngineTests(unittest.TestCase):
    def setUp(self) -> None:
        FakeModelClient.reset()
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "cache"
        self.root.mkdir(parents=True)
        self.settings = AppSettings(api_key="unit-key", base_url="http://unit.invalid/v1", model="unit-model",
                                    concurrency=3, cache_mode="disk", cache_dir=str(self.root), max_retries=0)
        self.patcher = patch.object(engine_module, "AetherModelClient", FakeModelClient)
        self.patcher.start()

    def tearDown(self) -> None:
        self.patcher.stop()
        self.tmp.cleanup()

    def _wait(self, engine: RenderEngine, predicate, timeout: float = 12.0) -> bool:
        end = time.time() + timeout
        while time.time() < end:
            _qt_app.processEvents()
            if predicate(engine.get_snapshot()):
                return True
            time.sleep(0.01)
        return False

    def _finish(self, engine: RenderEngine, timeout: float = 15.0) -> None:
        self._wait(engine, lambda s: s["status"] in ("completed", "failed", "cancelled"), timeout)
        if engine._worker is not None:
            engine._worker.join(2.0)
        _qt_app.processEvents()

    def test_disk_media_job_concurrency_reference_cache_and_events(self) -> None:
        engine = RenderEngine()
        notices = []
        engine.completed.connect(lambda payload: notices.append(payload))
        self.assertTrue(engine.start(_video_asset(8), self.settings))
        self.assertFalse(engine.start(_video_asset(8), self.settings))  # single-flight guard
        self._finish(engine)
        snap = engine.get_snapshot()
        self.assertEqual(snap["status"], "completed", snap.get("error"))
        self.assertEqual((snap["frames_done"], snap["total_frames"], snap["progress"]), (8, 8, 1.0))
        self.assertEqual(snap["title"], "unit.mp4")
        self.assertEqual((snap["compute_mode"], snap["asset_kind"]), ("tool", "video"))
        self.assertEqual(snap["usage"]["requests"], 8)
        self.assertEqual((FakeModelClient.calls, FakeModelClient.active), (8, 0))
        self.assertGreaterEqual(FakeModelClient.max_active, 2)
        self.assertLessEqual(FakeModelClient.max_active, 3)
        self.assertEqual(len(notices), 1)
        store = notices[0]["store"]
        manifest = notices[0]["manifest"]
        self.assertEqual(manifest["status"], "complete")
        self.assertEqual(manifest["look"]["title"], "unit.mp4")
        self.assertEqual(manifest["look"]["protocol"], "aether.gpu-ir/1")
        self.assertNotIn("palette_roles", manifest["look"])
        self.assertEqual(len(manifest["frames"]), 8)
        self.assertEqual(manifest["frames"][7]["metadata"]["note"], "模拟媒体工具解析第8帧")
        self.assertEqual(manifest["stats"]["workers_executed"], 3)
        self.assertEqual(manifest["stats"]["native_kernel_calls"], 8)
        self.assertEqual(manifest["stats"]["reference_render_calls"], 8)
        self.assertTrue(manifest["storage"]["reference_stored"])
        ms = manifest["stats"]["metrics_summary"]
        self.assertEqual(ms["frames"], 8)
        self.assertTrue(ms["psnr_db"] is None or ms["psnr_db"] >= 60.0)
        self.assertLessEqual(ms["mae"], 0.01)
        self.assertGreater(ms["pixel_match_percent"], 99.0)
        self.assertEqual(len(list_disk_caches(self.root)), 1)
        for i in range(8):
            self.assertEqual(store.get_frame(i).shape, (64, 96, 3))
            self.assertEqual(store.get_reference(i).shape, (64, 96, 3))
        self.assertEqual(snap["cache_bytes"], store.used_bytes)
        self.assertEqual(snap["cache_written"], 8)
        self.assertTrue(snap["metrics_summary"])

    def test_draw_tool_job_executes_real_c11_rasterizer(self) -> None:
        asset = load_program_asset(make_cube_program(64, 48, 4))
        engine = RenderEngine()
        engine.start(asset, self.settings.copy(concurrency=2))
        self._finish(engine)
        snap = engine.get_snapshot()
        self.assertEqual(snap["status"], "completed", snap.get("error"))
        self.assertEqual(snap["asset_kind"], "draw")
        self.assertEqual(snap["usage"]["requests"], 4)
        manifest = engine._last_manifest or {}
        trace = manifest["look"]["tool_trace"]
        self.assertEqual(len(trace), 4)
        self.assertTrue(all(t["tool"] == TOOL_DRAW for t in trace))
        self.assertTrue(all(t["executed_kernel"] == "aether_gpu_core!aether_render_3d" for t in trace))
        ms = manifest["stats"]["metrics_summary"]
        self.assertEqual(ms["frames"], 4)
        self.assertTrue(ms["psnr_db"] is None or ms["psnr_db"] >= 70.0)
        self.assertLess(ms["mae"], 0.01)
        self.assertGreater(ms["pixel_match_percent"], 99.9)
        for i in range(4):
            np.testing.assert_array_equal(engine.last_store.get_frame(i), render_3d(asset.program.frames[i]))

    def test_pause_settles_inflight_then_resume_completes(self) -> None:
        FakeModelClient.delay = 0.11
        engine = RenderEngine()
        engine.start(_video_asset(10), self.settings.copy(concurrency=2))
        self.assertTrue(self._wait(engine, lambda s: s["frames_done"] >= 1))
        engine.pause()
        self.assertEqual(engine.get_snapshot()["status"], "paused")
        self.assertTrue(self._wait(engine, lambda s: not any(x["state"] in ("thinking", "rendering") for x in s["slots"]), 5.0))
        held = engine.get_snapshot()["frames_done"]
        held_calls = FakeModelClient.calls
        time.sleep(0.34)
        _qt_app.processEvents()
        self.assertEqual(engine.get_snapshot()["status"], "paused")
        self.assertEqual(engine.get_snapshot()["frames_done"], held)
        self.assertEqual(FakeModelClient.calls, held_calls)
        engine.resume()
        self._finish(engine)
        self.assertEqual(engine.get_snapshot()["status"], "completed")
        self.assertEqual(engine.get_snapshot()["frames_done"], 10)
        self.assertGreater(engine.get_snapshot()["frames_done"], held)

    def test_cancel_aborts_inflight_and_removes_partial_cache(self) -> None:
        FakeModelClient.delay = 0.12
        engine = RenderEngine()
        engine.start(_video_asset(12), self.settings.copy(concurrency=3))
        self.assertTrue(self._wait(engine, lambda s: s["frames_done"] >= 1))
        engine.cancel()
        self._finish(engine)
        snap = engine.get_snapshot()
        self.assertEqual(snap["status"], "cancelled")
        self.assertEqual(snap["frames_done"] < 12, True)
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertFalse(engine.is_active)
        self.assertIsNone(engine.last_store)
        self.assertEqual(FakeModelClient.active, 0)

    def test_ai_failure_is_reported_and_partial_cache_cleaned(self) -> None:
        FakeModelClient.delay = 0.03
        FakeModelClient.fail_frames = True
        engine = RenderEngine()
        engine.start(_video_asset(5), self.settings.copy(concurrency=2))
        self._finish(engine)
        snap = engine.get_snapshot()
        self.assertEqual(snap["status"], "failed")
        self.assertIn("模拟的 AI 网关失败", snap["error"])
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertIsNone(engine.last_store)
        self.assertTrue(any(s["state"] == "error" for s in snap["slots"]))
        self.assertEqual(FakeModelClient.active, 0)

    def test_ram_mode_persists_no_frame_files_and_quota_fails_before_ai(self) -> None:
        engine = RenderEngine()
        engine.start(_video_asset(4, 48, 32), self.settings.copy(concurrency=2, cache_mode="ram", ram_limit_mb=64))
        self._finish(engine)
        snap = engine.get_snapshot()
        self.assertEqual(snap["status"], "completed", snap.get("error"))
        self.assertEqual(engine.last_store.mode, "ram")
        self.assertTrue(engine.last_store.with_reference)
        self.assertEqual(engine.last_store.written_refs, 4)
        self.assertGreater(engine.last_store.used_bytes, 0)
        self.assertEqual(list(self.root.iterdir()), [])
        FakeModelClient.reset()
        engine2 = RenderEngine()
        engine2.start(_video_asset(1, 960, 590), self.settings.copy(cache_mode="ram", ram_limit_mb=1))
        self._finish(engine2)
        snap2 = engine2.get_snapshot()
        self.assertEqual(snap2["status"], "failed")
        self.assertIn("超过安全上限", snap2["error"])
        self.assertEqual(snap2["usage"]["requests"], 0)
        self.assertEqual(FakeModelClient.calls, 0)

    def test_pure_math_mode_scores_ai_pixels_against_c_reference(self) -> None:
        asset = load_program_asset(make_pure_math_program())
        engine = RenderEngine()
        engine.start(asset, self.settings.copy(compute_mode="pure_math", concurrency=4, cache_mode="ram", ram_limit_mb=64))
        self._finish(engine)
        snap = engine.get_snapshot()
        self.assertEqual(snap["status"], "completed", snap.get("error"))
        self.assertEqual((snap["compute_mode"], snap["asset_kind"]), ("pure_math", "draw"))
        self.assertEqual(snap["usage"]["requests"], 1)
        m = snap["metrics_summary"]
        self.assertEqual((m["frames"], m["psnr_db"], m["mae"], m["pixel_match_percent"]), (1, None, 0.0, 100.0))
        manifest = engine._last_manifest or {}
        self.assertEqual(manifest["look"]["tool_trace"][0]["ai_rendered"], True)
        self.assertEqual(manifest["look"]["compute_mode"], "pure_math")
        np.testing.assert_array_equal(engine.last_store.get_frame(0), render_3d(asset.program.frames[0]))
        engine2 = RenderEngine()
        with self.assertRaises(ValueError):
            engine2.start(_video_asset(1), self.settings.copy(compute_mode="pure_math"))


if __name__ == "__main__":
    unittest.main()
