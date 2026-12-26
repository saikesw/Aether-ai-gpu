from __future__ import annotations

import time
import unittest

import numpy as np
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QWidget

from aether.core.overlay import TakeoverController
from tests.qt_env import app as _qt_app


class OverlaySafetyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.main = QWidget()
        self.main.resize(420, 260)
        self.main.show()
        self._process(80)
        self.controller = TakeoverController(self.main)
        self.notices: list[tuple[str, str]] = []
        self.states: list[dict] = []
        self.controller.notification.connect(lambda message, level: self.notices.append((message, level)))
        self.controller.stateChanged.connect(lambda state: self.states.append(dict(state)))

    def tearDown(self) -> None:
        try:
            self.controller.shutdown()
            self.main.close()
            self._process(40)
        except Exception:
            pass

    def _process(self, ms: int = 60) -> None:
        end = time.time() + ms / 1000.0
        while time.time() < end:
            _qt_app.processEvents()
            time.sleep(0.005)

    def _frame(self, value: int = 90) -> np.ndarray:
        arr = np.empty((90, 160, 3), dtype=np.uint8)
        arr[..., 0] = value
        arr[..., 1] = 60
        arr[..., 2] = 220
        return arr

    def _drag(self, selector, start: QPoint, end: QPoint) -> None:
        QTest.mousePress(selector, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
        QTest.mouseMove(selector, end, 15)
        QTest.mouseRelease(selector, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, end)
        self._process(60)

    def test_default_is_never_taken_over_and_no_cache_is_rejected(self) -> None:
        snap = self.controller.snapshot()
        self.assertFalse(snap["active"])
        self.assertIsNone(snap["region"])
        self.assertFalse(self.controller.overlay.isVisible())
        self.controller.request_selection()
        self.assertFalse(self.controller.active)
        self.assertIsNone(self.controller._selector)
        self.assertTrue(self.notices)
        self.assertIn("提前渲染并缓存", self.notices[-1][0])

    def test_manual_drag_then_explicit_confirm_grants_exact_rect_and_delivers_frames(self) -> None:
        self.controller.set_frame(0, self._frame(90))
        self.controller.request_selection()
        selector = self.controller._selector
        self.assertIsNotNone(selector)
        self._process(120)
        # Merely opening the selector must not grant anything.
        self.assertFalse(self.controller.active)
        self.assertFalse(self.controller.overlay.isVisible())
        self._drag(selector, QPoint(50, 45), QPoint(350, 230))
        self.assertIsNotNone(selector._selection)
        local = QRect(selector._selection)
        # Dragging alone still does not take over; only the explicit confirm click does.
        self.assertFalse(self.controller.active)
        self.assertTrue(selector._confirm_rect.isValid())
        QTest.mouseClick(selector, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, selector._confirm_rect.center())
        self._process(160)
        snap = self.controller.snapshot()
        expected = QRect(local.topLeft() + selector._origin, local.size())
        self.assertTrue(snap["active"])
        self.assertEqual((snap["region"]["x"], snap["region"]["y"], snap["region"]["width"], snap["region"]["height"]),
                         (expected.x(), expected.y(), expected.width(), expected.height()))
        overlay = self.controller.overlay
        self.assertTrue(overlay.isVisible())
        self.assertEqual(overlay.geometry(), expected)
        self.assertTrue(overlay.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents))
        self.assertTrue(bool(overlay.windowFlags() & Qt.WindowType.WindowTransparentForInput))
        self.assertTrue(bool(overlay.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus))
        self.assertIsNotNone(overlay.current_image())
        self.assertEqual((overlay.current_image().width(), overlay.current_image().height()), (160, 90))
        deliveries = snap["deliveries"]
        self.controller.set_frame(1, self._frame(170))
        self.assertEqual(self.controller.snapshot()["deliveries"], deliveries + 1)
        self.assertEqual(self.controller.snapshot()["frame_index"], 1)
        self.controller.release_to_gpu(manual=True)
        self._process(60)
        self.assertFalse(self.controller.active)
        self.assertFalse(overlay.isVisible())
        self.assertIsNone(overlay.current_image())

    def test_cancel_with_escape_never_grants(self) -> None:
        self.controller.set_frame(0, self._frame())
        self.controller.request_selection()
        selector = self.controller._selector
        self._process(100)
        QTest.keyClick(selector, Qt.Key.Key_Escape)
        self._process(100)
        self.assertFalse(self.controller.active)
        self.assertFalse(self.controller.overlay.isVisible())
        self.assertIsNone(self.controller._selector)
        self.assertIn("没有接管", self.controller.snapshot()["reason"])

    def test_bounds_gate_rejects_taskbar_or_out_of_desktop_rect(self) -> None:
        self.controller.set_frame(0, self._frame())
        available = self.controller._overlay.screen().availableGeometry() if self.controller._overlay.screen() else QRect(0, 0, 800, 600)
        invalid = {"x": max(0, available.right() - 80), "y": available.bottom() - 30, "width": 180, "height": 100}
        self.controller._on_region_confirmed(invalid)
        self._process(40)
        self.assertFalse(self.controller.active)
        self.assertFalse(self.controller.overlay.isVisible())
        self.assertTrue(any(level == "error" for _, level in self.notices))
        invalid_negative = {"x": -20, "y": -10, "width": 180, "height": 120}
        self.controller._on_region_confirmed(invalid_negative)
        self._process(40)
        self.assertFalse(self.controller.active)

    def test_minimize_immediately_releases_and_restore_does_not_regrant(self) -> None:
        self.controller.set_frame(0, self._frame())
        self.controller.request_selection()
        selector = self.controller._selector
        self._process(100)
        self._drag(selector, QPoint(40, 36), QPoint(300, 210))
        QTest.mouseClick(selector, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, selector._confirm_rect.center())
        self._process(130)
        self.assertTrue(self.controller.active)
        self.assertTrue(self.controller.overlay.isVisible())
        self.main.showMinimized()
        self._process(220)
        self.assertFalse(self.controller.active)
        self.assertFalse(self.controller.overlay.isVisible())
        self.assertIsNone(self.controller.snapshot()["region"])
        self.assertIn("最小化", self.controller.snapshot()["reason"])
        self.assertIn("最小化", self.notices[-1][0])
        self.main.showNormal()
        self._process(220)
        self.assertFalse(self.controller.active)
        self.assertFalse(self.controller.overlay.isVisible())

    def test_frames_are_ignored_until_manual_grant(self) -> None:
        self.controller.set_frame(0, self._frame(20))
        self.controller.set_frame(1, self._frame(200))
        self.assertFalse(self.controller.overlay.isVisible())
        self.assertIsNone(self.controller.overlay.current_image())
        self.assertFalse(self.controller.active)


if __name__ == "__main__":
    unittest.main()
