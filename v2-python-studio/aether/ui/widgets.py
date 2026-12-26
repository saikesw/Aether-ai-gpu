"""Hand-painted interface building blocks for AETHER Studio."""

from __future__ import annotations

import math
import time
from typing import Any, Callable

from PySide6.QtCore import (
    QEasingCurve, QEvent, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal,
)
from PySide6.QtGui import (
    QAction, QBrush, QColor, QConicalGradient, QFont, QFontMetrics, QLinearGradient,
    QMouseEvent, QPainter, QPainterPath, QPen, QPixmap, QPolygonF, QRadialGradient,
)
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy,
    QVBoxLayout, QWidget,
)

from .icons import qicon, render_icon
from .theme import (
    AMBER, BLUE, CYAN, CYAN_SOFT, GREEN, MAGENTA, MUTED, ROSE, SUB, TEXT, TEXT_SOFT,
    VIOLET, make_font, qcolor,
)


def label(text: str, size: int = 12, weight: int = 500, color: str = TEXT,
          family: str = "Manrope", spacing: float = 0.0) -> QLabel:
    w = QLabel(text)
    w.setFont(make_font(size, weight, family, spacing))
    w.setStyleSheet(f"color: {color}; background: transparent;")
    return w


def kicker(text: str, color: str = MUTED) -> QLabel:
    return label(text, 9, 700, color, "Space Grotesk", spacing=1.3)


def set_label_color(widget: QLabel, color: str) -> None:
    widget.setStyleSheet(f"color: {color}; background: transparent;")


def make_button(text: str, variant: str = "quiet", icon_name: str | None = None, *,
                icon_color: str | None = None, height: int = 34, parent: QWidget | None = None) -> QPushButton:
    button = QPushButton(text, parent)
    button.setProperty("variant", variant)
    button.setFixedHeight(height)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    if icon_name:
        palette = {
            "primary": ("#041925", "#526B82"), "secondary": (CYAN_SOFT, "#526B82"),
            "danger": ("#FF9CAE", "#674B58"), "quiet": ("#9FC7E2", "#526B82"),
            "loader": ("#9FC7E2", "#526B82"),
            "path": ("#6CB7DB", "#50677E"), "chip": (CYAN_SOFT, "#526B82"),
            "segment": (CYAN_SOFT, "#526B82"),
        }
        normal, disabled = palette.get(variant, (CYAN_SOFT, "#526B82"))
        button.setIcon(qicon(icon_name, icon_color or normal, 15, disabled))
        button.setIconSize(QSize(15, 15))
    return button


