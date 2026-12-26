"""Glassmorphic modal dialogs: deterministic gateway settings, 3D instruction chooser, cache library."""

from __future__ import annotations

import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QEvent, QPoint, QSize, Qt, QTimer, Signal, QObject
from PySide6.QtGui import QFontMetrics, QMouseEvent
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDoubleSpinBox, QFrame, QGridLayout, QHBoxLayout, QLabel,
    QLineEdit, QPushButton, QScrollArea, QSizePolicy, QSpinBox, QTextEdit, QVBoxLayout, QWidget,
)

from ..config import AppSettings, DEFAULT_BASE_URL, DEFAULT_MODEL
from ..core.ai_client import fetch_models, test_chat
from ..core.cache import CacheError, delete_disk_cache, list_disk_caches
from ..core.gpu_ir import make_cube_program, make_octahedron_program, make_pure_math_program
from .icons import qicon
from .theme import (
    AMBER, BLUE, CYAN, CYAN_SOFT, GREEN, MAGENTA, MUTED, ROSE, SUB, TEXT, TEXT_SOFT,
    VIOLET, make_font,
)
from .widgets import (
    Chip, GlassComboBox, GlassPanel, IconButton, LogoMark, StatTile, StatusPill, VLine,
    format_bytes, format_elapsed, kicker, label, make_button, set_label_color,
)


MODEL_CHOICES = [
    DEFAULT_MODEL,
    "deepseek-v4.1-flash-1017",
    "deepseek-v4-flash-0731",
    "deepseek-flash",
    "glm-5.3-flash",
    "qwen3.8-flash",
]


class _BaseDialog(QDialog):
    def __init__(self, parent: QWidget | None, *, kicker_text: str, title_text: str, subtitle: str,
                 width: int, height: int, icon_name: str = "sparkles", accent: str = CYAN) -> None:
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setModal(True)
        self.setFixedSize(width, height)
        self._drag_offset: QPoint | None = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.panel = GlassPanel(self, radius=20, accent=accent)
        outer.addWidget(self.panel)
        self.content = QVBoxLayout(self.panel)
        self.content.setContentsMargins(24, 19, 24, 19)
        self.content.setSpacing(0)

        header = QHBoxLayout()
        header.setSpacing(12)
        glyph = QLabel()
        glyph.setFixedSize(42, 42)
        glyph.setAlignment(Qt.AlignmentFlag.AlignCenter)
        glyph.setPixmap(qicon(icon_name, accent, 23).pixmap(23, 23))
        glyph.setStyleSheet(
            f"background: rgba({QColorTuple(accent)}, 24); border: 1px solid rgba({QColorTuple(accent)}, 86); border-radius: 12px;"
        )
        header.addWidget(glyph, 0, Qt.AlignmentFlag.AlignTop)
        titles = QVBoxLayout()
        titles.setSpacing(1)
        titles.addWidget(kicker(kicker_text, accent))
        self.title_label = label(title_text, 21, 600, "#F2FAFF", "Manrope")
        titles.addWidget(self.title_label)
        header.addLayout(titles, 1)
        self.close_btn = IconButton("x", size=32, icon_size=16, color="#8CA7C0", tooltip="关闭")
        self.close_btn.clicked.connect(self.reject)
        header.addWidget(self.close_btn, 0, Qt.AlignmentFlag.AlignTop)
        self.content.addLayout(header)
        if subtitle:
            sub = label(subtitle, 11, 400, SUB)
            sub.setWordWrap(True)
            self.content.addSpacing(7)
            self.content.addWidget(sub)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and event.position().y() < 98:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._drag_offset = None
        super().mouseReleaseEvent(event)

    def add_divider(self, margin_v: int = 10) -> None:
        wrap = QWidget(self.panel)
        wrap.setFixedHeight(margin_v * 2 + 1)
        line = QWidget(wrap)
        line.setGeometry(0, margin_v, self.width() - 48, 1)
        line.setStyleSheet("background: rgba(75, 112, 145, 90);")
        self.content.addWidget(wrap)


def QColorTuple(color: str) -> str:
    from PySide6.QtGui import QColor
    c = QColor(color)
    return f"{c.red()}, {c.green()}, {c.blue()}"


class _Bridge(QObject):
    done = Signal(object)


