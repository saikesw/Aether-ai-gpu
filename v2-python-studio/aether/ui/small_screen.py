"""The application-internal Small Screen viewport. It never takes over the desktop."""

from __future__ import annotations

import math
import time
from typing import Any

import numpy as np
from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QColor, QFontMetrics, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient,
)
from PySide6.QtWidgets import QSizePolicy, QWidget

from .icons import render_icon
from .theme import AMBER, BLUE, CYAN, CYAN_SOFT, GREEN, MAGENTA, MUTED, ROSE, SUB, VIOLET, make_font


def _to_qimage(frame: np.ndarray) -> QImage:
    arr = np.ascontiguousarray(frame)
    h, w = arr.shape[:2]
    return QImage(arr.data, w, h, int(arr.strides[0]), QImage.Format.Format_RGB888).copy()


class SmallScreenWidget(QWidget):
    """Pure QPainter viewport for source preview, live compile progress and cached frames."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumHeight(250)
        self._frame: QImage | None = None
        self._ref_frame: QImage | None = None
        self._view_mode = "virtual"
        self._mode = "empty"       # empty | source | rendering | cache
        self._playing = False
        self._progress = 0.0
        self._title = ""
        self._meta = ""
        self._subtitle = ""
        self._cache_label = ""
        self._live_index = -1
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self.update)
        self._phase = time.perf_counter()
        self._timer.start()

    # ------------------------------------------------------------------ state API
    def set_empty(self) -> None:
        self._mode = "empty"
        self._frame = None
        self._ref_frame = None
        self._title = ""
        self._meta = ""
        self._subtitle = ""
        self._playing = False
        self._progress = 0.0
        self._ensure_timer()
        self.update()

    def set_source(self, frame: np.ndarray | None, title: str, meta: str) -> None:
        self._mode = "source"
        self._frame = _to_qimage(frame) if frame is not None else None
        self._ref_frame = None
        self._title = title
        self._meta = meta
        self._subtitle = ""
        self._playing = False
        self._ensure_timer()
        self.update()

    def begin_rendering(self, frame: np.ndarray | None, title: str, meta: str) -> None:
        self._mode = "rendering"
        self._frame = _to_qimage(frame) if frame is not None else None
        self._ref_frame = None
        self._title = title
        self._meta = meta
        self._progress = 0.0
        self._live_index = -1
        self._playing = False
        self._ensure_timer()
        self.update()

    def set_progress(self, progress: float) -> None:
        self._progress = max(0.0, min(1.0, float(progress)))
        if self._mode == "rendering":
            self.update()

    def set_live_frame(self, frame: np.ndarray, index: int) -> None:
        if self._mode != "rendering":
            return
        self._frame = _to_qimage(frame)
        self._live_index = int(index)
        self.update()

    def set_reference_frame(self, frame: np.ndarray) -> None:
        self._ref_frame = _to_qimage(frame)
        if self._view_mode in ("reference", "split"):
            self.update()

    def set_view_mode(self, mode: str) -> None:
        if mode not in ("virtual", "reference", "split"):
            mode = "virtual"
        self._view_mode = mode
        self.update()

    def set_cache_frame(self, frame: np.ndarray, index: int) -> None:
        self._mode = "cache"
        self._frame = _to_qimage(frame)
        self._progress = 1.0
        self._ensure_timer()
        self.update()

    def set_cache_metadata(self, title: str, subtitle: str, cache_label: str) -> None:
        self._title = title
        self._subtitle = subtitle
        self._cache_label = cache_label
        self.update()

    def set_playing(self, playing: bool) -> None:
        self._playing = bool(playing)
        if self._mode == "cache":
            self.update()

    def _ensure_timer(self) -> None:
        should_run = self.isVisible() and self._mode in ("empty", "rendering")
        if should_run:
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()

    def showEvent(self, event: Any) -> None:
        super().showEvent(event)
        self._ensure_timer()

    def hideEvent(self, event: Any) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        self.update()

    # ------------------------------------------------------------------ painting helpers
    def _draw_frame_fit(self, p: QPainter, image: QImage, bounds: QRectF, tint: float = 0.0) -> QRectF:
        iw, ih = image.width(), image.height()
        if iw <= 0 or ih <= 0:
            return bounds
        scale = min(bounds.width() / iw, bounds.height() / ih)
        dw, dh = iw * scale, ih * scale
        dx = bounds.left() + (bounds.width() - dw) / 2.0
        dy = bounds.top() + (bounds.height() - dh) / 2.0
        target = QRectF(dx, dy, dw, dh)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, iw > 64)
        p.drawImage(target, image)
        if tint > 0:
            p.fillRect(target, QColor(3, 8, 18, int(255 * tint)))
        return target

    def _draw_badge(self, p: QPainter, x: float, y: float, text: str, color: QColor,
                    *, pulse: float | None = None, icon: str | None = None) -> float:
        font = make_font(9, 700, "Space Grotesk", spacing=1.15)
        fm = QFontMetrics(font)
        tw = fm.horizontalAdvance(text)
        h = 25.0
        left_pad = 14.0 if icon is None else 13.0
        width = tw + left_pad + 20.0 if icon is None else tw + 34.0
        rect = QRectF(x, y, width, h)
        path = QPainterPath()
        path.addRoundedRect(rect, h / 2.0, h / 2.0)
        bg = QLinearGradient(rect.topLeft(), rect.bottomRight())
        bg.setColorAt(0.0, QColor(6, 15, 28, 214))
        bg.setColorAt(1.0, QColor(8, 17, 34, 186))
        p.fillPath(path, bg)
        edge = QColor(color)
        edge.setAlpha(100)
        p.setPen(QPen(edge, 1.0))
        p.drawPath(path)
        if icon:
            p.drawPixmap(QPointF(x + 10.0, y + (h - 13.0) / 2.0), render_icon(icon, color.name(), 13, 2.0))
        else:
            cx, cy = x + 13.5, y + h / 2.0
            dot = QColor(color)
            dot.setAlpha(int(130 + 125 * (pulse if pulse is not None else 1.0)))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(dot)
            p.drawEllipse(QPointF(cx, cy), 2.8, 2.8)
            if pulse is not None:
                halo = QColor(color)
                halo.setAlpha(int(45 * pulse))
                p.setBrush(halo)
                p.drawEllipse(QPointF(cx, cy), 6.5, 6.5)
        p.setPen(QColor(color.lighter(158)))
        p.setFont(font)
        p.drawText(QRectF(x + left_pad + (10.0 if icon is None else 24.0), y, tw + 5.0, h),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)
        return width

    # ------------------------------------------------------------------ paint
    def paintEvent(self, event: Any) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        w, h = float(self.width()), float(self.height())
        screen = QRectF(0.0, 0.0, w, h)
        clip = QPainterPath()
        clip.addRoundedRect(screen, 16.0, 16.0)
        p.save()
        p.setClipPath(clip)
        now = time.perf_counter()
        base = QLinearGradient(0, 0, w, h)
        base.setColorAt(0.0, QColor("#030814"))
        base.setColorAt(0.6, QColor("#06101F"))
        base.setColorAt(1.0, QColor("#050A16"))
        p.fillRect(screen, base)
        if self._mode == "empty":
            self._paint_empty(p, w, h, now)
        elif self._frame is not None:
            tint = 0.18 if self._mode == "source" else 0.38 if self._mode == "rendering" and self._live_index < 0 else 0.0
            show_ref = self._mode in ("rendering", "cache") and self._view_mode != "virtual"
            if show_ref and self._view_mode == "split":
                left = QRectF(0.0, 0.0, w * 0.5 - 1.0, h)
                right = QRectF(w * 0.5 + 1.0, 0.0, w * 0.5 - 1.0, h)
                self._draw_frame_fit(p, self._frame, left, tint)
                if self._ref_frame is not None:
                    self._draw_frame_fit(p, self._ref_frame, right, tint)
                else:
                    p.fillRect(right, QColor("#030712"))
                grad = QLinearGradient(w * 0.5 - 1.0, 0.0, w * 0.5 + 1.0, 0.0)
                grad.setColorAt(0.0, QColor(54, 231, 255, 0))
                grad.setColorAt(0.5, QColor("#E8FBFF"))
                grad.setColorAt(1.0, QColor(255, 197, 110, 0))
                p.fillRect(QRectF(w * 0.5 - 1.0, 0.0, 2.0, h), grad)
                target = screen
            elif show_ref and self._view_mode == "reference":
                target = self._draw_frame_fit(p, self._ref_frame if self._ref_frame is not None else self._frame, screen, tint)
            else:
                target = self._draw_frame_fit(p, self._frame, screen, tint)
            if self._mode == "source":
                self._paint_source_hud(p, target, w, h)
            elif self._mode == "rendering":
                self._paint_rendering_hud(p, target, w, h, now)
            else:
                self._paint_cache_hud(p, target, w, h, now)
            if show_ref:
                self._paint_reference_badge(p, w)
        else:
            # No frame has arrived yet: keep a neutral compile canvas while the model/tool works.
            if self._mode == "rendering":
                self._paint_render_canvas(p, w, h, now)
            elif self._mode == "source":
                self._paint_scene_brief(p, w, h)
            else:
                self._paint_empty(p, w, h, now)
        p.restore()

        # Luminous inner rim.
        p.setBrush(Qt.BrushStyle.NoBrush)
        if self._mode == "cache":
            rim = QColor(CYAN if not self._playing else GREEN)
            rim.setAlpha(100 if self._playing else 67)
        elif self._mode == "rendering":
            rim = QColor(CYAN)
            rim.setAlpha(115)
        else:
            rim = QColor("#3C6585")
            rim.setAlpha(145)
        p.setPen(QPen(rim, 1.1))
        p.drawRoundedRect(screen.adjusted(0.55, 0.55, -0.55, -0.55), 16.0, 16.0)
        p.end()

    def _paint_reference_badge(self, p: QPainter, w: float) -> None:
        if self._view_mode == "split":
            self._draw_badge(p, w * 0.5 + 16.0, 15.0, "REFERENCE TRUTH  ·  FP64 NUMPY", QColor(AMBER), icon="target")
        elif self._view_mode == "reference":
            self._draw_badge(p, 16.0, 47.0, "REFERENCE TRUTH  ·  FP64 NUMPY", QColor(AMBER), icon="target")

    def _paint_empty(self, p: QPainter, w: float, h: float, now: float) -> None:
        # Rich dormant-screen atmosphere.
        for cx, cy, radius, color, alpha in (
            (0.25, 0.22, 0.52, QColor("#15B9E0"), 38),
            (0.78, 0.30, 0.50, QColor("#7659FF"), 34),
            (0.52, 0.55, 0.42, QColor("#2E8CFF"), 18),
        ):
            c = QColor(color)
            c.setAlpha(alpha)
            g = QRadialGradient(QPointF(w * cx, h * cy), w * radius)
            g.setColorAt(0.0, c)
            c2 = QColor(c)
            c2.setAlpha(0)
            g.setColorAt(1.0, c2)
            p.fillRect(QRectF(0, 0, w, h), g)
        # Dot star field with deterministic twinkle.
        rng_phase = self._phase
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(36):
            sx = (math.sin(i * 127.1 + 3.7) * 0.5 + 0.5) * w
            sy = (math.sin(i * 311.7 + 1.3) * 0.5 + 0.5) * h * 0.78
            twinkle = 0.35 + 0.35 * math.sin(now * (0.7 + (i % 5) * 0.17) + i * 2.1)
            radius = 0.6 + (i % 4) * 0.25
            c = QColor(CYAN_SOFT if i % 3 else "#C9B7FF")
            c.setAlpha(int(70 * twinkle + 18))
            p.setBrush(c)
            p.drawEllipse(QPointF(sx, sy), radius, radius)
        # Fine blueprint rings.
        cx, cy = w * 0.5, h * 0.395
        unit = min(w, h) / 390.0
        p.setBrush(Qt.BrushStyle.NoBrush)
        for r, alpha in ((94, 34), (74, 55), (53, 23)):
            p.setPen(QPen(QColor(100, 186, 235, alpha), 1.0))
            p.drawEllipse(QPointF(cx, cy), r * unit, r * unit)
        # Dashed outer orbit, rotating slowly.
        p.save()
        p.translate(cx, cy)
        p.rotate((now - self._phase) * 11.0)
        pen = QPen(QColor(86, 228, 255, 118), 1.4, Qt.PenStyle.CustomDashLine)
        pen.setDashPattern([9.0, 6.0])
        p.setPen(pen)
        p.drawEllipse(QPointF(0, 0), 107 * unit, 107 * unit)
        p.restore()
        # Tilted elliptical orbit.
        p.save()
        p.translate(cx, cy)
        p.rotate(-26)
        ring_rect = QRectF(-78 * unit, -29 * unit, 156 * unit, 58 * unit)
        p.setPen(QPen(QColor(76, 170, 255, 90), 1.5))
        p.drawEllipse(ring_rect)
        p.setPen(QPen(QColor("#86F3FF"), 2.4))
        p.drawArc(ring_rect, 22 * 16, 82 * 16)
        # Orbiting light bead.
        angle = math.radians((now - self._phase) * 46.0 + 40)
        bx = 78 * unit * math.cos(angle)
        by = 29 * unit * math.sin(angle)
        halo = QRadialGradient(QPointF(bx, by), 15 * unit)
        halo.setColorAt(0.0, QColor(232, 252, 255, 255))
        halo.setColorAt(0.25, QColor(102, 238, 255, 190))
        halo.setColorAt(1.0, QColor(54, 231, 255, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(halo)
        p.drawEllipse(QPointF(bx, by), 15 * unit, 15 * unit)
        p.setBrush(QColor("#F2FEFF"))
        p.drawEllipse(QPointF(bx, by), 2.5 * unit, 2.5 * unit)
        p.restore()
        # Core aperture icon.
        core = QRadialGradient(QPointF(cx, cy), 49 * unit)
        core.setColorAt(0.0, QColor(54, 231, 255, 150))
        core.setColorAt(0.46, QColor(68, 142, 255, 52))
        core.setColorAt(1.0, QColor(54, 130, 255, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(core)
        p.drawEllipse(QPointF(cx, cy), 49 * unit, 49 * unit)
        p.setBrush(QColor(7, 20, 37, 235))
        p.setPen(QPen(QColor(89, 224, 247, 205), 1.6))
        p.drawRoundedRect(QRectF(cx - 25 * unit, cy - 25 * unit, 50 * unit, 50 * unit), 15 * unit, 15 * unit)
        # Spark glyph.
        p.save()
        p.translate(cx, cy)
        path = QPainterPath()
        for i in range(8):
            angle = math.radians(i * 45 - 90 + (now - self._phase) * 8.0)
            if i == 0:
                path.moveTo(math.cos(angle) * 15 * unit, math.sin(angle) * 15 * unit)
            else:
                path.lineTo(math.cos(angle) * 15 * unit, math.sin(angle) * 15 * unit)
            small_angle = angle + math.radians(22.5)
            path.lineTo(math.cos(small_angle) * 4.6 * unit, math.sin(small_angle) * 4.6 * unit)
        path.closeSubpath()
        grad = QLinearGradient(-15 * unit, -15 * unit, 15 * unit, 15 * unit)
        grad.setColorAt(0.0, QColor("#F1FDFF"))
        grad.setColorAt(0.5, QColor("#65EDFF"))
        grad.setColorAt(1.0, QColor("#7AA6FF"))
        p.setBrush(grad)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawPath(path)
        p.restore()

        # Invitation typography.
        if h >= 310:
            p.setPen(QColor("#F0F8FF"))
            p.setFont(make_font(20, 600, "Manrope"))
            p.drawText(QRectF(24, h * 0.612, w - 48, 32), Qt.AlignmentFlag.AlignCenter, "小屏区 · 等待确定性渲染指令")
            p.setPen(QColor("#8EA8C3"))
            p.setFont(make_font(12, 400, "Manrope"))
            p.drawText(QRectF(24, h * 0.612 + 36, w - 48, 24), Qt.AlignmentFlag.AlignCenter,
                       "加载视频、图片或 3D 渲染指令流，由 AI 解析后交给 C11 内核精确计算")
        hint = "也可直接拖入文件   ·   MP4 / MOV / AVI / PNG / JPG / OBJ / JSON / AEGP"
        fm = QFontMetrics(make_font(10, 500, "Manrope"))
        tw = fm.horizontalAdvance(hint)
        p.setPen(QColor("#526F8D"))
        p.setFont(make_font(10, 500, "Manrope"))
        p.drawText(QRectF(0, h - 36, w, 20), Qt.AlignmentFlag.AlignCenter, hint)

    def _paint_source_hud(self, p: QPainter, target: QRectF, w: float, h: float) -> None:
        top = QLinearGradient(0, 0, 0, 70)
        top.setColorAt(0.0, QColor(2, 7, 16, 175))
        top.setColorAt(1.0, QColor(2, 7, 16, 0))
        p.fillRect(QRectF(0, 0, w, 70), top)
        bottom = QLinearGradient(0, h - 98, 0, h)
        bottom.setColorAt(0.0, QColor(2, 7, 17, 0))
        bottom.setColorAt(0.5, QColor(2, 7, 17, 185))
        bottom.setColorAt(1.0, QColor(2, 7, 17, 238))
        p.fillRect(QRectF(0, h - 98, w, 98), bottom)
        self._draw_badge(p, 16, 15, "SOURCE PREVIEW  ·  待解析", QColor("#C6A4FF"), icon="image")
        p.setPen(QColor("#F2FAFF"))
        p.setFont(make_font(15, 600, "Manrope"))
        fm = QFontMetrics(p.font())
        title = fm.elidedText(self._title, Qt.TextElideMode.ElideMiddle, int(w - 68))
        p.drawText(QRectF(18, h - 58, w - 36, 24), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, title)
        p.setPen(QColor("#90AAC5"))
        p.setFont(make_font(11, 500, "Manrope"))
        p.drawText(QRectF(18, h - 34, w - 36, 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   self._meta + "   ·   点击「提前渲染并缓存」启动 AI")

    def _paint_rendering_hud(self, p: QPainter, target: QRectF, w: float, h: float, now: float) -> None:
        phase = (now - self._phase) * 0.58
        top = QLinearGradient(0, 0, 0, 70)
        top.setColorAt(0.0, QColor(2, 7, 16, 176))
        top.setColorAt(1.0, QColor(2, 7, 16, 0))
        p.fillRect(QRectF(0, 0, w, 70), top)
        bottom = QLinearGradient(0, h - 86, 0, h)
        bottom.setColorAt(0.0, QColor(2, 7, 17, 0))
        bottom.setColorAt(0.55, QColor(2, 7, 17, 185))
        bottom.setColorAt(1.0, QColor(2, 7, 17, 240))
        p.fillRect(QRectF(0, h - 86, w, 86), bottom)
        # Moving compositing scanline (indicates live pre-render, not cached playback).
        sweep = h * (0.12 + 0.76 * ((phase * 0.72) % 1.0))
        p.save()
        band = QLinearGradient(0, sweep - 26, 0, sweep + 2)
        band.setColorAt(0.0, QColor(54, 231, 255, 0))
        band.setColorAt(0.75, QColor(54, 231, 255, 20))
        band.setColorAt(1.0, QColor(135, 246, 255, 105))
        p.fillRect(QRectF(0, sweep - 26, w, 28), band)
        p.setPen(QPen(QColor(185, 250, 255, 178), 1.2))
        p.drawLine(QPointF(0, sweep), QPointF(w, sweep))
        p.restore()
        pulse = 0.5 + 0.5 * math.sin(now * 5.2)
        if self._live_index >= 0:
            self._draw_badge(p, 16, 15, f"DETERMINISTIC GPU  ·  FRAME {self._live_index + 1:02d}", QColor(CYAN), pulse=pulse)
        else:
            self._draw_badge(p, 16, 15, "DETERMINISTIC GPU  ·  COMPUTING", QColor(CYAN), pulse=pulse)
        # Progress strip and editorial caption.
        p.setPen(QColor("#EFFAFF"))
        p.setFont(make_font(13, 600, "Manrope"))
        title = self._title or self._meta
        fm = QFontMetrics(p.font())
        p.drawText(QRectF(18, h - 55, w - 100, 22), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   fm.elidedText("AI 解析指令 · C11 内核算像素 · 参考真值同步校验", Qt.TextElideMode.ElideRight, int(w - 128)))
        p.setPen(QColor(CYAN_SOFT))
        p.setFont(make_font(12, 600, "JetBrains Mono"))
        p.drawText(QRectF(w - 86, h - 55, 68, 22), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                   f"{int(round(self._progress * 100)):>3d}%")
        bar_x, bar_y, bar_w = 18.0, h - 25.0, w - 36.0
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(125, 164, 199, 42))
        p.drawRoundedRect(QRectF(bar_x, bar_y, bar_w, 3.5), 1.75, 1.75)
        fill_w = max(3.5, bar_w * self._progress)
        grad = QLinearGradient(bar_x, 0, bar_x + bar_w, 0)
        grad.setColorAt(0.0, QColor("#36E7FF"))
        grad.setColorAt(0.6, QColor("#518FFF"))
        grad.setColorAt(1.0, QColor("#B083FF"))
        p.setBrush(grad)
        p.drawRoundedRect(QRectF(bar_x, bar_y, fill_w, 3.5), 1.75, 1.75)

    def _paint_render_canvas(self, p: QPainter, w: float, h: float, now: float) -> None:
        # Neutral orbit motif shown only while no first frame exists yet.
        for cx, cy, r, color, alpha in ((0.3, 0.35, 0.5, QColor("#24D9F4"), 42), (0.68, 0.5, 0.55, QColor("#9B6DFF"), 40)):
            c = QColor(color)
            c.setAlpha(alpha)
            g = QRadialGradient(QPointF(w * cx, h * cy), w * r)
            g.setColorAt(0.0, c)
            c2 = QColor(c)
            c2.setAlpha(0)
            g.setColorAt(1.0, c2)
            p.fillRect(QRectF(0, 0, w, h), g)
        phase = (now - self._phase) * 0.5
        cx, cy = w * 0.5, h * 0.44
        unit = min(w, h) / 390.0
        for i in range(4):
            rr = (48 + i * 18 + 8 * math.sin(phase * 1.7 + i)) * unit
            p.setPen(QPen(QColor(98, 222 + i * 3, 255, 105 - i * 19), 1.4))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QPointF(cx, cy), rr, rr * (0.55 + 0.12 * math.sin(phase + i)))
        for i in range(6):
            angle = phase * (0.8 + i * 0.12) + i * 1.07
            rr = (58 + i * 13) * unit
            pt = QPointF(cx + rr * math.cos(angle), cy + rr * math.sin(angle) * 0.7)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#C3F7FF"))
            p.drawEllipse(pt, 2.0 + (i % 3) * 0.6, 2.0 + (i % 3) * 0.6)
        top = QLinearGradient(0, 0, 0, 70)
        top.setColorAt(0.0, QColor(2, 7, 16, 176))
        top.setColorAt(1.0, QColor(2, 7, 16, 0))
        p.fillRect(QRectF(0, 0, w, 70), top)
        bottom = QLinearGradient(0, h - 100, 0, h)
        bottom.setColorAt(0.0, QColor(2, 7, 17, 0))
        bottom.setColorAt(0.55, QColor(2, 7, 17, 180))
        bottom.setColorAt(1.0, QColor(2, 7, 17, 235))
        p.fillRect(QRectF(0, h - 100, w, 100), bottom)
        pulse = 0.5 + 0.5 * math.sin(now * 5.2)
        self._draw_badge(p, 16, 15, "DETERMINISTIC GPU  ·  COMPUTING", QColor(CYAN), pulse=pulse)
        p.setPen(QColor("#EFFAFF"))
        p.setFont(make_font(15, 600, "Manrope"))
        p.drawText(QRectF(18, h - 66, w - 36, 24), Qt.AlignmentFlag.AlignCenter, "确定性渲染内核准备中…")
        p.setPen(QColor("#8EA8C3"))
        p.setFont(make_font(11, 500, "Manrope"))
        p.drawText(QRectF(18, h - 42, w - 36, 20), Qt.AlignmentFlag.AlignCenter,
                   "数学光栅化由 C11 内核执行，模型只负责解析与校验渲染指令")

    def _paint_scene_brief(self, p: QPainter, w: float, h: float) -> None:
        """Static geometric placeholder for a 3D instruction preview without pixels yet."""
        for cx, cy, r, color, alpha in ((0.24, 0.25, 0.5, QColor("#1CD8F4"), 35), (0.77, 0.38, 0.5, QColor("#A065FF"), 42), (0.58, 0.85, 0.46, QColor("#FF6CA8"), 20)):
            c = QColor(color)
            c.setAlpha(alpha)
            g = QRadialGradient(QPointF(w * cx, h * cy), w * r)
            g.setColorAt(0.0, c)
            c2 = QColor(c)
            c2.setAlpha(0)
            g.setColorAt(1.0, c2)
            p.fillRect(QRectF(0, 0, w, h), g)
        unit = min(w, h) / 390.0
        cx, cy = w * 0.5, h * 0.365
        # Deterministic wireframe-like emblem.
        p.save()
        p.translate(cx, cy)
        p.setPen(QPen(QColor(118, 222, 255, 120), 1.2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QPointF(0, 0), 78 * unit, 78 * unit)
        p.setPen(QPen(QColor(178, 147, 255, 120), 1.2))
        p.drawEllipse(QPointF(0, 0), 96 * unit, 35 * unit)
        p.setPen(QPen(QColor(255, 132, 195, 100), 1.2))
        p.drawEllipse(QPointF(0, 0), 112 * unit, 45 * unit)
        grad = QLinearGradient(-36 * unit, -36 * unit, 36 * unit, 36 * unit)
        grad.setColorAt(0.0, QColor("#A7F8FF"))
        grad.setColorAt(0.48, QColor("#4D9CFF"))
        grad.setColorAt(1.0, QColor("#C37AFF"))
        diamond = QPainterPath()
        diamond.moveTo(0, -44 * unit)
        diamond.lineTo(35 * unit, 0)
        diamond.lineTo(0, 44 * unit)
        diamond.lineTo(-35 * unit, 0)
        diamond.closeSubpath()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(grad)
        p.drawPath(diamond)
        inner = QPainterPath()
        inner.moveTo(0, -25 * unit)
        inner.lineTo(18 * unit, 0)
        inner.lineTo(0, 25 * unit)
        inner.lineTo(-18 * unit, 0)
        inner.closeSubpath()
        p.setBrush(QColor(4, 14, 31, 180))
        p.drawPath(inner)
        p.setBrush(QColor("#F2FDFF"))
        p.drawEllipse(QPointF(0, 0), 4.2 * unit, 4.2 * unit)
        p.restore()
        p.setPen(QColor("#EFF9FF"))
        p.setFont(make_font(19, 600, "Manrope"))
        p.drawText(QRectF(24, h * 0.575, w - 48, 30), Qt.AlignmentFlag.AlignCenter, self._title or "3D 渲染指令流")
        p.setPen(QColor("#9BB6D0"))
        p.setFont(make_font(11, 500, "Manrope"))
        p.drawText(QRectF(24, h * 0.575 + 34, w - 48, 22), Qt.AlignmentFlag.AlignCenter,
                   "等待 C11 内核输出第一帧 · 点击「提前渲染并缓存」开始计算")
        self._draw_badge(p, 16, 15, "3D INSTRUCTION STREAM  ·  待解析", QColor("#C3A4FF"), icon="cpu")

    def _paint_cache_hud(self, p: QPainter, target: QRectF, w: float, h: float, now: float) -> None:
        top = QLinearGradient(0, 0, 0, 66)
        top.setColorAt(0.0, QColor(2, 7, 16, 146))
        top.setColorAt(1.0, QColor(2, 7, 16, 0))
        p.fillRect(QRectF(0, 0, w, 66), top)
        color = QColor(GREEN if self._playing else CYAN)
        pulse = 0.5 + 0.5 * math.sin(now * 3.5) if self._playing else None
        if self._view_mode == "reference":
            label = "OFFLINE CACHE REVIEW  ·  ZERO AI"
        elif self._view_mode == "split":
            label = "AI OUTPUT  ·  LEFT SIDE" if self._playing else "AI CACHED OUTPUT  ·  LEFT"
        else:
            label = "AI CACHE PLAYBACK  ·  ZERO AI" if self._playing else "AI CACHE READY  ·  ZERO AI"
        left = self._draw_badge(p, 16, 15, label, color, pulse=pulse, icon="play" if self._playing else "check")
        if self._frame is not None and w >= 440 and self._view_mode == "virtual":
            res = f"RGB24  ·  {self._frame.width()}×{self._frame.height()}"
            fm = QFontMetrics(make_font(9, 600, "JetBrains Mono"))
            tw = fm.horizontalAdvance(res)
            right_w = tw + 26
            p.setPen(QColor("#B8D8EC"))
            p.setFont(make_font(9, 500, "JetBrains Mono"))
            path = QPainterPath()
            rr = QRectF(w - right_w - 16, 15, right_w, 25)
            path.addRoundedRect(rr, 12.5, 12.5)
            p.fillPath(path, QColor(6, 15, 28, 178))
            p.setPen(QPen(QColor(111, 160, 194, 80), 1.0))
            p.drawPath(path)
            p.setPen(QColor("#B5D5E9"))
            p.drawText(rr, Qt.AlignmentFlag.AlignCenter, res)
