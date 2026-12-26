"""Crisp vector icon set rendered with QtSvg (Lucide-inspired geometry, MIT)."""

from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer


_PATHS: dict[str, str] = {
    "play": '<path d="M8 5.2v13.6a.7.7 0 0 0 1.08.59l10.6-6.8a.7.7 0 0 0 0-1.18L9.08 4.61A.7.7 0 0 0 8 5.2Z" fill="{c}" stroke="none"/>',
    "pause": '<rect x="6" y="4.5" width="4.2" height="15" rx="1" fill="{c}" stroke="none"/><rect x="13.8" y="4.5" width="4.2" height="15" rx="1" fill="{c}" stroke="none"/>',
    "stop": '<rect x="6" y="6" width="12" height="12" rx="2.2" fill="{c}" stroke="none"/>',
    "skip-back": '<path d="M18 5.5v13l-9-6.5 9-6.5Z" fill="{c}" stroke="{c}" stroke-width="{sw}" stroke-linejoin="round"/><path d="M6 5v14" stroke="{c}" stroke-width="{sw}" stroke-linecap="round"/>',
    "skip-forward": '<path d="M6 5.5v13l9-6.5-9-6.5Z" fill="{c}" stroke="{c}" stroke-width="{sw}" stroke-linejoin="round"/><path d="M18 5v14" stroke="{c}" stroke-width="{sw}" stroke-linecap="round"/>',
    "loop": '<path d="m17 2 4 4-4 4"/><path d="M3 11V9a3 3 0 0 1 3-3h15"/><path d="m7 22-4-4 4-4"/><path d="M21 13v2a3 3 0 0 1-3 3H3"/>',
    "film": '<rect x="3" y="4" width="18" height="16" rx="3"/><path d="M7 4v16M17 4v16M3 9h4M17 9h4M3 15h4M17 15h4"/>',
    "image": '<rect x="3" y="3" width="18" height="18" rx="3"/><circle cx="8.5" cy="8.5" r="1.6"/><path d="m21 15-5-5L5 21"/>',
    "layers": '<path d="m12 2 9.5 5L12 12 2.5 7 12 2Z"/><path d="m2.5 12 9.5 5 9.5-5"/><path d="m2.5 17 9.5 5 9.5-5"/>',
    "folder": '<path d="M3 7a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7Z"/>',
    "folder-open": '<path d="M3 8V6a2 2 0 0 1 2-2h5l2 2h6a2 2 0 0 1 2 2v1"/><path d="M3.5 9h17.2a1 1 0 0 1 .95 1.3l-2.2 7.2a2 2 0 0 1-1.9 1.4H5.2a2 2 0 0 1-1.9-1.4L2.55 10.3A1 1 0 0 1 3.5 9Z"/>',
    "settings": '<path d="M12 15.5a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7Z"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.68 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.68a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06A1.65 1.65 0 0 0 19.32 9c.14.6.64 1.04 1.26 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1Z"/>',
    "minimize": '<path d="M5 12h14"/>',
    "maximize": '<rect x="5" y="5" width="14" height="14" rx="2.4"/>',
    "restore": '<rect x="4" y="8" width="12" height="12" rx="2.2"/><path d="M8 8V6a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-2"/>',
    "x": '<path d="M6 6l12 12M18 6 6 18"/>',
    "shield": '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10Z"/><path d="m9 12 2 2 4-4"/>',
    "shield-off": '<path d="M19.7 14A10.7 10.7 0 0 0 20 12V5l-8-3-4.5 1.7"/><path d="M4.6 4.7 4 5v7c0 6 8 10 8 10 2.3-1.1 4.2-2.5 5.3-4.2"/><path d="m2 2 20 20"/>',
    "target": '<circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="4"/><path d="M12 1.5v4M12 18.5v4M1.5 12h4M18.5 12h4"/>',
    "crosshair": '<circle cx="12" cy="12" r="8"/><path d="M12 2v5M12 17v5M2 12h5M17 12h5"/><circle cx="12" cy="12" r="1.3" fill="{c}" stroke="none"/>',
    "sparkles": '<path d="m12 3 1.8 4.9a2 2 0 0 0 1.2 1.2l4.9 1.8-4.9 1.8a2 2 0 0 0-1.2 1.2L12 18.8l-1.8-4.9a2 2 0 0 0-1.2-1.2L4.1 11l4.9-1.8a2 2 0 0 0 1.2-1.2L12 3Z" fill="{c}" stroke="none"/><path d="m19 16 .72 1.9a.8.8 0 0 0 .46.46L22 19l-1.82.64a.8.8 0 0 0-.46.46L19 22l-.72-1.9a.8.8 0 0 0-.46-.46L16 19l1.82-.64a.8.8 0 0 0 .46-.46L19 16Z" fill="{c}" stroke="none"/><path d="m5 2 .6 1.6a.7.7 0 0 0 .4.4L7.6 4.6 6 5.2a.7.7 0 0 0-.4.4L5 7.2l-.6-1.6a.7.7 0 0 0-.4-.4L2.4 4.6 4 4a.7.7 0 0 0 .4-.4L5 2Z" fill="{c}" stroke="none"/>',
    "zap": '<path d="M13 2 4.2 13.2a.5.5 0 0 0 .4.8h6.1l-1 8 8.9-11.2a.5.5 0 0 0-.4-.8h-6.1l.9-8Z"/>',
    "cpu": '<rect x="6" y="6" width="12" height="12" rx="2.3"/><rect x="9.3" y="9.3" width="5.4" height="5.4" rx="1"/><path d="M9 2.5V6M15 2.5V6M9 18v3.5M15 18v3.5M2.5 9H6M2.5 15H6M18 9h3.5M18 15h3.5"/>',
    "chip": '<rect x="4" y="4" width="16" height="16" rx="3"/><path d="M8 8h8v8H8z"/><path d="M9 1.8v2.2M15 1.8v2.2M9 20v2.2M15 20v2.2M1.8 9H4M1.8 15H4M20 9h2.2M20 15h2.2"/>',
    "archive": '<rect x="3" y="4" width="18" height="5" rx="1.6"/><path d="M5 9v9a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V9"/><path d="M10 13h4"/>',
    "database": '<ellipse cx="12" cy="5.5" rx="8" ry="3.2"/><path d="M4 5.5v6c0 1.8 3.6 3.2 8 3.2s8-1.4 8-3.2v-6"/><path d="M4 11.5v6c0 1.8 3.6 3.2 8 3.2s8-1.4 8-3.2v-6"/>',
    "memory": '<rect x="3" y="7" width="18" height="10" rx="2"/><path d="M7 10.5v3M11 10.5v3M15 10.5v3"/><path d="M6 17v2.5M10 17v2.5M14 17v2.5M18 17v2.5M6 4.5V7M10 4.5V7M14 4.5V7M18 4.5V7"/>',
    "disk": '<rect x="3" y="12" width="18" height="8" rx="2.2"/><path d="M5.5 12 8 4.5h8L18.5 12"/><circle cx="17" cy="16" r="1" fill="{c}" stroke="none"/><path d="M7 16h5"/>',
    "refresh": '<path d="M20 7v5h-5"/><path d="M4 17v-5h5"/><path d="M6.1 8.3A7.2 7.2 0 0 1 19.9 12M4 12a7.2 7.2 0 0 0 13.8 3.7"/>',
    "check": '<path d="m4.5 12.5 5 5 10-11"/>',
    "alert": '<path d="M10.3 3.8 2.6 17a2 2 0 0 0 1.7 3h15.4a2 2 0 0 0 1.7-3L13.7 3.8a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4.2"/><circle cx="12" cy="16.7" r=".9" fill="{c}" stroke="none"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v5"/><circle cx="12" cy="7.7" r=".9" fill="{c}" stroke="none"/>',
    "chevron-down": '<path d="m6 9 6 6 6-6"/>',
    "eye": '<path d="M2.2 12S5.8 5.5 12 5.5 21.8 12 21.8 12 18.2 18.5 12 18.5 2.2 12 2.2 12Z"/><circle cx="12" cy="12" r="3"/>',
    "eye-off": '<path d="m3 3 18 18"/><path d="M10.6 6c.46-.08.93-.12 1.4-.12 6.2 0 9.8 6.12 9.8 6.12a16 16 0 0 1-2.25 3.02M6.2 6.8A16 16 0 0 0 2.2 12S5.8 18.12 12 18.12c1.25 0 2.42-.24 3.5-.62"/><path d="M9.9 9.9a3 3 0 0 0 4.2 4.2"/>',
    "trash": '<path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6M14 11v6"/>',
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.2 1.9"/>',
    "activity": '<path d="M2.5 12h4l2.5-7 5.4 14 2.5-7h4.6"/>',
    "arrow-up-right": '<path d="M7 17 17 7M8 7h9v9"/>',
    "download": '<path d="M12 3v12M7.5 10.5 12 15l4.5-4.5"/><path d="M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2"/>',
    "palette": '<path d="M12 3a9 9 0 1 0 0 18h1.5a1.8 1.8 0 0 0 1.2-3.1 1.8 1.8 0 0 1 1.2-3.1H19a2 2 0 0 0 2-2.1A9 9 0 0 0 12 3Z"/><circle cx="7.8" cy="11" r="1" fill="{c}" stroke="none"/><circle cx="10.2" cy="7.5" r="1" fill="{c}" stroke="none"/><circle cx="14.8" cy="7.3" r="1" fill="{c}" stroke="none"/><circle cx="17.6" cy="10.8" r="1" fill="{c}" stroke="none"/>',
    "wand": '<path d="m15 4 5 5L8.5 20.5a2 2 0 0 1-2.8 0L4 18.8a2 2 0 0 1 0-2.8L15 4Z"/><path d="m13 6 5 5M6 4v3M4.5 5.5h3M19 15v3M17.5 16.5h3"/>',
    "maximize-2": '<path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7"/>',
}