class SettingsDialog(_BaseDialog):
    def __init__(self, parent: QWidget | None, settings: AppSettings) -> None:
        super().__init__(
            parent, kicker_text="GATEWAY CONFIGURATION", title_text="连接模型网关",
            subtitle="配置确定性工具调用所用的 OpenAI 兼容网关、模型名称与计算护栏。密钥只保存在本机。",
            width=662, height=698, icon_name="cpu",
        )
        self._original = settings.copy()
        self.result_settings: AppSettings | None = None
        self._bridge = _Bridge(self)
        self._bridge.done.connect(self._on_worker_done)
        self._busy_kind = ""
        self.content.addSpacing(13)
        self.content.addWidget(kicker("01  /  模型网关"))
        self.content.addSpacing(8)

        def field_label(text: str) -> QLabel:
            return label(text, 11, 600, "#9EB7D0")

        self.url_edit = QLineEdit(settings.base_url)
        self.url_edit.setPlaceholderText("https://gateway.example.com/v1")
        self.url_edit.setClearButtonEnabled(False)
        self.content.addWidget(field_label("Base URL · OpenAI 兼容接口"))
        self.content.addSpacing(4)
        self.content.addWidget(self.url_edit)
        self.content.addSpacing(8)
        self.content.addWidget(field_label("API Key · 访问密钥"))
        self.content.addSpacing(4)
        key_row = QHBoxLayout()
        key_row.setSpacing(6)
        self.key_edit = QLineEdit(settings.api_key)
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_edit.setPlaceholderText("sk-…")
        key_row.addWidget(self.key_edit, 1)
        self.eye_btn = IconButton("eye", size=36, icon_size=17, color="#82A9C7", tooltip="显示 / 隐藏密钥")
        self.eye_btn.clicked.connect(self._toggle_secret)
        key_row.addWidget(self.eye_btn)
        self.content.addLayout(key_row)
        self.content.addSpacing(8)
        self.content.addWidget(field_label("模型名称 · 可自由输入或从网关获取"))
        self.content.addSpacing(4)
        model_row = QHBoxLayout()
        model_row.setSpacing(8)
        self.model_combo = GlassComboBox()
        self.model_combo.setEditable(True)
        self.model_combo.setFixedHeight(36)
        self.model_combo.addItems(MODEL_CHOICES)
        if settings.model not in MODEL_CHOICES:
            self.model_combo.addItem(settings.model)
        self.model_combo.setCurrentText(settings.model or DEFAULT_MODEL)
        self.model_combo.lineEdit().setStyleSheet(
            "background: transparent; border: none; padding: 0; color: #ECF7FF; "
            "font-family: 'JetBrains Mono', 'Consolas'; font-size: 12px; font-weight: 500;"
        )
        model_row.addWidget(self.model_combo, 1)
        self.fetch_btn = make_button("获取模型", "quiet", "refresh", icon_color=CYAN_SOFT, height=36)
        self.fetch_btn.setFixedWidth(108)
        self.fetch_btn.clicked.connect(self._fetch_models)
        model_row.addWidget(self.fetch_btn)
        self.content.addLayout(model_row)
        self.add_divider(10)
        self.content.addWidget(kicker("02  /  渲染引擎"))
        self.content.addSpacing(8)
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(7)

        def add_spin(col: int, row: int, text: str, widget: QWidget, tip: str) -> None:
            holder = QVBoxLayout()
            holder.setSpacing(3)
            holder.addWidget(field_label(text))
            widget.setToolTip(tip)
            holder.addWidget(widget)
            grid.addLayout(holder, row, col)

        self.conc_spin = QSpinBox()
        self.conc_spin.setRange(1, 100)
        self.conc_spin.setValue(settings.concurrency)
        self.conc_spin.setSuffix("  路")
        add_spin(0, 0, "默认并发路数", self.conc_spin, "支持 1–100 路异步并发 AI 核心")
        self.frames_spin = QSpinBox()
        self.frames_spin.setRange(1, 120)
        self.frames_spin.setValue(settings.max_video_frames)
        self.frames_spin.setSuffix("  帧")
        add_spin(1, 0, "单视频最大预渲染帧数", self.frames_spin, "超出后均匀采样并保持总时长；控制推理请求量")
        self.ram_spin = QSpinBox()
        self.ram_spin.setRange(64, 8192)
        self.ram_spin.setSingleStep(64)
        self.ram_spin.setValue(settings.ram_limit_mb)
        self.ram_spin.setSuffix("  MB")
        add_spin(0, 1, "内存缓存安全上限", self.ram_spin, "RAM 帧缓冲超过上限时会在开始推理前被拒绝")
        self.timeout_spin = QDoubleSpinBox()
        self.timeout_spin.setRange(15.0, 600.0)
        self.timeout_spin.setSingleStep(5.0)
        self.timeout_spin.setDecimals(0)
        self.timeout_spin.setValue(float(settings.request_timeout))
        self.timeout_spin.setSuffix("  秒")
        add_spin(1, 1, "单次 AI 推理超时", self.timeout_spin, "单次请求的读取超时；网络异常会按退避策略重试")
        self.max_side_spin = QSpinBox()
        self.max_side_spin.setRange(128, 1920)
        self.max_side_spin.setSingleStep(64)
        self.max_side_spin.setValue(int(settings.max_render_side))
        self.max_side_spin.setSuffix("  px")
        add_spin(0, 2, "媒体输出最大边长（护栏）", self.max_side_spin, "新加载的视频/图片将按比例缩放到不超过此长边；3D 分辨率由指令流 width/height 指定")
        guide = label("分辨率与帧数均为可调护栏；3D 指令帧自带 width/height。", 10, 500, "#718BA5")
        guide.setToolTip("3D 渲染指令流可包含独立分辨率；参考真值会与 AI 输出一并缓存用于遥测对照。")
        grid.addWidget(guide, 2, 1, Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignRight)
        self.content.addLayout(grid)
        self.content.addSpacing(8)
        note_row = QHBoxLayout()
        note_row.setSpacing(6)
        shield = QLabel()
        shield.setPixmap(qicon("shield", "#659AB9", 13).pixmap(13, 13))
        note_row.addWidget(shield)
        note_row.addWidget(label("密钥使用 Windows DPAPI 加密保存，不会写入日志或缓存清单。", 10, 500, "#718BA5"))
        note_row.addStretch(1)
        self.content.addLayout(note_row)
        self.content.addStretch(1)
        footer = QHBoxLayout()
        footer.setSpacing(8)
        self.test_btn = make_button("测试连接", "quiet", "zap", icon_color=AMBER, height=36)
        self.test_btn.setFixedWidth(112)
        self.test_btn.clicked.connect(self._test_connection)
        footer.addWidget(self.test_btn)
        self.status_label = label("尚未测试连接", 11, 500, "#6F8CA7")
        self.status_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        footer.addWidget(self.status_label, 1)
        cancel = make_button("取消", "quiet", height=36)
        cancel.setFixedWidth(74)
        cancel.clicked.connect(self.reject)
        footer.addWidget(cancel)
        save = make_button("保存设置", "primary", "check", icon_color="#041925", height=38)
        save.setFixedWidth(124)
        save.clicked.connect(self._save)
        footer.addWidget(save)
        self.content.addLayout(footer)

    def _toggle_secret(self) -> None:
        visible = self.key_edit.echoMode() == QLineEdit.EchoMode.Normal
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password if visible else QLineEdit.EchoMode.Normal)
        self.eye_btn._icon_name = "eye" if visible else "eye-off"
        self.eye_btn.update()

    def _working_copy(self) -> AppSettings | None:
        url = self.url_edit.text().strip().rstrip("/")
        key = self.key_edit.text().strip()
        model = self.model_combo.currentText().strip()
        if not url.startswith(("http://", "https://")):
            self._set_status("Base URL 必须以 http:// 或 https:// 开头", "error")
            return None
        if not key:
            self._set_status("请输入 API Key", "error")
            return None
        if not model:
            self._set_status("请输入模型名称", "error")
            return None
        return self._original.copy(
            base_url=url, api_key=key, model=model, concurrency=self.conc_spin.value(),
            max_video_frames=self.frames_spin.value(), ram_limit_mb=self.ram_spin.value(),
            request_timeout=float(self.timeout_spin.value()),
            max_render_side=int(self.max_side_spin.value()),
        )

    def _set_status(self, text: str, tone: str = "muted") -> None:
        colors = {"muted": "#6F8CA7", "info": CYAN, "success": GREEN, "error": ROSE, "warn": AMBER}
        set_label_color(self.status_label, colors.get(tone, SUB))
        self.status_label.setText(text)
        self.status_label.setToolTip(text)

    def _set_busy(self, busy: bool, kind: str = "") -> None:
        self._busy_kind = kind if busy else ""
        self.test_btn.setEnabled(not busy)
        self.fetch_btn.setEnabled(not busy)
        if busy:
            self._set_status("正在连接 AI 网关…" if kind == "test" else "正在读取模型清单…", "info")
            (self.test_btn if kind == "test" else self.fetch_btn).setText("连接中…" if kind == "test" else "获取中…")
        else:
            self.test_btn.setText("测试连接")
            self.fetch_btn.setText("获取模型")

    def _run_worker(self, kind: str, fn: Callable[[AppSettings], Any], settings: AppSettings) -> None:
        self._set_busy(True, kind)
        bridge = self._bridge

        def work() -> None:
            try:
                result = fn(settings)
            except Exception as exc:  # defensive: worker must always report back
                result = ([], type(exc).__name__) if kind == "models" else (False, "", type(exc).__name__)
            try:
                bridge.done.emit((kind, result))
            except RuntimeError:
                pass

        threading.Thread(target=work, name=f"aether-settings-{kind}", daemon=True).start()

    def _test_connection(self) -> None:
        working = self._working_copy()
        if working is None:
            return
        self._run_worker("test", test_chat, working)

    def _fetch_models(self) -> None:
        working = self._working_copy()
        if working is None:
            return
        self._run_worker("models", fetch_models, working)

    def _on_worker_done(self, payload: object) -> None:
        kind, result = payload  # type: ignore[misc]
        self._set_busy(False)
        if kind == "test":
            ok, content, error = result
            if ok:
                self._set_status("连接成功 · 模型已响应", "success")
            else:
                self._set_status(f"测试失败 · {error}", "error")
        elif kind == "models":
            models, error = result
            if error:
                self._set_status(f"获取失败 · {error}", "error")
                return
            ids = []
            for item in models:
                mid = str(item.get("id") or "").strip()
                if mid and mid not in ids:
                    ids.append(mid)
            current = self.model_combo.currentText().strip()
            existing = {self.model_combo.itemText(i) for i in range(self.model_combo.count())}
            for mid in ids:
                if mid not in existing:
                    self.model_combo.addItem(mid)
            if current:
                self.model_combo.setCurrentText(current)
            self._set_status(f"已获取 {len(ids)} 个可用模型", "success")

    def _save(self) -> None:
        working = self._working_copy()
        if working is None:
            return
        self.result_settings = working
        self.accept()


