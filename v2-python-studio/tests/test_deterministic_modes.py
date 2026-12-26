from __future__ import annotations

import unittest
from unittest.mock import patch

import numpy as np
from PySide6.QtGui import QImage, QPixmap

from aether.core.desktop_fill import CaptureError, capture_authorized_region, deterministic_refill_region
from aether.core.gpu_ir import make_cube_program, make_octahedron_program, make_pure_math_program
from aether.core.media import load_program_asset
from aether.core.native_gpu import render_3d
from aether.core.reference import compare_rgb, render_3d_reference
from tests.qt_env import app as _qt_app


class DesktopRefillTests(unittest.TestCase):
    def test_authorized_region_capture_synthetic_injected_and_refill_tiled(self) -> None:
        h, w = 96, 144
        yy = np.arange(h, dtype=np.float32)[:, None, None]
        xx = np.arange(w, dtype=np.float32)[None, :, None]
        rgb = np.empty((h, w, 3), dtype=np.uint8)
        rgb[..., 0] = np.clip(xx * 1.6 + yy * 0.2, 0, 255).astype(np.uint8)[..., 0]
        rgb[..., 1] = np.clip(yy * 2.4, 0, 255).astype(np.uint8)[..., 0]
        rgb[..., 2] = np.clip(220 - xx * 0.8 + yy * 0.3, 0, 255).astype(np.uint8)[..., 0]
        qimg = QImage(rgb.data, w, h, int(rgb.strides[0]), QImage.Format.Format_RGB888).copy()
        pixmap = QPixmap.fromImage(qimg)
        region = {"x": 110, "y": 140, "width": w, "height": h}
        grabbed = capture_authorized_region(region, grab=lambda: pixmap)
        self.assertEqual(grabbed.shape, (h, w, 3))
        self.assertEqual(grabbed.dtype, np.uint8)
        np.testing.assert_array_equal(grabbed, rgb)
        out, info = deterministic_refill_region(grabbed, tile_height=25)
        self.assertEqual(out.shape, (h, w, 3))
        self.assertEqual(info["tiles"], 4)
        self.assertEqual(info["pipeline"], "RGB24 -> BT.709 limited YUV444p -> C11 YUV444->RGB24")
        self.assertEqual(info["source"], "authorized_desktop_rect")
        kernel = info["kernel_vs_reference"]
        self.assertEqual((kernel["psnr_db"], kernel["mae"], kernel["pixel_match_percent"]), (None, 0.0, 100.0))
        self.assertGreater(info["original_rgb_roundtrip"]["psnr_db"], 45.0)
        self.assertLess(info["original_rgb_roundtrip"]["mae"], 1.0)
        # The deterministic refill can also resample exactly to the granted logical rectangle.
        scaled, sinfo = deterministic_refill_region(grabbed, target_width=108, target_height=72, tile_height=32)
        self.assertEqual(scaled.shape, (72, 108, 3))
        self.assertEqual(sinfo["tiles"], 3)
        self.assertIsNone(sinfo["original_rgb_roundtrip"])
        self.assertEqual(sinfo["kernel_vs_reference"]["mae"], 0.0)
        with self.assertRaises(CaptureError):
            capture_authorized_region({"x": 0, "y": 0, "width": 0, "height": 10}, grab=lambda: pixmap)
        with self.assertRaises(CaptureError):
            capture_authorized_region(region, grab=lambda: QPixmap())
        with self.assertRaises(CaptureError):
            deterministic_refill_region(np.zeros((0, 3, 3), np.uint8))


class DeterministicUiTests(unittest.TestCase):
    def test_window_controls_telemetry_and_three_view_modes(self) -> None:
        from aether.ui import main_window as mw
        from aether.ui.theme import apply_theme
        apply_theme(_qt_app)
        with patch.object(mw, "save_settings"):
            win = mw.AetherMainWindow()
            try:
                win.show()
                _qt_app.processEvents()
                self.assertIn("确定性", win.windowTitle())
                self.assertEqual(win.compute_combo.itemData(0), "tool")
                self.assertEqual([win.compute_combo.itemData(i) for i in range(win.compute_combo.count())], ["tool", "pure_math"])
                self.assertEqual(list(win.view_toggle._buttons.keys()), ["virtual", "reference", "split"])
                self.assertFalse(hasattr(win, "strategy_combo"))
                self.assertFalse(win.refill_btn.isEnabled())
                self.assertTrue(win.screen._mode in ("empty", "source"))
                asset = load_program_asset(make_cube_program(96, 72, 4))
                win._install_asset(asset)
                _qt_app.processEvents()
                self.assertEqual(win.asset.kind, "draw")
                self.assertEqual(win.screen._mode, "source")
                self.assertTrue(win.stage_meta.text().startswith("3D 渲染指令流 · 4 帧 · 96 × 72"))
                frame = render_3d(asset.program.frames[0])
                ref = render_3d_reference(asset.program.frames[0])
                metrics = compare_rgb(frame, ref)
                win._prepare_for_new_render()
                win.screen.set_live_frame(frame, 0)
                win._on_reference_ready(0, ref, metrics)
                _qt_app.processEvents()
                self.assertEqual((win.psnr_tile.value.text(), win.mae_tile.value.text(), win.match_tile.value.text()), ("∞", "0.000000", "100.00%"))
                self.assertIsNotNone(win.screen._ref_frame)
                for mode in ("reference", "split", "virtual"):
                    win.view_toggle.set_value(mode)
                    win._on_view_mode_changed(mode)
                    _qt_app.processEvents()
                    self.assertEqual(win.screen._view_mode, mode)
                    img = win.grab()
                    self.assertFalse(img.isNull())
                self.assertIsNotNone(win.screen._ref_frame)
                self.assertEqual(win.asset.task_count, 4)
            finally:
                win.close()
                _qt_app.processEvents()


if __name__ == "__main__":
    unittest.main()