@lru_cache(maxsize=256)
def render_icon(name: str, color: str, size: int = 18, stroke: float = 1.8, dpr: float = 2.0) -> QPixmap:
    body = _PATHS.get(name, _PATHS["info"])
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" '
        f'stroke-width="{stroke}" stroke-linecap="round" stroke-linejoin="round">{body.format(c=color, sw=stroke)}</svg>'
    )
    pixel = max(1, int(round(size * dpr)))
    image = QImage(pixel, pixel, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    renderer.render(painter, QRectF(0, 0, pixel, pixel))
    painter.end()
    pixmap = QPixmap.fromImage(image)
    pixmap.setDevicePixelRatio(dpr)
    return pixmap


def qicon(name: str, color: str, size: int = 18, disabled_color: str = "#51677E", stroke: float = 1.8) -> QIcon:
    icon = QIcon()
    icon.addPixmap(render_icon(name, color, size, stroke), QIcon.Mode.Normal, QIcon.State.Off)
    icon.addPixmap(render_icon(name, color, size, stroke), QIcon.Mode.Active, QIcon.State.Off)
    icon.addPixmap(render_icon(name, disabled_color, size, stroke), QIcon.Mode.Disabled, QIcon.State.Off)
    return icon


def color_hex(color: QColor | str) -> str:
    return color.name(QColor.NameFormat.HexRgb) if isinstance(color, QColor) else str(color)