class ProgramDialog(_BaseDialog):
    """Chooser for deterministic GPU instruction streams. It never generates art."""

    def __init__(self, parent: QWidget | None) -> None:
        super().__init__(
            parent, kicker_text="DETERMINISTIC 3D DRAW STREAMS", title_text="加载 3D 渲染指令流",
            subtitle="真实顶点、索引、MVP 矩阵、光源与材质参数。AI 只解析与校验，像素由 C11 内核确定性计算。",
            width=640, height=450, icon_name="cpu", accent=CYAN,
        )
        self.program: Any = None
        self.choice = ""
        self.content.addSpacing(12)
        self.content.addWidget(kicker("内置指令流  /  BUILT-IN PRESETS", "#6AAED0"))
        self.content.addSpacing(7)
        for caption, detail, icon, factory in (
            ("ROTATING CUBE · 旋转立方体", "24 顶点 / 12 三角形 / 3 盏方向光 / 12 帧 · 320×240 · Blinn-Phong", "cpu", lambda: make_cube_program(320, 240, 12)),
            ("FACETED POLYHEDRON · 八面体", "24 个分面顶点 / 8 个三角形 / 12 帧 · 320×240 · 高光材质", "layers", lambda: make_octahedron_program(320, 240, 12)),
            ("PURE MATH TRIANGLE · 8×6", "单三角形 / 无光照 / 48 像素 · 专用于 AI 纯数学推理模式", "sparkles", make_pure_math_program),
        ):
            btn = QPushButton(f"{caption}    {detail}", self.panel)
            btn.setProperty("variant", "quiet")
            btn.setIcon(qicon(icon, CYAN_SOFT, 16))
            btn.setIconSize(QSize(16, 16))
            btn.setFixedHeight(42)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.clicked.connect(lambda checked=False, f=factory: self._choose_program(f()))
            self.content.addWidget(btn)
            self.content.addSpacing(6)
        self.add_divider(7)
        self.content.addWidget(kicker("外部指令流  /  EXTERNAL MODEL OR STREAM", "#6AAED0"))
        self.content.addSpacing(8)
        row = QHBoxLayout()
        row.setSpacing(7)
        for text, icon, choice in (("OBJ 网格模型", "layers", "obj"), ("GPU JSON 序列", "activity", "json"), ("AEGP 二进制流", "archive", "aegp")):
            btn = make_button(text, "secondary", icon, icon_color=CYAN_SOFT, height=36)
            btn.clicked.connect(lambda checked=False, c=choice: self._choose_external(c))
            row.addWidget(btn, 1)
        self.content.addLayout(row)
        self.content.addSpacing(9)
        info = label("OBJ 会规范化为居中旋转序列；JSON/AEGP 按帧读取 width/height、顶点、索引、MVP、光源、材质。二进制 AEGP v1 由纯 C 结构直接解析。", 10, 500, "#7895B1")
        info.setWordWrap(True)
        self.content.addWidget(info)
        self.content.addStretch(1)
        footer = QHBoxLayout()
        footer.addWidget(label("纯数学验证三角请将左侧「算力分工」切到 AI 纯数学推理。", 10, 500, "#6E8AA5"), 1)
        cancel = make_button("取消", "quiet", height=35)
        cancel.setFixedWidth(82)
        cancel.clicked.connect(self.reject)
        footer.addWidget(cancel)
        self.content.addLayout(footer)

    def _choose_program(self, program: Any) -> None:
        self.program = program
        self.choice = "builtin"
        self.accept()

    def _choose_external(self, choice: str) -> None:
        self.choice = choice
        self.accept()


