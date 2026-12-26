"""Explicit, revocable, mouse-transparent takeover of a user-selected desktop rectangle.

This is an application-level software presentation layer. It does not hook DWM,
DirectX or a display driver. A grant only exists after a drag-selected region is
confirmed in the selector, and it is revoked the instant the studio minimizes.
"""

from __future__ import annotations

import ctypes
import sys
import time
from typing import Any

import numpy as np
from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor, QFont, QFontMetrics, QGuiApplication, QImage, QKeyEvent, QLinearGradient,
    QMouseEvent, QPainter, QPainterPath, QPen, QRadialGradient,
)
from PySide6.QtWidgets import QWidget


ACCENT = QColor("#36E7FF")
ACCENT_BLUE = QColor("#4C8DFF")
VIOLET = QColor("#9B7BFF")
INK = QColor("#F2F8FF")
MUTED = QColor("#8FA6C0")


def _font(size: int, weight: int = 400, family: str = "Microsoft YaHei UI") -> QFont:
    f = QFont(family)
    f.setPixelSize(size)
    f.setWeight(QFont.Weight(weight))
    f.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    return f


def _rounded_path(rect: QRectF, radius: float) -> QPainterPath:
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    return path


class RegionSelector(QWidget):
    """Full work-area drag selector. Taskbar / reserved desktop areas are unreachable."""

    confirmed = Signal(object)
    cancelled = Signal()

    MIN_W = 96
    MIN_H = 64

    def __init__(self) -> None:
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        screen = QGuiApplication.primaryScreen()
        self._screen = screen
        self._available: QRect = screen.availableGeometry() if screen else QRect(0, 0, 1280, 720)
        self._origin = self._available.topLeft()
        self.setGeometry(self._available)
        self._start: QPoint | None = None
        self._end: QPoint | None = None
        self._dragging = False
        self._selection: QRect | None = None
        self._confirm_rect = QRect()
        self._cancel_rect = QRect()
        self._hover_confirm = False
        self._hover_cancel = False
        self._entered_at = time.perf_counter()
        self.setWindowTitle("AETHER 屏幕坐标选区")

    def showEvent(self, event: Any) -> None:
        super().showEvent(event)
        self.raise_()
        self.activateWindow()
        self.setFocus(Qt.FocusReason.ActiveWindowFocusReason)

    # ------------------------------------------------------------------ geometry helpers
    def _clamp(self, point: QPoint) -> QPoint:
        x = max(0, min(self.width() - 1, point.x()))
        y = max(0, min(self.height() - 1, point.y()))
        return QPoint(x, y)

    def _current_rect(self) -> QRect | None:
        if self._start is None or self._end is None:
            return None
        rect = QRect(self._start, self._end).normalized()
        rect = rect.intersected(self.rect())
        if rect.width() < self.MIN_W or rect.height() < self.MIN_H:
            return None
        return rect

    def _layout_hud(self, sel: QRect) -> tuple[QRect, QRect, QRect]:
        card_w, card_h = 394, 118
        x = max(16, min(self.width() - card_w - 16, sel.right() - card_w + 1))
        below = sel.bottom() + 16
        above = sel.top() - card_h - 16
        bottom_limit = self.height() - card_h - 16
        if below <= bottom_limit:
            y = below
        elif above >= 112:
            y = above
        else:
            # Selection occupies almost the whole work area: dock the HUD inside its lower edge.
            y = max(112, min(bottom_limit, sel.bottom() - card_h - 12))
        card = QRect(x, y, card_w, card_h)
        cancel = QRect(x + 16, y + card_h - 42, 102, 30)
        confirm = QRect(x + 128, y + card_h - 42, 184, 30)
        return card, confirm, cancel

    # ------------------------------------------------------------------ input
    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        pos = event.position().toPoint()
        if self._selection is not None and self._confirm_rect.contains(pos):
            self._confirm()
            return
        if self._selection is not None and self._cancel_rect.contains(pos):
            self._cancel()
            return
        self._start = self._clamp(pos)
        self._end = self._start
        self._dragging = True
        self._selection = None
        self._confirm_rect = QRect()
        self._cancel_rect = QRect()
        self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        pos = event.position().toPoint()
        if self._dragging and self._start is not None:
            self._end = self._clamp(pos)
            self._selection = self._current_rect()
            if self._selection is not None:
                _, self._confirm_rect, self._cancel_rect = self._layout_hud(self._selection)
            self.update()
            return
        hover_confirm = self._selection is not None and self._confirm_rect.contains(pos)
        hover_cancel = self._selection is not None and self._cancel_rect.contains(pos)
        if hover_confirm != self._hover_confirm or hover_cancel != self._hover_cancel:
            self._hover_confirm = hover_confirm
            self._hover_cancel = hover_cancel
            self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton or not self._dragging:
            return
        self._dragging = False
        self._end = self._clamp(event.position().toPoint())
        self._selection = self._current_rect()
        if self._selection is not None:
            _, self._confirm_rect, self._cancel_rect = self._layout_hud(self._selection)
        self.update()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        # Double-clicking the confirm affordance also counts as an explicit click.
        if self._selection is not None and self._confirm_rect.contains(event.position().toPoint()):
            self._confirm()
        else:
            super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self._cancel()
        elif event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._confirm()
        else:
            super().keyPressEvent(event)

    def closeEvent(self, event: Any) -> None:
        if self._selection is not None and not self._confirmed:
            pass
        super().closeEvent(event)

    _confirmed = False

    def _confirm(self) -> None:
        if self._confirmed or self._selection is None:
            return
        local = self._current_rect()
        if local is None:
            return
        global_rect = QRect(local.topLeft() + self._origin, local.size())
        # Final safety gate: never grant a rectangle touching reserved/taskbar area.
        available = self._screen.availableGeometry() if self._screen else self._available
        if not available.contains(global_rect):
            self._selection = None
            self.update()
            return
        self._confirmed = True
        self.confirmed.emit({
            "x": global_rect.x(), "y": global_rect.y(), "width": global_rect.width(), "height": global_rect.height(),
            "screen": self._screen.name() if self._screen else "primary",
            "available_x": available.x(), "available_y": available.y(),
            "available_width": available.width(), "available_height": available.height(),
        })
        self.close()

    def _cancel(self) -> None:
        if self._confirmed:
            return
        self._confirmed = True
        self.cancelled.emit()
        self.close()

    # ------------------------------------------------------------------ painting
    def paintEvent(self, event: Any) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        w, h = self.width(), self.height()
        # Frosted dim layer (the desktop remains readable beneath it).
        p.fillRect(self.rect(), QColor(3, 7, 16, 154))
        p.setPen(QPen(QColor(115, 160, 220, 18), 1))
        for x in range(0, w, 56):
            p.drawLine(x, 0, x, h)
        for y in range(0, h, 56):
            p.drawLine(0, y, w, y)

        sel = self._selection
        if sel is not None:
            p.fillRect(sel, QColor(54, 231, 255, 20))
            # Soft outer halo then crisp edge.
            p.setPen(QPen(QColor(54, 231, 255, 55), 7))
            p.drawRect(sel.adjusted(2, 2, -2, -2))
            p.setPen(QPen(ACCENT, 2))
            p.drawRect(sel.adjusted(0, 0, -1, -1))
            # Luminous corner brackets.
            p.setPen(QPen(QColor("#E8FBFF"), 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            L = min(26, sel.width() // 4, sel.height() // 4)
            for cx, cy, dx, dy in ((sel.left(), sel.top(), 1, 1), (sel.right(), sel.top(), -1, 1),
                                   (sel.left(), sel.bottom(), 1, -1), (sel.right(), sel.bottom(), -1, -1)):
                p.drawLine(cx, cy, cx + dx * L, cy)
                p.drawLine(cx, cy, cx, cy + dy * L)
            # Center accent cross.
            c = sel.center()
            p.setPen(QPen(QColor(232, 251, 255, 160), 1))
            p.drawLine(c.x() - 8, c.y(), c.x() + 8, c.y())
            p.drawLine(c.x(), c.y() - 8, c.x(), c.y() + 8)

        self._paint_header(p, w)
        if sel is not None:
            self._paint_hud(p, sel)
        else:
            self._paint_idle_hint(p, w, h)
        p.end()

    def _paint_header(self, p: QPainter, w: int) -> None:
        bw = min(680, w - 40)
        rect = QRectF((w - bw) / 2.0, 26, bw, 74)
        path = _rounded_path(rect, 19)
        grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
        grad.setColorAt(0.0, QColor(15, 27, 47, 244))
        grad.setColorAt(1.0, QColor(13, 20, 43, 244))
        p.fillPath(path, grad)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(80, 205, 255, 75), 1))
        p.drawPath(path)
        # Orb icon
        cx, cy = rect.left() + 36, rect.center().y()
        halo = QRadialGradient(QPointF(cx, cy), 22)
        halo.setColorAt(0.0, QColor(54, 231, 255, 160))
        halo.setColorAt(1.0, QColor(54, 231, 255, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(halo)
        p.drawEllipse(QPointF(cx, cy), 22, 22)
        p.setBrush(QColor("#07172A"))
        p.setPen(QPen(ACCENT, 2))
        p.drawEllipse(QPointF(cx, cy), 12, 12)
        p.setBrush(QColor("#E8FBFF"))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(cx, cy), 3.2, 3.2)
        p.setPen(QColor("#EFF7FF"))
        p.setFont(_font(19, 600))
        p.drawText(QRectF(rect.left() + 68, rect.top() + 12, bw - 92, 28), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   "选择由 AI 虚拟显卡接管的屏幕区域")
        p.setPen(QColor("#88A2BE"))
        p.setFont(_font(12, 400))
        p.drawText(QRectF(rect.left() + 69, rect.top() + 41, bw - 94, 22), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   "拖动框选  ·  仅可授权当前可用桌面  ·  不覆盖任务栏  ·  Esc 取消")

    def _paint_idle_hint(self, p: QPainter, w: int, h: int) -> None:
        text = "按住鼠标左键，框选要交给 AI 虚拟显卡渲染的区域"
        p.setFont(_font(15, 500))
        fm = QFontMetrics(p.font())
        tw = fm.horizontalAdvance(text) + 64
        rect = QRectF((w - tw) / 2.0, h - 100, tw, 46)
        path = _rounded_path(rect, 23)
        p.fillPath(path, QColor(10, 20, 36, 214))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(70, 150, 210, 90), 1))
        p.drawPath(path)
        p.setPen(QColor("#C8D9EB"))
        p.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)

    def _paint_hud(self, p: QPainter, sel: QRect) -> None:
        card, confirm, cancel = self._layout_hud(sel)
        self._confirm_rect, self._cancel_rect = confirm, cancel
        path = _rounded_path(QRectF(card), 16)
        grad = QLinearGradient(QPointF(card.left(), card.top()), QPointF(card.right(), card.bottom()))
        grad.setColorAt(0.0, QColor(15, 28, 48, 246))
        grad.setColorAt(1.0, QColor(12, 19, 40, 246))
        p.fillPath(path, grad)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(54, 231, 255, 92), 1))
        p.drawPath(path)
        # Coordinates readout
        gx = sel.x() + self._origin.x()
        gy = sel.y() + self._origin.y()
        p.setPen(QColor("#6E8CA8"))
        p.setFont(_font(10, 600, "Space Grotesk"))
        p.drawText(QRectF(card.left() + 16, card.top() + 10, 220, 16), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   "SELECTED DESKTOP RECT")
        p.setPen(QColor("#EAF9FF"))
        p.setFont(_font(20, 600, "JetBrains Mono"))
        p.drawText(QRectF(card.left() + 16, card.top() + 27, 230, 28), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   f"X {gx:>4}   Y {gy:>4}")
        p.setPen(QColor("#8CF3FF"))
        p.setFont(_font(17, 600, "JetBrains Mono"))
        p.drawText(QRectF(card.right() - 164, card.top() + 27, 148, 28), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                   f"{sel.width()} × {sel.height()}")
        # Confirm gradient button
        if not self._confirmed:
            cpath = _rounded_path(QRectF(confirm), 10)
            cg = QLinearGradient(QPointF(confirm.left(), confirm.top()), QPointF(confirm.right(), confirm.top()))
            cg.setColorAt(0.0, QColor("#5BF0FF") if self._hover_confirm else QColor("#3BDDF4"))
            cg.setColorAt(1.0, QColor("#5E9BFF") if self._hover_confirm else QColor("#3E8EFF"))
            p.fillPath(cpath, cg)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QColor("#031423"))
            p.setFont(_font(13, 700))
            p.drawText(confirm, Qt.AlignmentFlag.AlignCenter, "确认授权接管  ⏎")
            # Cancel ghost button
            kpath = _rounded_path(QRectF(cancel), 10)
            p.fillPath(kpath, QColor(255, 110, 135, 30) if self._hover_cancel else QColor(146, 169, 196, 18))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(255, 130, 150, 140) if self._hover_cancel else QColor(135, 155, 180, 70), 1))
            p.drawPath(kpath)
            p.setPen(QColor("#FFB1BE") if self._hover_cancel else QColor("#B9CADD"))
            p.setFont(_font(12, 600))
            p.drawText(cancel, Qt.AlignmentFlag.AlignCenter, "取消  Esc")
            p.setPen(QColor("#5D7894"))
            p.setFont(_font(10, 400))
            p.drawText(QRectF(card.left() + 16, card.top() + 56, card.width() - 32, 16),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                       "仅此坐标范围在您确认后交由本应用软件送显")