class BackdropWidget(QWidget):
    """Layered deep-space backdrop with subtle perspective geometry."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAutoFillBackground(False)

    def paintEvent(self, event: Any) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        maximized = self.window().isMaximized()
        radius = 0.0 if maximized else 20.0
        outer = QRectF(0.0, 0.0, float(w), float(h))
        clip = QPainterPath()
        if radius:
            clip.addRoundedRect(outer.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)
        else:
            clip.addRect(outer)
        p.setClipPath(clip)
        base = QLinearGradient(0, 0, w, h)
        base.setColorAt(0.0, QColor("#081323"))
        base.setColorAt(0.42, QColor("#060D19"))
        base.setColorAt(1.0, QColor("#050912"))
        p.fillRect(outer, base)

        # Ambient aurora glows.
        for cx, cy, rad, color, alpha in (
            (0.10, 0.02, 0.52, QColor("#1CC8F0"), 43),
            (0.88, 0.08, 0.48, QColor("#6856FF"), 33),
            (0.58, 1.02, 0.58, QColor("#1B78FF"), 24),
            (0.02, 0.76, 0.38, QColor("#21E5C0"), 12),
        ):
            rgb = QColor(color)
            rgb.setAlpha(alpha)
            g = QRadialGradient(QPointF(w * cx, h * cy), max(w, h) * rad)
            g.setColorAt(0.0, rgb)
            rgb_end = QColor(rgb)
            rgb_end.setAlpha(0)
            g.setColorAt(1.0, rgb_end)
            p.fillRect(outer, g)

        # Fine engineering blueprint dots.
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(105, 172, 220, 22))
        for y in range(24, h - 8, 31):
            for x in range(24, w - 8, 31):
                p.drawEllipse(QPointF(x, y), 0.8, 0.8)
        # Ultra-faint diagonal contour lines.
        p.setPen(QPen(QColor(123, 181, 240, 11), 1))
        for offset in range(-h, w + h, 156):
            p.drawLine(offset, h, offset + int(h * 0.72), 0)
        p.setPen(QPen(QColor(113, 209, 255, 10), 1))
        for i in range(4):
            r = 180 + i * 52
            p.drawEllipse(QPointF(w * 0.86, h * 0.16), r, r)

        # Outer glass edge.
        p.setClipping(False)
        if radius:
            pen = QPen(QColor(118, 174, 221, 62), 1.1)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(clip)
        p.end()


class GlassPanel(QFrame):
    """Rounded translucent slate surface with a faint luminous rim."""

    def __init__(self, parent: QWidget | None = None, *, radius: int = 18, accent: str | None = None) -> None:
        super().__init__(parent)
        self._radius = radius
        self._accent = QColor(accent) if accent else None
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFrameShape(QFrame.Shape.NoFrame)

    def paintEvent(self, event: Any) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(rect, self._radius, self._radius)
        fill = QLinearGradient(rect.topLeft(), rect.bottomRight())
        fill.setColorAt(0.0, QColor(16, 29, 48, 234))
        fill.setColorAt(0.48, QColor(11, 22, 38, 231))
        fill.setColorAt(1.0, QColor(8, 16, 29, 237))
        p.fillPath(path, fill)
        p.save()
        p.setClipPath(path)
        if self._accent is not None:
            c = QColor(self._accent)
            c.setAlpha(26)
            g = QRadialGradient(QPointF(rect.right() - 30, rect.top() + 12), max(220.0, rect.width() * 0.7))
            g.setColorAt(0.0, c)
            c2 = QColor(c)
            c2.setAlpha(0)
            g.setColorAt(1.0, c2)
            p.fillRect(rect, g)
        # Top glass reflection sheen.
        sheen = QLinearGradient(rect.left(), rect.top(), rect.right(), rect.top())
        sheen.setColorAt(0.0, QColor(165, 230, 255, 0))
        sheen.setColorAt(0.22, QColor(165, 230, 255, 25))
        sheen.setColorAt(0.55, QColor(165, 230, 255, 11))
        sheen.setColorAt(1.0, QColor(165, 230, 255, 0))
        p.fillRect(QRectF(rect.left() + 16, rect.top() + 1, rect.width() - 32, 1), sheen)
        p.restore()
        border = QLinearGradient(rect.topLeft(), rect.bottomRight())
        border.setColorAt(0.0, QColor(105, 163, 207, 110))
        border.setColorAt(0.35, QColor(53, 91, 124, 90))
        border.setColorAt(1.0, QColor(42, 75, 106, 80))
        p.setPen(QPen(QBrush(border), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        p.end()


class LogoMark(QWidget):
    """The AETHER sigil: a luminous aperture with an orbital spark."""

    def __init__(self, size: int = 36, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._size = size
        self.setFixedSize(size, size)

    def paintEvent(self, event: Any) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        s = float(self._size)
        outer = QRectF(1.5, 1.5, s - 3, s - 3)
        grad = QLinearGradient(0, 0, s, s)
        grad.setColorAt(0.0, QColor("#0F405A"))
        grad.setColorAt(0.55, QColor("#0B233B"))
        grad.setColorAt(1.0, QColor("#151D45"))
        p.setPen(QPen(QColor(87, 214, 242, 130), 1.1))
        p.setBrush(grad)
        p.drawRoundedRect(outer, s * 0.29, s * 0.29)
        c = QPointF(s / 2.0, s / 2.0)
        halo = QRadialGradient(c, s * 0.48)
        halo.setColorAt(0.0, QColor(54, 231, 255, 100))
        halo.setColorAt(0.55, QColor(76, 141, 255, 28))
        halo.setColorAt(1.0, QColor(76, 141, 255, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(halo)
        p.drawEllipse(c, s * 0.46, s * 0.46)
        # Offset orbital ring with gradient edge.
        p.save()
        p.translate(c)
        p.rotate(-28)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor("#55EAFF"), s * 0.065))
        p.drawEllipse(QRectF(-s * 0.30, -s * 0.145, s * 0.60, s * 0.29))
        p.setPen(QPen(QColor(229, 250, 255, 230), s * 0.056))
        p.drawArc(QRectF(-s * 0.30, -s * 0.145, s * 0.60, s * 0.29), 25 * 16, 105 * 16)
        p.restore()
        # Core star.
        core = QRadialGradient(c, s * 0.95)
        core.setColorAt(0.0, QColor("#FFFFFF"))
        core.setColorAt(0.20, QColor("#A5F7FF"))
        core.setColorAt(0.48, QColor(54, 231, 255, 70))
        core.setColorAt(1.0, QColor(54, 231, 255, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(core))
        p.drawEllipse(c, s * 0.22, s * 0.22)
        p.end()


class IconButton(QPushButton):
    """Compact icon-only button with subtle light feedback."""

    def __init__(self, icon_name: str, *, size: int = 34, icon_size: int = 17,
                 color: str = SUB, hover_color: str = "#EDF9FF", parent: QWidget | None = None,
                 checkable: bool = False, accent: str = CYAN, tooltip: str = "") -> None:
        super().__init__(parent)
        self._icon_name = icon_name
        self._icon_size = icon_size
        self._color = QColor(color)
        self._hover_color = QColor(hover_color)
        self._accent = QColor(accent)
        self._danger = accent.upper() == ROSE.upper()
        self.setFixedSize(size, size)
        self.setCheckable(checkable)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        if tooltip:
            self.setToolTip(tooltip)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def enterEvent(self, event: Any) -> None:
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event: Any) -> None:
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event: Any) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        enabled = self.isEnabled()
        checked = self.isChecked()
        hover = self.underMouse() and enabled
        down = self.isDown() and enabled
        if checked:
            bg = QColor(self._accent)
            bg.setAlpha(42 if hover else 30)
            p.setBrush(bg)
            border = QColor(self._accent)
            border.setAlpha(145 if hover else 105)
            p.setPen(QPen(border, 1.0))
            p.drawRoundedRect(rect, 10, 10)
        elif hover:
            if self._danger:
                p.setBrush(QColor(255, 91, 117, 58 if down else 38))
            else:
                p.setBrush(QColor(93, 181, 231, 36 if down else 23))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(rect, 10, 10)
        if checked:
            color = self._accent
            if not enabled:
                color = QColor(MUTED)
        elif hover:
            color = QColor("#FFD4DC") if self._danger else self._hover_color
        else:
            color = self._color
        if not enabled:
            color = QColor("#4E647B")
        pm = render_icon(self._icon_name, color.name(), self._icon_size, 1.8)
        px = (self.width() - pm.width() / pm.devicePixelRatio()) / 2.0
        py = (self.height() - pm.height() / pm.devicePixelRatio()) / 2.0
        p.drawPixmap(QPointF(px, py), pm)
        p.end()


class StatusPill(QWidget):
    """Rounded signal pill with optional breathing pulse."""

    _TONES = {
        "info": CYAN, "success": GREEN, "warn": AMBER, "danger": ROSE,
        "violet": VIOLET, "muted": MUTED, "blue": BLUE,
    }

    def __init__(self, text: str = "", tone: str = "info", *, pulse: bool = False,
                 height: int = 26, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._text = text
        self._tone = tone
        self._pulse = pulse
        self._height = height
        self._font = make_font(11, 600, "Manrope")
        self._timer = QTimer(self)
        self._timer.setInterval(45)
        self._timer.timeout.connect(self.update)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._refresh()

    def set_status(self, text: str, tone: str | None = None, *, pulse: bool | None = None) -> None:
        self._text = text
        if tone is not None:
            self._tone = tone
        if pulse is not None:
            self._pulse = pulse
        self._refresh()

    def _refresh(self) -> None:
        fm = QFontMetrics(self._font)
        width = int(fm.horizontalAdvance(self._text) + 35)
        self.setFixedSize(max(width, 58), self._height)
        if self._pulse:
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()
        self.update()

    def paintEvent(self, event: Any) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        color = QColor(self._TONES.get(self._tone, CYAN))
        bg = QColor(color)
        bg.setAlpha(23)
        edge = QColor(color)
        edge.setAlpha(82)
        p.setBrush(bg)
        p.setPen(QPen(edge, 1.0))
        p.drawRoundedRect(rect, rect.height() / 2.0, rect.height() / 2.0)
        dot = QPointF(14.0, self.height() / 2.0)
        if self._pulse:
            phase = 0.5 + 0.5 * math.sin(time.perf_counter() * 4.5)
            halo = QColor(color)
            halo.setAlpha(int(20 + 75 * phase))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(halo)
            r = 6.0 + 3.5 * phase
            p.drawEllipse(dot, r, r)
            core_color = color.lighter(125)
        else:
            core_color = color.lighter(112)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(core_color)
        p.drawEllipse(dot, 3.0, 3.0)
        p.setPen(QColor(color.lighter(150)))
        p.setFont(self._font)
        p.drawText(QRectF(23.0, 0.0, self.width() - 30.0, float(self.height())),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._text)
        p.end()


class GlassComboBox(QComboBox):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMaxVisibleItems(12)
        self.view().setTextElideMode(Qt.TextElideMode.ElideRight)
        self._chevron_color = QColor("#80A7C4")

    def paintEvent(self, event: Any) -> None:
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        color = "#4F6880" if not self.isEnabled() else "#80B8D6" if self.underMouse() else "#6B91AE"
        pm = render_icon("chevron-down", color, 14, 2.0)
        p.drawPixmap(QPointF(self.width() - 25, (self.height() - 14) / 2.0), pm)
        p.end()


class SegmentedControl(QFrame):
    changed = Signal(str)

    def __init__(self, options: list[tuple[str, str, str]], value: str, parent: QWidget | None = None, *, compact: bool = False) -> None:
        super().__init__(parent)
        self.setFixedHeight(29 if compact else 35)
        self.setStyleSheet(
            "SegmentedControl { background: rgba(5, 12, 23, 190); border: 1px solid rgba(38, 63, 88, 160); border-radius: 11px; }"
        )
        self._buttons: dict[str, QPushButton] = {}
        layout = QHBoxLayout(self)
        layout.setContentsMargins(3, 3, 3, 3)
        layout.setSpacing(3)
        for key, text, icon_name in options:
            btn = QPushButton(text, self)
            btn.setProperty("variant", "segment")
            btn.setCheckable(True)
            btn.setAutoExclusive(True)
            btn.setFixedHeight(23 if compact else 27)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.setIcon(qicon(icon_name, SUB, 14))
            btn.setIconSize(QSize(14, 14))
            btn.clicked.connect(lambda checked=False, k=key: self._select(k, emit=True))
            layout.addWidget(btn, 1)
            self._buttons[key] = btn
        self._value = value
        self.set_value(value)

    @property
    def value(self) -> str:
        return self._value

    def set_value(self, value: str) -> None:
        if value not in self._buttons:
            return
        self._value = value
        for key, btn in self._buttons.items():
            btn.setChecked(key == value)
            active = key == value
            if active:
                icon_color = "#A4F5FF" if key == "ram" else CYAN_SOFT
            else:
                icon_color = SUB
            btn.setIcon(qicon("memory" if key == "ram" else "disk", icon_color, 14))

    def _select(self, key: str, emit: bool = False) -> None:
        self.set_value(key)
        if emit:
            self.changed.emit(key)


class ProgressRing(QWidget):
    """Concentric aperture progress gauge with a rotating indeterminate arc."""

    def __init__(self, parent: QWidget | None = None, diameter: int = 136) -> None:
        super().__init__(parent)
        self._progress = 0.0
        self._status = "idle"
        self._display = 0.0
        self._anim_start = time.perf_counter()
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)
        self.setFixedSize(diameter, diameter)

    def set_state(self, progress: float, status: str) -> None:
        previous = self._status
        self._progress = max(0.0, min(1.0, float(progress)))
        self._status = status
        if status == "running":
            if previous != "running":
                self._anim_start = time.perf_counter()
                if self._progress <= 0.001:
                    self._display = 0.0
            if not self._timer.isActive():
                self._timer.start()
        elif status in ("idle", "cancelled"):
            self._display = self._progress
            self._timer.stop()
        elif status == "completed":
            self._display = 1.0
            self._timer.stop()
        elif status == "failed":
            self._timer.stop()
        else:
            self._timer.stop()
        self.update()

    def _tick(self) -> None:
        # Smoothly chase the actual progress so frame writes feel physical, not steppy.
        target = self._progress
        if self._status == "completed":
            target = 1.0
        self._display += (target - self._display) * 0.17
        if abs(target - self._display) < 0.001:
            self._display = target
        self.update()

    def paintEvent(self, event: Any) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        center = QPointF(w / 2.0, h / 2.0)
        radius = min(w, h) * 0.385
        now = time.perf_counter()
        status = self._status
        active = status == "running"
        done = status == "completed"

        # Inner atmospheric glow.
        glow_color = QColor(GREEN if done else CYAN)
        inner = QRadialGradient(center, radius * 1.02)
        glow_alpha = 24 if status == "idle" else 58 if done else 44 if active else 28
        c1 = QColor(glow_color)
        c1.setAlpha(glow_alpha)
        c2 = QColor(glow_color)
        c2.setAlpha(0)
        inner.setColorAt(0.0, c1)
        inner.setColorAt(0.55, QColor(c1.red(), c1.green(), c1.blue(), int(glow_alpha * 0.42)))
        inner.setColorAt(1.0, c2)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(inner)
        p.drawEllipse(center, radius * 1.02, radius * 1.02)

        # Fine engineering ticks.
        p.save()
        p.translate(center)
        for i in range(60):
            angle = i * 6.0
            major = i % 5 == 0
            p.save()
            p.rotate(angle)
            alpha = 86 if major else 38
            p.setPen(QPen(QColor(109, 173, 221, alpha), 1.0))
            r_in = radius + 10.5
            r_out = radius + (14.0 if major else 12.2)
            p.drawLine(QPointF(0, -r_in), QPointF(0, -r_out))
            p.restore()
        p.restore()

        ring_rect = QRectF(center.x() - radius, center.y() - radius, radius * 2, radius * 2)
        bg_pen = QPen(QColor("#17304A"), 8.5)
        bg_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(bg_pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(ring_rect)

        if active:
            display = self._display if self._progress > 0.01 else 0.0
            if self._progress <= 0.01:
                # Master Look IR is compiling: show an energetic comet orbiting the ring.
                span = 80 * 16
                angle = ((now - self._anim_start) * 155.0) % 360.0
                pen = QPen(QColor("#55E9FF"), 3.0)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                p.setPen(pen)
                p.drawArc(ring_rect, int((90 - angle) * 16), int(-span))
                pen2 = QPen(QColor(170, 246, 255, 140), 1.3)
                p.setPen(pen2)
                p.drawArc(ring_rect.adjusted(5, 5, -5, -5), int((90 - angle - 16) * 16), int(-(span - 34)))
            else:
                self._paint_arc(p, center, radius, display, active=True)
        elif done:
            self._paint_arc(p, center, radius, 1.0, active=False, color_override=GREEN)
        elif self._display > 0.003:
            dim = status in ("paused", "cancelled", "failed")
            self._paint_arc(p, center, radius, self._display, active=False, dim=dim)

        # Center readout.
        display_value = 1.0 if done else self._display
        percent = int(round(display_value * 100))
        if status == "idle":
            percent_text = "0%"
            value_color = "#506D8A"
            caption = "IDLE"
            caption_color = "#516E88"
        elif done:
            percent_text = "100%"
            value_color = "#CCFFEF"
            caption = "SEALED"
            caption_color = GREEN
        elif status == "cancelled":
            percent_text = f"{percent}%"
            value_color = "#A3B7CC"
            caption = "CANCELLED"
            caption_color = AMBER
        elif status == "failed":
            value_color = "#FF9CAE"
            percent_text = f"{percent}%"
            caption = "ABORTED"
            caption_color = ROSE
        elif status == "paused":
            value_color = "#FFE2AC"
            percent_text = f"{percent}%"
            caption = "PAUSED"
            caption_color = AMBER
        else:
            value_color = "#F1FCFF"
            percent_text = f"{percent}%"
            caption = "COMPILING"
            caption_color = CYAN
        p.setPen(QColor(value_color))
        p.setFont(make_font(32, 600, "Space Grotesk"))
        p.drawText(QRectF(center.x() - 58, center.y() - 31, 116, 39), Qt.AlignmentFlag.AlignCenter, percent_text)
        p.setPen(QColor(caption_color))
        p.setFont(make_font(8, 700, "Space Grotesk", spacing=1.6))
        p.drawText(QRectF(center.x() - 58, center.y() + 12, 116, 16), Qt.AlignmentFlag.AlignCenter, caption)
        p.end()

    def _paint_arc(self, p: QPainter, center: QPointF, radius: float, progress: float,
                   *, active: bool, dim: bool = False, color_override: str | None = None) -> None:
        rect = QRectF(center.x() - radius, center.y() - radius, radius * 2, radius * 2)
        span = int(-max(0.0, min(1.0, progress)) * 360 * 16)
        gradient = QConicalGradient(center, 92)
        if color_override == GREEN:
            colors = [QColor("#4AF2B3"), QColor("#36E7FF"), QColor("#6CEBFF"), QColor("#4AF2B3")]
        elif dim:
            colors = [QColor("#B8955F"), QColor("#829EBB"), QColor("#B8955F"), QColor("#B8955F")]
        else:
            colors = [QColor("#36E7FF"), QColor("#4C8DFF"), QColor("#9B7BFF"), QColor("#36E7FF")]
        gradient.setColorAt(0.0, colors[0])
        gradient.setColorAt(0.36, colors[1])
        gradient.setColorAt(0.70, colors[2])
        gradient.setColorAt(1.0, colors[3])
        # Soft outer bloom.
        if not dim:
            halo_pen = QPen(QColor(54, 231, 255 if not color_override else 74, 48), 15.0)
            halo_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(halo_pen)
            p.drawArc(rect, 90 * 16, span)
        pen = QPen(QBrush(gradient), 8.5)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.drawArc(rect, 90 * 16, span)
        # Bright leading spark.
        if progress > 0.005 and progress < 0.999:
            angle_rad = math.radians(90.0 - progress * 360.0)
            tip = QPointF(center.x() + radius * math.cos(angle_rad), center.y() - radius * math.sin(angle_rad))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(232, 252, 255, 210 if active else 125))
            p.drawEllipse(tip, 2.1, 2.1)


class Sparkline(QWidget):
    """Live generation throughput strip chart."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._points: list[float] = []
        self.setFixedHeight(42)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def reset(self) -> None:
        self._points.clear()
        self.update()

    def push(self, value: float) -> None:
        v = max(0.0, float(value))
        self._points.append(v)
        del self._points[:-70]
        self.update()

    def paintEvent(self, event: Any) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        # Plot bed.
        bed = QRectF(0.5, 0.5, w - 1.0, h - 1.0)
        p.setPen(QPen(QColor(36, 65, 91, 110), 1.0))
        p.setBrush(QColor(5, 12, 23, 125))
        p.drawRoundedRect(bed, 8.0, 8.0)
        plot = QRectF(7.0, 6.0, w - 14.0, h - 13.0)
        for frac in (0.25, 0.5, 0.75):
            y = plot.top() + plot.height() * frac
            p.setPen(QPen(QColor(81, 132, 170, 27), 1.0, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
        pts = self._points[-70:]
        if len(pts) < 2 or max(pts) <= 0:
            p.setPen(QPen(QColor(104, 137, 170, 125), 1.0))
            p.setFont(make_font(8, 600, "Space Grotesk", spacing=1.25))
            p.drawText(plot, Qt.AlignmentFlag.AlignCenter, "AWAITING TELEMETRY")
            p.end()
            return
        peak = max(pts)
        top_value = max(1.0, peak * 1.16)
        n = len(pts)
        coords: list[QPointF] = []
        for i, value in enumerate(pts):
            x = plot.left() + (i / max(1, n - 1)) * plot.width()
            y = plot.bottom() - (value / top_value) * plot.height()
            coords.append(QPointF(x, y))
        line = QPainterPath()
        line.moveTo(coords[0])
        for i in range(1, len(coords)):
            prev, cur = coords[i - 1], coords[i]
            mid_x = (prev.x() + cur.x()) / 2.0
            line.cubicTo(QPointF(mid_x, prev.y()), QPointF(mid_x, cur.y()), cur)
        fill = QPainterPath(line)
        fill.lineTo(coords[-1].x(), plot.bottom())
        fill.lineTo(coords[0].x(), plot.bottom())
        fill.closeSubpath()
        area = QLinearGradient(0, plot.top(), 0, plot.bottom())
        area.setColorAt(0.0, QColor(54, 231, 255, 86))
        area.setColorAt(1.0, QColor(54, 231, 255, 0))
        p.fillPath(fill, area)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(54, 231, 255, 48), 3.6))
        p.drawPath(line)
        grad = QLinearGradient(plot.left(), 0, plot.right(), 0)
        grad.setColorAt(0.0, QColor("#4C8DFF"))
        grad.setColorAt(0.55, QColor("#36E7FF"))
        grad.setColorAt(1.0, QColor("#8CF3FF"))
        p.setPen(QPen(QBrush(grad), 1.65))
        p.drawPath(line)
        end = coords[-1]
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(54, 231, 255, 55))
        p.drawEllipse(end, 4.5, 4.5)
        p.setBrush(QColor("#DDFBFF"))
        p.drawEllipse(end, 1.8, 1.8)
        p.end()