class ConfirmDialog(_BaseDialog):
    def __init__(self, parent: QWidget | None, *, title: str, message: str, confirm_text: str = "确认") -> None:
        super().__init__(parent, kicker_text="PLEASE CONFIRM", title_text=title, subtitle="",
                         width=462, height=246, icon_name="alert", accent=ROSE)
        self.content.addSpacing(14)
        self._message = label(message, 12, 500, "#BDD0E3")
        self._message.setWordWrap(True)
        self._message.setMinimumHeight(48)
        self.content.addWidget(self._message)
        self.content.addStretch(1)
        footer = QHBoxLayout()
        footer.setSpacing(8)
        footer.addStretch(1)
        cancel = make_button("取消", "quiet", height=36)
        cancel.setFixedWidth(82)
        cancel.clicked.connect(self.reject)
        footer.addWidget(cancel)
        self.confirm_btn = make_button(confirm_text, "danger", "trash", height=36)
        self.confirm_btn.setFixedWidth(118)
        self.confirm_btn.clicked.connect(self.accept)
        footer.addWidget(self.confirm_btn)
        self.content.addLayout(footer)


class CacheLibraryDialog(_BaseDialog):
    def __init__(self, parent: QWidget | None, cache_root: str | Path,
                 on_open: Callable[[dict[str, Any]], None] | None = None,
                 on_delete: Callable[[dict[str, Any]], tuple[bool, str]] | None = None) -> None:
        super().__init__(
            parent, kicker_text="DETERMINISTIC DISK CACHES", title_text="本地缓存库",
            subtitle="每份缓存包含 AI 工具调用后的确定性输出 RGB 帧，以及独立双精度参考真值。载入后可完全离线、零 AI 回放与对照。",
            width=734, height=586, icon_name="archive", accent=CYAN,
        )
        self._cache_root = Path(cache_root)
        self._on_open = on_open
        self._on_delete = on_delete
        self.content.addSpacing(12)
        head = QHBoxLayout()
        head.addWidget(kicker(f"存储卷  /  {str(self._cache_root)}", "#688DAA"))
        head.addStretch(1)
        self.count_label = label("", 10, 600, CYAN_SOFT, "JetBrains Mono")
        head.addWidget(self.count_label)
        self.content.addLayout(head)
        self.content.addSpacing(8)
        self.scroll = QScrollArea(self.panel)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self._list_widget = QWidget()
        self._list_widget.setStyleSheet("background: transparent;")
        self._list_layout = QVBoxLayout(self._list_widget)
        self._list_layout.setContentsMargins(0, 0, 4, 0)
        self._list_layout.setSpacing(8)
        self._list_layout.addStretch(1)
        self.scroll.setWidget(self._list_widget)
        self.content.addWidget(self.scroll, 1)
        footer = QHBoxLayout()
        footer.setSpacing(8)
        self.footer_hint = label("仅展示已完成并通过校验的硬盘缓存", 10, 500, "#6F8BA7")
        footer.addWidget(self.footer_hint, 1)
        close = make_button("关闭", "quiet", height=35)
        close.setFixedWidth(86)
        close.clicked.connect(self.reject)
        footer.addWidget(close)
        self.content.addSpacing(10)
        self.content.addLayout(footer)
        self.refresh()

    def refresh(self) -> None:
        while self._list_layout.count() > 1:
            item = self._list_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        entries = list_disk_caches(self._cache_root)
        total_bytes = sum(int(e.get("cache_bytes") or 0) for e in entries)
        self.count_label.setText(f"{len(entries)} 份缓存  ·  {format_bytes(total_bytes)}")
        if not entries:
            empty = QFrame()
            empty.setStyleSheet("QFrame { background: rgba(6, 14, 26, 140); border: 1px dashed rgba(68, 104, 137, 150); border-radius: 14px; }")
            layout = QVBoxLayout(empty)
            layout.setContentsMargins(24, 30, 24, 30)
            layout.setSpacing(8)
            icon = QLabel()
            icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
            icon.setPixmap(qicon("database", "#4E7799", 34).pixmap(34, 34))
            layout.addWidget(icon)
            title = label("硬盘缓存库还是空的", 15, 600, "#A9C0D7")
            title.setAlignment(Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(title)
            desc = label("在控制台选择「硬盘 DISK」并完成一次提前渲染，结果就会出现在这里。", 11, 500, "#6C88A4")
            desc.setAlignment(Qt.AlignmentFlag.AlignCenter)
            desc.setWordWrap(True)
            layout.addWidget(desc)
            self._list_layout.insertWidget(0, empty)
            return
        for entry in entries:
            row = self._make_row(entry)
            self._list_layout.insertWidget(self._list_layout.count() - 1, row)

    def _make_row(self, entry: dict[str, Any]) -> QFrame:
        row = QFrame()
        row.setStyleSheet(
            "QFrame#cacheRow { background: rgba(7, 17, 31, 195); border: 1px solid rgba(45, 77, 107, 150); border-radius: 13px; }"
            "QFrame#cacheRow:hover { border: 1px solid rgba(61, 159, 202, 175); background: rgba(10, 26, 44, 215); }"
        )
        row.setObjectName("cacheRow")
        layout = QHBoxLayout(row)
        layout.setContentsMargins(14, 11, 12, 11)
        layout.setSpacing(12)
        look = entry.get("look") or {}
        asset = entry.get("asset") or {}
        mode = str(look.get("compute_mode") or "tool")
        accent = VIOLET if mode == "pure_math" else CYAN
        kind = str(asset.get("kind") or "image")
        icon_name = {"video": "film", "image": "image", "draw": "cpu"}.get(kind, "cpu")
        badge = QLabel()
        badge.setFixedSize(48, 48)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setPixmap(qicon(icon_name, accent, 23).pixmap(23, 23))
        badge.setStyleSheet(
            f"background: rgba({QColorTuple(accent)}, 24); border: 1px solid rgba({QColorTuple(accent)}, 80); border-radius: 12px;"
        )
        layout.addWidget(badge, 0, Qt.AlignmentFlag.AlignVCenter)
        info = QVBoxLayout()
        info.setSpacing(2)
        top = QHBoxLayout()
        top.setSpacing(7)
        title = label(str(look.get("title") or asset.get("name") or "UNTITLED PROGRAM"), 15, 700, "#F0F9FF", "Space Grotesk", spacing=0.5)
        top.addWidget(title)
        tag = QLabel("PURE MATH · AI" if mode == "pure_math" else "C11 KERNEL · AI PARSED")
        tag.setFont(make_font(8, 700, "Space Grotesk", spacing=1.0))
        tag.setStyleSheet(
            f"color: {accent}; background: rgba({QColorTuple(accent)}, 22); border: 1px solid rgba({QColorTuple(accent)}, 72); border-radius: 7px; padding: 2px 6px;"
        )
        top.addWidget(tag)
        top.addStretch(1)
        info.addLayout(top)
        kind_label = {"video": "视频", "image": "图片", "draw": "3D 指令流"}.get(kind, "内容")
        ms = (entry.get("stats") or {}).get("metrics_summary") or {}
        psnr = "∞" if ms.get("psnr_db") is None else f"{float(ms.get('psnr_db')):.2f} dB"
        error_text = ""
        if ms.get("frames"):
            error_text = f" · 一致率 {float(ms.get('pixel_match_percent') or 0):.2f}% · MAE {float(ms.get('mae') or 0):.6f} · PSNR {psnr}"
        meta = (
            f"{kind_label} · {entry.get('frames', []) and len(entry.get('frames', [])) or 0} 帧 · "
            f"{float(asset.get('fps') or 1):.2f} fps · {format_bytes(entry.get('cache_bytes') or 0)} · "
            f"耗时 {format_elapsed(float((entry.get('stats') or {}).get('elapsed_seconds') or 0))}"
        )
        ml = label(meta, 10, 500, "#83A2BF")
        ml.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        info.addWidget(ml)
        if error_text:
            metric_label = label(error_text.lstrip(" · "), 9, 500, accent, "JetBrains Mono")
            metric_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            info.addWidget(metric_label)
        created = str(entry.get("created_at") or "")
        try:
            dt = datetime.fromisoformat(created)
            created_text = dt.strftime("%Y-%m-%d  %H:%M:%S")
        except ValueError:
            created_text = created[:19]
        usage = entry.get("usage") or {}
        bottom = label(
            f"{created_text}    ·    {int(usage.get('total_tokens') or 0):,} tokens  |  ¥{float(usage.get('cost_cny') or 0):.4f}  |  {int((entry.get('stats') or {}).get('ai_requests') or 0)} 次真实推理",
            10, 500, "#627F9D",
        )
        info.addWidget(bottom)
        layout.addLayout(info, 1)
        actions = QVBoxLayout()
        actions.setSpacing(5)
        open_btn = make_button("载入回放", "secondary", "play", icon_color=CYAN_SOFT, height=32)
        open_btn.setFixedWidth(104)
        open_btn.clicked.connect(lambda checked=False, e=entry: self._open_entry(e))
        actions.addWidget(open_btn, 0, Qt.AlignmentFlag.AlignRight)
        delete_btn = IconButton("trash", size=30, icon_size=15, color="#9E6E7D", hover_color="#FFD4DC", accent=ROSE, tooltip="删除这份硬盘缓存")
        delete_btn.clicked.connect(lambda checked=False, e=entry: self._delete_entry(e))
        actions.addWidget(delete_btn, 0, Qt.AlignmentFlag.AlignRight)
        layout.addLayout(actions)
        return row

    def _open_entry(self, entry: dict[str, Any]) -> None:
        if self._on_open is not None:
            if self._on_open(entry) is False:
                return
        self._opened_entry = entry
        self.accept()

    def _delete_entry(self, entry: dict[str, Any]) -> None:
        look = entry.get("look") or {}
        title = str(look.get("title") or entry.get("id") or "这份缓存")
        confirm = ConfirmDialog(self, title="删除这份硬盘缓存？", message=f"《{title}》的 RGB 帧序列与清单将从硬盘永久移除。此操作不会影响其他缓存，也无法撤销。", confirm_text="永久删除")
        if confirm.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            if self._on_delete is not None:
                ok, message = self._on_delete(entry)
            else:
                delete_disk_cache(entry, self._cache_root)
                ok, message = True, "已删除"
            if ok:
                self.footer_hint.setText(message)
                self.footer_hint.setStyleSheet(f"color: {GREEN}; background: transparent;")
                self.refresh()
            else:
                self.footer_hint.setText(message)
                self.footer_hint.setStyleSheet(f"color: {ROSE}; background: transparent;")
        except (CacheError, OSError) as exc:
            self.footer_hint.setText(f"删除失败：{exc}")
            self.footer_hint.setStyleSheet(f"color: {ROSE}; background: transparent;")