class TakeoverOverlay(QWidget):
    """Topmost, mouse-transparent, software-painted frame window for a granted rectangle."""

    def __init__(self) -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setWindowTitle("AETHER Authorized Deterministic Overlay")
        self._image: QImage | None = None
        self._native_applied = False
        self._ticks = 0
        self._last_paint = 0.0

    def set_frame(self, frame: np.ndarray | None) -> None:
        if frame is None:
            self._image = None
        else:
            arr = np.ascontiguousarray(frame)
            h, w = arr.shape[:2]
            # QImage wraps RGB bytes; .copy() detaches from any reusable buffer.
            self._image = QImage(arr.data, w, h, int(arr.strides[0]), QImage.Format.Format_RGB888).copy()
        if self.isVisible():
            self.update()

    def current_image(self) -> QImage | None:
        return self._image

    def showEvent(self, event: Any) -> None:
        super().showEvent(event)
        if sys.platform == "win32" and not self._native_applied:
            self._apply_native_style()

    def _apply_native_style(self) -> None:
        try:
            user32 = ctypes.windll.user32
            hwnd = int(self.winId())
            getter = user32.GetWindowLongPtrW
            setter = user32.SetWindowLongPtrW
            getter.argtypes = [ctypes.c_void_p, ctypes.c_int]
            getter.restype = ctypes.c_ssize_t
            setter.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]
            setter.restype = ctypes.c_ssize_t
            GWL_EXSTYLE = -20
            WS_EX_TRANSPARENT = 0x00000020
            WS_EX_TOOLWINDOW = 0x00000080
            WS_EX_NOACTIVATE = 0x08000000
            style = getter(hwnd, GWL_EXSTYLE)
            style = (style | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE)
            setter(hwnd, GWL_EXSTYLE, style)
            SWP_NOMOVE, SWP_NOSIZE, SWP_NOZORDER, SWP_NOACTIVATE, SWP_FRAMECHANGED = 0x0002, 0x0001, 0x0004, 0x0010, 0x0020
            user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED)
            self._native_applied = True
        except Exception:
            self._native_applied = False

    def paintEvent(self, event: Any) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        p.fillRect(self.rect(), QColor("#03060D"))
        image = self._image
        if image is None or image.isNull():
            p.end()
            return
        iw, ih = image.width(), image.height()
        rw, rh = max(1, self.width()), max(1, self.height())
        image_aspect = iw / max(1, ih)
        rect_aspect = rw / max(1, rh)
        if image_aspect > rect_aspect:
            crop_w = ih * rect_aspect
            source = QRectF((iw - crop_w) / 2.0, 0.0, crop_w, float(ih))
        else:
            crop_h = iw / rect_aspect
            source = QRectF(0.0, (ih - crop_h) / 2.0, float(iw), crop_h)
        p.drawImage(QRectF(0, 0, rw, rh), image, source)
        p.end()
        self._ticks += 1
        self._last_paint = time.perf_counter()