class CoreMatrix(QWidget):
    """Every configured AI core as a pulsing tile, from 1 to 100 lanes."""

    _COLORS = {
        "idle": QColor("#193047"), "thinking": QColor(CYAN), "rendering": QColor("#B091FF"),
        "done": QColor(GREEN), "error": QColor(ROSE),
    }

    def __init__(self, concurrency: int = 5, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._slots = [{"id": i + 1, "state": "idle"} for i in range(max(1, concurrency))]
        self._status = "idle"
        self.setFixedHeight(64)
        self.setMinimumWidth(120)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._timer = QTimer(self)
        self._timer.setInterval(45)
        self._timer.timeout.connect(self.update)
        self.setToolTip("青色：AI 解析指令/结果中   ·   紫色：C11 内核与参考校验中   ·   绿色：已写入缓存   ·   暗色：待命")

    def set_concurrency(self, concurrency: int) -> None:
        concurrency = max(1, min(100, int(concurrency)))
        self._slots = [{"id": i + 1, "state": "idle"} for i in range(concurrency)]
        self._status = "idle"
        self._timer.stop()
        self.update()

    def set_slots(self, slots: list[dict[str, Any]], status: str) -> None:
        if slots:
            self._slots = [dict(s) for s in slots]
        self._status = status
        active = status == "running" and any(s.get("state") in ("thinking", "rendering") for s in self._slots)
        if active:
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()
        self.update()

    def paintEvent(self, event: Any) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        n = max(1, len(self._slots))
        cols = min(10, n)
        rows = int(math.ceil(n / cols))
        gap_x = 5.0 if cols <= 6 else 4.0
        gap_y = 4.0 if rows <= 3 else 3.0
        cell_w = (w - gap_x * (cols - 1)) / cols
        if rows == 1:
            max_h = 22.0
        elif rows == 2:
            max_h = 16.0
        else:
            max_h = max(3.0, (h - gap_y * (rows - 1)) / rows)
        cell_h = min(max_h, (h - gap_y * (rows - 1)) / rows)
        total_h = rows * cell_h + (rows - 1) * gap_y
        y0 = (h - total_h) / 2.0
        now = time.perf_counter()
        for i, slot in enumerate(self._slots):
            row, col = divmod(i, cols)
            x = col * (cell_w + gap_x)
            y = y0 + row * (cell_h + gap_y)
            # Center incomplete last row for a more composed matrix.
            if row == rows - 1 and n % cols:
                count_last = n % cols
                last_w = count_last * cell_w + (count_last - 1) * gap_x
                x += (w - last_w) / 2.0
            rect = QRectF(x, y, cell_w, cell_h)
            radius = min(5.0, cell_h / 2.0)
            state = str(slot.get("state") or "idle")
            color = QColor(self._COLORS.get(state, self._COLORS["idle"]))
            if state == "thinking":
                pulse = 0.65 + 0.35 * math.sin(now * 4.8 + i * 0.68)
                halo = QColor(color)
                halo.setAlpha(int(35 * pulse))
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(halo)
                p.drawRoundedRect(rect.adjusted(-2.2, -2.2, 2.2, 2.2), radius + 2.2, radius + 2.2)
                fill = QColor(color)
                fill.setAlpha(int(145 + 90 * pulse))
            elif state == "rendering":
                pulse = 0.62 + 0.38 * math.sin(now * 5.4 + i * 0.47)
                halo = QColor(color)
                halo.setAlpha(int(38 * pulse))
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(halo)
                p.drawRoundedRect(rect.adjusted(-2.2, -2.2, 2.2, 2.2), radius + 2.2, radius + 2.2)
                fill = QColor(color)
                fill.setAlpha(int(165 + 75 * pulse))
            elif state == "done":
                fill = QColor(color)
                fill.setAlpha(205)
            elif state == "error":
                fill = QColor(color)
                fill.setAlpha(210)
            else:
                fill = color
            gradient = QLinearGradient(rect.topLeft(), rect.bottomRight())
            gradient.setColorAt(0.0, fill.lighter(118))
            gradient.setColorAt(1.0, fill.darker(112))
            p.setBrush(gradient)
            if state == "idle":
                p.setPen(QPen(QColor(64, 100, 136, 125), 1.0))
            else:
                p.setPen(QPen(QColor(220, 248, 255, 55 if state != "done" else 80), 1.0))
            p.drawRoundedRect(rect, radius, radius)
            if cell_h >= 13.0 and cell_w >= 28.0:
                if state in ("thinking", "rendering", "done", "error"):
                    p.setPen(QColor(4, 16, 28, 190 if state in ("thinking", "rendering", "done") else 225))
                else:
                    p.setPen(QColor(95, 128, 157, 170))
                p.setFont(make_font(9, 700, "JetBrains Mono"))
                p.drawText(rect, Qt.AlignmentFlag.AlignCenter, f"{i + 1:02d}")
        p.end()


class StatTile(QFrame):
    def __init__(self, title: str, value: str = "--", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setStyleSheet(
            "QFrame { background: rgba(6, 14, 26, 165); border: 1px solid rgba(39, 67, 94, 130); border-radius: 10px; }"
            "QLabel { border: none; background: transparent; }"
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(11, 5, 10, 5)
        layout.setSpacing(0)
        self.title = label(title, 10, 500, SUB)
        self.value = label(value, 18, 600, TEXT, "Space Grotesk")
        layout.addWidget(self.title)
        layout.addWidget(self.value)
        self.setMinimumHeight(45)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_value(self, value: str, color: str | None = None) -> None:
        self.value.setText(value)
        if color:
            self.value.setStyleSheet(f"color: {color}; border: none; background: transparent;")


class Chip(QLabel):
    """Small frosted tag for model capability or style."""

    def __init__(self, text: str, color: str = CYAN_SOFT, parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setFont(make_font(8, 700, "Space Grotesk", spacing=1.1))
        c = QColor(color)
        self.setStyleSheet(
            f"color: {color}; background: rgba({c.red()}, {c.green()}, {c.blue()}, 24);"
            f"border: 1px solid rgba({c.red()}, {c.green()}, {c.blue()}, 82); border-radius: 8px; padding: 2px 7px;"
        )
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)


class VLine(QWidget):
    def __init__(self, height: int = 20, color: str = "#24415B", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._color = QColor(color)
        self.setFixedSize(1, height)

    def paintEvent(self, event: Any) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), self._color)
        p.end()


class TitleBar(QWidget):
    settingsRequested = Signal()
    libraryRequested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(48)
        self._drag_offset: QPoint | None = None
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 0, 0, 0)
        layout.setSpacing(9)
        layout.addWidget(LogoMark(36))
        brand = label("AETHER", 20, 700, "#F4FBFF", "Space Grotesk", spacing=2.0)
        layout.addWidget(brand)
        layout.addSpacing(1)
        slash = label("/", 16, 400, "#3E6585", "Space Grotesk")
        layout.addWidget(slash)
        sub = label("AI 虚拟显卡", 13, 600, "#B7D0E5")
        layout.addWidget(sub)
        version = QLabel("DETERMINISTIC · 2.0")
        version.setFont(make_font(8, 700, "Space Grotesk", spacing=1.2))
        version.setStyleSheet("color: #77DCEF; background: rgba(54,231,255,22); border: 1px solid rgba(54,231,255,70); border-radius: 8px; padding: 3px 7px;")
        version.setFixedHeight(22)
        version.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addSpacing(4)
        layout.addWidget(version, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addStretch(1)
        self.api_pill = StatusPill("API 已配置", "success")
        layout.addWidget(self.api_pill)
        layout.addSpacing(2)
        self.library_btn = make_button("缓存库", "quiet", "archive", icon_color="#9BDEF1", height=32)
        self.library_btn.setFixedWidth(88)
        self.library_btn.clicked.connect(lambda checked=False: self.libraryRequested.emit())
        layout.addWidget(self.library_btn)
        self.settings_btn = IconButton("settings", size=34, icon_size=17, color="#9BB7CE", tooltip="模型与网关设置")
        self.settings_btn.clicked.connect(lambda checked=False: self.settingsRequested.emit())
        layout.addWidget(self.settings_btn)
        layout.addSpacing(4)
        layout.addWidget(VLine(20, "#28445D"))
        layout.addSpacing(3)
        self.min_btn = IconButton("minimize", size=34, icon_size=17, color="#9BB7CE", tooltip="最小化 · 自动归还 GPU")
        self.max_btn = IconButton("maximize", size=34, icon_size=15, color="#9BB7CE", tooltip="最大化 / 还原")
        self.close_btn = IconButton("x", size=34, icon_size=17, color="#9BB7CE", hover_color="#FFE3E8",
                                    accent=ROSE, tooltip="退出 AETHER")
        layout.addWidget(self.min_btn)
        layout.addWidget(self.max_btn)
        layout.addWidget(self.close_btn)

    def set_api_pill(self, text: str, tone: str, pulse: bool = False) -> None:
        self.api_pill.set_status(text, tone, pulse=pulse)

    def set_maximized(self, maximized: bool) -> None:
        self.max_btn._icon_name = "restore" if maximized else "maximize"
        self.max_btn.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            window = self.window()
            if window.isMaximized():
                # Native drag restores a maximized window gracefully.
                handle = window.windowHandle()
                if handle is not None and handle.startSystemMove():
                    event.accept()
                    return
            self._drag_offset = event.globalPosition().toPoint() - window.frameGeometry().topLeft()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            window = self.window()
            if window.isMaximized():
                self._drag_offset = None
                handle = window.windowHandle()
                if handle is not None:
                    handle.startSystemMove()
                return
            window.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._drag_offset = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            window = self.window()
            if window.isMaximized():
                window.showNormal()
            else:
                window.showMaximized()
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)


class Toast(QWidget):
    """In-window glass toast overlay; never steals focus."""

    _TONES = {"info": CYAN, "success": GREEN, "warn": AMBER, "error": ROSE}

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self._text = ""
        self._level = "info"
        self._font = make_font(12, 600)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)
        self.hide()

    def show_message(self, text: str, level: str = "info", duration: int | None = None) -> None:
        self._text = text
        self._level = level if level in self._TONES else "info"
        parent = self.parentWidget()
        max_width = max(320, min(740, parent.width() - 90 if parent else 720))
        fm = QFontMetrics(self._font)
        bounds = fm.boundingRect(QRect(0, 0, max_width - 82, 600), Qt.TextFlag.TextWordWrap, text)
        width = min(max_width, max(250, bounds.width() + 86))
        height = max(46, bounds.height() + 25)
        self.setFixedSize(int(width), int(height))
        self.reposition()
        self.show()
        self.raise_()
        self.update()
        self._timer.start(duration if duration is not None else (6200 if self._level == "error" else 3800))

    def reposition(self) -> None:
        parent = self.parentWidget()
        if parent is None:
            return
        x = (parent.width() - self.width()) // 2
        y = 106
        self.move(max(10, x), max(10, y))

    def paintEvent(self, event: Any) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        color = QColor(self._TONES[self._level])
        path = QPainterPath()
        path.addRoundedRect(rect, 14.0, 14.0)
        bg = QLinearGradient(rect.topLeft(), rect.bottomRight())
        bg.setColorAt(0.0, QColor(16, 32, 52, 248))
        bg.setColorAt(1.0, QColor(10, 20, 38, 248))
        p.fillPath(path, bg)
        edge = QColor(color)
        edge.setAlpha(145)
        p.setPen(QPen(edge, 1.0))
        p.drawPath(path)
        icon_name = {"info": "info", "success": "check", "warn": "alert", "error": "alert"}[self._level]
        p.drawPixmap(QPointF(16, (self.height() - 18) / 2), render_icon(icon_name, color.name(), 18))
        p.setPen(QColor("#EFF8FF"))
        p.setFont(self._font)
        text_rect = QRectF(45, 5, self.width() - 60, self.height() - 10)
        p.drawText(text_rect, int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextWordWrap), self._text)
        p.end()


def format_elapsed(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    minutes = int(seconds // 60)
    rest = seconds - minutes * 60
    if minutes >= 100:
        return f"{int(seconds)}s"
    return f"{minutes:02d}:{rest:04.1f}"


def format_timecode(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    minutes = int(seconds // 60)
    rest = seconds - minutes * 60
    return f"{minutes:02d}:{rest:04.1f}"


def format_bytes(size: int | float) -> str:
    value = float(size)
    if value >= 1024 * 1024 * 1024:
        return f"{value / (1024 ** 3):.2f} GB"
    if value >= 1024 * 1024:
        return f"{value / (1024 ** 2):.2f} MB"
    if value >= 1024:
        return f"{value / 1024:.1f} KB"
    return f"{int(value)} B"


def format_rate(value: float) -> str:
    if value >= 1_000_000:
        return f"{value / 1_000_000:.2f}M"
    if value >= 1000:
        return f"{value / 1000:.2f}K"
    return f"{value:.1f}"