class TakeoverController(QObject):
    """Owns the grant state machine and enforces the manual/minimize safety contract."""

    stateChanged = Signal(dict)
    notification = Signal(str, str)     # message, level
    frameDelivered = Signal(int, float)  # frame index, monotonic time

    def __init__(self, main_window: QWidget) -> None:
        super().__init__(main_window)
        self._main = main_window
        self._overlay = TakeoverOverlay()
        self._selector: RegionSelector | None = None
        self._grant: dict[str, Any] | None = None
        self._frame: np.ndarray | None = None
        self._frame_index = -1
        self._source = "cache"
        self._deliveries = 0
        self._last_delivery = 0.0
        self._last_reason = "尚未授权：真实 GPU 负责整个桌面"
        self._safety = QTimer(self)
        self._safety.setInterval(60)
        self._safety.timeout.connect(self._safety_poll)
        self._safety.start()

    @property
    def active(self) -> bool:
        return self._grant is not None

    @property
    def overlay(self) -> TakeoverOverlay:
        return self._overlay

    def snapshot(self) -> dict[str, Any]:
        return {
            "active": self._grant is not None,
            "region": dict(self._grant) if self._grant else None,
            "reason": self._last_reason,
            "frame_index": self._frame_index,
            "source": self._source,
            "deliveries": self._deliveries,
            "last_delivery": self._last_delivery,
            "selector_open": self._selector is not None,
        }

    def _emit(self) -> None:
        self.stateChanged.emit(self.snapshot())

    def set_frame(self, index: int, frame: Any, source: str = "cache") -> None:
        """Record the newest output frame; forward it only inside an active grant."""
        self._frame = np.asarray(frame) if frame is not None else None
        self._frame_index = int(index)
        self._source = source
        if self._grant is not None:
            if self._is_main_minimized():
                self.revoke("主控已最小化，已自动交回真实 GPU", notify=True)
                return
            self._overlay.set_frame(self._frame)
            self._deliveries += 1
            self._last_delivery = time.perf_counter()
            self.frameDelivered.emit(self._frame_index, self._last_delivery)
        self._emit()

    def clear_frame(self) -> None:
        if self._grant is not None:
            self.revoke("已切换到尚未渲染的新内容，授权已撤销")
        self._frame = None
        self._frame_index = -1
        self._source = "cache"
        self._emit()

    def request_selection(self) -> None:
        if self._grant is not None or self._selector is not None:
            return
        if self._is_main_minimized() or not self._main.isVisible():
            self.notification.emit("请先恢复控制台窗口，再选择接管区域", "warn")
            return
        if self._frame is None:
            self.notification.emit("请先完成「提前渲染并缓存」，再手动授权接管坐标", "warn")
            return
        selector = RegionSelector()
        self._selector = selector
        selector.confirmed.connect(self._on_region_confirmed)
        selector.cancelled.connect(self._on_region_cancelled)
        selector.destroyed.connect(self._on_selector_destroyed)
        selector.show()
        self._emit()

    def _on_selector_destroyed(self) -> None:
        self._selector = None
        self._emit()

    def _on_region_cancelled(self) -> None:
        self._selector = None
        self._last_reason = "已取消选区，没有接管任何屏幕区域"
        self.notification.emit("已取消坐标授权，桌面仍由真实 GPU 渲染", "info")
        self._emit()

    def _on_region_confirmed(self, region: dict[str, Any]) -> None:
        self._selector = None
        if self._frame is None or self._is_main_minimized() or not self._main.isVisible():
            self.notification.emit("当前无法接管：请保持主控可见并先完成确定性输出帧缓存", "warn")
            self._emit()
            return
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        available = screen.availableGeometry()
        rect = QRect(int(region["x"]), int(region["y"]), int(region["width"]), int(region["height"]))
        if rect.width() < RegionSelector.MIN_W or rect.height() < RegionSelector.MIN_H or not available.contains(rect):
            self.notification.emit("该区域无效或覆盖了系统任务栏，授权未生效", "error")
            self._last_reason = "授权被安全校验拒绝"
            self._emit()
            return
        grant = dict(region)
        grant["granted_at"] = time.time()
        self._grant = grant
        self._deliveries = 0
        self._source = "cache"
        self._overlay.setGeometry(rect)
        self._overlay.set_frame(self._frame)
        self._overlay.show()
        self._overlay.raise_()
        self._last_reason = "已授权接管坐标范围；最小化主控将立即归还真实 GPU"
        self._deliveries = 1
        self._last_delivery = time.perf_counter()
        self.frameDelivered.emit(self._frame_index, self._last_delivery)
        self.notification.emit(
            f"已授权接管 ({rect.x()}, {rect.y()}, {rect.width()}×{rect.height()}) · 仅该坐标范围由本应用缓存帧软件送显", "success"
        )
        self._emit()

    def revoke(self, reason: str, notify: bool = True) -> None:
        had_grant = self._grant is not None
        self._grant = None
        self._overlay.hide()
        self._overlay.set_frame(None)
        if self._selector is not None:
            selector, self._selector = self._selector, None
            try:
                selector.cancelled.disconnect()
                selector.close()
            except Exception:
                pass
        if had_grant:
            self._last_reason = reason
            if notify:
                self.notification.emit(reason, "info")
        elif reason:
            self._last_reason = reason
        self._emit()

    def release_to_gpu(self, *, manual: bool = False) -> None:
        if self._grant is not None:
            reason = "您已手动归还渲染权，坐标区域已恢复由真实 GPU 渲染" if manual else "覆盖层已释放，恢复由真实 GPU 渲染"
            self.revoke(reason, notify=True)

    def _is_main_minimized(self) -> bool:
        try:
            if self._main.isMinimized():
                return True
            if not self._main.isVisible():
                return True
            if sys.platform == "win32":
                hwnd = int(self._main.winId())
                if ctypes.windll.user32.IsIconic(ctypes.c_void_p(hwnd)):
                    return True
        except Exception:
            pass
        return False

    def _safety_poll(self) -> None:
        if self._grant is not None and self._is_main_minimized():
            self.revoke("主控已最小化 · 覆盖层已立即隐藏，真实 GPU 已收回渲染权", notify=True)

    def handle_main_window_state(self, state: Qt.WindowState) -> None:
        """Called from the main window's changeEvent for immediate, event-driven release."""
        if self._grant is not None and (state & Qt.WindowState.WindowMinimized or not self._main.isVisible()):
            self.revoke("主控已最小化 · 覆盖层已立即隐藏，真实 GPU 已收回渲染权", notify=True)
        if self._selector is not None and (state & Qt.WindowState.WindowMinimized or not self._main.isVisible()):
            selector, self._selector = self._selector, None
            try:
                selector.cancelled.disconnect()
                selector.close()
            except Exception:
                pass
            self._last_reason = "主控最小化，选区已取消"
            self._emit()

    def shutdown(self) -> None:
        self._safety.stop()
        if self._selector is not None:
            try:
                selector, self._selector = self._selector, None
                selector.cancelled.disconnect()
                selector.close()
            except Exception:
                pass
        self._grant = None
        self._overlay.hide()
        self._overlay.close()
