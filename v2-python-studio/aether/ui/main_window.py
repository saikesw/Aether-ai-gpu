"""AETHER Studio main window: control deck, small screen and real-time telemetry."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

from PySide6.QtCore import QEvent, QObject, QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCloseEvent, QDragEnterEvent, QDropEvent, QFontMetrics, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QMainWindow,
    QPushButton, QSizePolicy, QSlider, QVBoxLayout, QWidget,
)

from ..config import AppSettings, DEFAULT_MODEL, ROOT, load_settings, save_settings
from ..core.cache import CacheError, FrameStore, delete_disk_cache, open_disk_cache
from ..core.desktop_fill import CaptureError, capture_authorized_region, deterministic_refill_region
from ..core.engine import CANCELLED, COMPLETED, FAILED, PAUSED, RUNNING, RenderEngine
from ..core.gpu_ir import ProgramError, load_program_any, pure_math_allowed
from ..core.media import MediaError, RenderAsset, load_image, load_program_asset, load_video
from ..core.overlay import TakeoverController
from ..core.playback import CachedPlayback
from ..core.schema import COMPUTE_MODES, VIEW_MODES
from .dialogs import CacheLibraryDialog, MODEL_CHOICES, ProgramDialog, SettingsDialog
from .icons import qicon
from .small_screen import SmallScreenWidget
from .theme import (
    AMBER, BLUE, CYAN, CYAN_SOFT, GREEN, MAGENTA, MUTED, ROSE, SUB, TEXT, TEXT_SOFT,
    VIOLET, make_font,
)
from .widgets import (
    BackdropWidget, Chip, CoreMatrix, GlassComboBox, GlassPanel, IconButton, ProgressRing,
    SegmentedControl, StatTile, StatusPill, TitleBar, Toast, format_bytes,
    format_elapsed, format_rate, format_timecode, kicker, label, make_button, set_label_color,
)


log = logging.getLogger("aether.ui")


class _LoadBridge(QObject):
    done = Signal(object)


class AetherMainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.settings: AppSettings = load_settings()
        self.asset: RenderAsset | None = None
        self._current_store: FrameStore | None = None
        self._current_manifest: dict[str, Any] | None = None
        self._cache_ready = False
        self._loading = False
        self._syncing = False
        self._transport_guard = False
        self._view_mode = "virtual"
        self._api_verified = False
        self._library_playback = False
        self._job_notices: set[tuple[str, str]] = set()
        self._snap: dict[str, Any] = {}
        self._play_state: dict[str, Any] = {}
        self._takeover_state: dict[str, Any] = {"active": False, "region": None}

        self.engine = RenderEngine(self)
        self.playback = CachedPlayback(self)
        self._load_bridge = _LoadBridge(self)
        self._load_bridge.done.connect(self._on_asset_worker_done)
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(350)
        self._save_timer.timeout.connect(self._save_preferences)

        self.setWindowTitle("AETHER · 确定性 AI 虚拟显卡控制台")
        self.setWindowIcon(qicon("cpu", CYAN, 32))
        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAcceptDrops(True)
        self._build_ui()
        self.takeover = TakeoverController(self)
        self.takeover.notification.connect(self._toast)
        self.takeover.stateChanged.connect(self._on_takeover_state)
        self.playback.frameChanged.connect(self._on_playback_frame)
        self.playback.stateChanged.connect(self._on_playback_state)
        self.playback.error.connect(lambda message: self._toast(message, "error"))
        self.engine.snapshotChanged.connect(self._on_engine_snapshot)
        self.engine.frameReady.connect(self._on_engine_frame)
        self.engine.referenceReady.connect(self._on_reference_ready)
        self.engine.completed.connect(self._on_engine_completed)
        self._snap = self.engine.get_snapshot()
        self._telemetry_timer = QTimer(self)
        self._telemetry_timer.setInterval(210)
        self._telemetry_timer.timeout.connect(self._on_telemetry_tick)
        self._telemetry_timer.start()
        self._initialize_window_geometry()
        self._refresh_api_pill()
        self._sync_controls_from_settings()
        self._update_cache_controls()
        self._reset_telemetry_idle(self.asset)
        self._on_takeover_state(self.takeover.snapshot())
        self._refresh_footer()
        self.screen.set_empty()
        self._update_primary_button(self._snap)

    # ================================================================== construction
    def _build_ui(self) -> None:
        self.root = BackdropWidget(self)
        self.setCentralWidget(self.root)
        outer = QVBoxLayout(self.root)
        outer.setContentsMargins(16, 10, 16, 10)
        outer.setSpacing(0)
        self.titlebar = TitleBar(self.root)
        self.titlebar.settingsRequested.connect(self._open_settings)
        self.titlebar.libraryRequested.connect(self._open_library)
        self.titlebar.min_btn.clicked.connect(self.showMinimized)
        self.titlebar.max_btn.clicked.connect(self._toggle_maximize)
        self.titlebar.close_btn.clicked.connect(self.close)
        outer.addWidget(self.titlebar)
        outer.addSpacing(7)
        outer.addWidget(self._build_safety_bar())
        outer.addSpacing(10)
        body = QHBoxLayout()
        body.setSpacing(12)
        body.addWidget(self._build_left_panel())
        body.addWidget(self._build_stage(), 1)
        body.addWidget(self._build_right_panel())
        outer.addLayout(body, 1)
        outer.addSpacing(5)
        outer.addWidget(self._build_footer())
        self._toast_widget = Toast(self)
        self._esc_shortcut = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        self._esc_shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
        self._esc_shortcut.activated.connect(self._emergency_stop)

    def _build_safety_bar(self) -> QWidget:
        bar = GlassPanel(self.root, radius=14, accent=CYAN)
        bar.setFixedHeight(48)
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(11, 0, 8, 0)
        layout.setSpacing(10)
        self.safety_pill = StatusPill("仅预渲染模式 · 真实 GPU 持有全屏", "info", height=26)
        layout.addWidget(self.safety_pill)
        self.safety_desc = label("小屏区是应用内预览，不接管系统桌面", 11, 500, "#829CB8")
        layout.addWidget(self.safety_desc)
        layout.addStretch(1)
        self.refill_btn = make_button("采集授权区并回填", "secondary", "refresh", icon_color=CYAN_SOFT, height=32)
        self.refill_btn.setFixedWidth(154)
        self.refill_btn.setEnabled(False)
        self.refill_btn.setToolTip("仅在已授权坐标范围内抓取真实桌面 RGB → BT.709 limited YUV444p → C11 分块解码回填覆盖层（不是驱动/注入，也不调用艺术滤镜）")
        self.refill_btn.clicked.connect(self._on_refill_clicked)
        layout.addWidget(self.refill_btn)
        self.authorize_btn = make_button("选择屏幕坐标并授权接管", "secondary", "target", icon_color=CYAN_SOFT, height=32)
        self.authorize_btn.setFixedWidth(222)
        self.authorize_btn.setToolTip("手动框选并确认一个桌面坐标范围后，才由 AI 缓存送显接管该范围")
        self.authorize_btn.clicked.connect(self._on_authorize_clicked)
        layout.addWidget(self.authorize_btn)
        return bar

    def _panel_header(self, title: str, kicker_text: str) -> QWidget:
        holder = QWidget()
        row = QHBoxLayout(holder)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        accent = QWidget()
        accent.setFixedSize(3, 15)
        accent.setStyleSheet(
            "background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #62F1FF, stop:1 #4C8DFF); border-radius: 1.5px;"
        )
        row.addWidget(accent)
        row.addWidget(label(title, 15, 700, "#EEF8FF", "Manrope"))
        row.addStretch(1)
        row.addWidget(kicker(kicker_text, "#5F809F"))
        holder.setFixedHeight(22)
        return holder

    def _build_left_panel(self) -> QWidget:
        panel = GlassPanel(self.root, radius=18, accent=CYAN)
        panel.setFixedWidth(310)
        v = QVBoxLayout(panel)
        v.setContentsMargins(16, 14, 16, 13)
        v.setSpacing(0)
        v.addWidget(self._panel_header("渲染控制", "RENDER CORE"))
        v.addSpacing(12)

        def field_row(title: str, right: QWidget | None = None) -> QHBoxLayout:
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(4)
            row.addWidget(label(title, 11, 600, "#9EB7D0"))
            row.addStretch(1)
            if right is not None:
                row.addWidget(right)
            return row

        vision = Chip("DET · C11", "#8CEBD0")
        vision.setFont(make_font(8, 700, "Space Grotesk", spacing=0.8))
        v.addLayout(field_row("AI 模型", vision))
        v.addSpacing(5)
        self.model_combo = GlassComboBox(panel)
        self.model_combo.setFixedHeight(36)
        self.model_combo.setToolTip("默认 deepseek-v4.1-flash-1214 · 只负责解析/校验确定性渲染指令与输出工具调用\n更多模型可在右上角设置中自由填写")
        self.model_combo.currentTextChanged.connect(self._on_model_changed)
        v.addWidget(self.model_combo)
        v.addSpacing(10)
        self.conc_value = label("05 路", 14, 600, CYAN_SOFT, "JetBrains Mono")
        v.addLayout(field_row("并发路数", self.conc_value))
        v.addSpacing(2)
        self.conc_slider = QSlider(Qt.Orientation.Horizontal, panel)
        self.conc_slider.setRange(1, 100)
        self.conc_slider.setSingleStep(1)
        self.conc_slider.setPageStep(5)
        self.conc_slider.setFixedHeight(23)
        self.conc_slider.setCursor(Qt.CursorShape.PointingHandCursor)
        self.conc_slider.setToolTip("同时工作的异步 AI 核心数：1–100 路（仅在空闲时调整）")
        self.conc_slider.valueChanged.connect(self._on_concurrency_changed)
        v.addWidget(self.conc_slider)
        ticks = QHBoxLayout()
        ticks.setContentsMargins(0, 0, 0, 0)
        for text in ("01", "25", "50", "75", "100"):
            ticks.addWidget(label(text, 8, 500, "#536F8A", "JetBrains Mono"))
            if text != "100":
                ticks.addStretch(1)
        v.addLayout(ticks)
        v.addSpacing(9)
        self.compute_combo = GlassComboBox(panel)
        self.compute_combo.setFixedHeight(36)
        for key, (text, _) in COMPUTE_MODES.items():
            self.compute_combo.addItem(text, key)
        self.compute_combo.setToolTip("工具模式：AI 解析指令，C11 内核执行精确数学计算。\n纯数学模式：仅内置 8×6 三角图元，由 AI 直接推理输出像素并用参考真值评分。")
        self.compute_combo.currentIndexChanged.connect(self._on_compute_mode_changed)
        v.addLayout(field_row("算力分工"))
        v.addSpacing(5)
        v.addWidget(self.compute_combo)
        v.addSpacing(9)
        self.cache_hint = label("", 9, 500, "#647F9B", "JetBrains Mono")
        v.addLayout(field_row("缓存介质", self.cache_hint))
        v.addSpacing(5)
        self.cache_toggle = SegmentedControl([("ram", "内存 RAM", "memory"), ("disk", "硬盘 DISK", "disk")], self.settings.cache_mode, panel)
        self.cache_toggle.changed.connect(self._on_cache_mode_changed)
        v.addWidget(self.cache_toggle)
        v.addSpacing(6)
        self.path_btn = QPushButton("", panel)
        self.path_btn.setProperty("variant", "path")
        self.path_btn.setFixedHeight(34)
        self.path_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.path_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.path_btn.setIconSize(QSize(15, 15))
        self.path_btn.clicked.connect(self._choose_cache_dir)
        v.addWidget(self.path_btn)
        v.addStretch(1)
        v.addWidget(kicker("加载内容  /  INPUT STREAM", "#6786A4"))
        v.addSpacing(6)
        loader_row = QHBoxLayout()
        loader_row.setContentsMargins(0, 0, 0, 0)
        loader_row.setSpacing(6)
        self.video_btn = make_button("加载视频", "loader", "film", icon_color="#8FC7E9", height=36)
        self.video_btn.setFixedWidth(84)
        self.video_btn.clicked.connect(self._load_video_dialog)
        loader_row.addWidget(self.video_btn)
        self.image_btn = make_button("加载图片", "loader", "image", icon_color="#8FC7E9", height=36)
        self.image_btn.setFixedWidth(84)
        self.image_btn.clicked.connect(self._load_image_dialog)
        loader_row.addWidget(self.image_btn)
        self.program_btn = make_button("加载3D指令", "loader", "cpu", icon_color="#8FC7E9", height=36)
        self.program_btn.setFixedWidth(104)
        self.program_btn.clicked.connect(self._load_program_dialog)
        loader_row.addWidget(self.program_btn)
        v.addLayout(loader_row)
        v.addSpacing(8)
        action_row = QHBoxLayout()
        action_row.setContentsMargins(0, 0, 0, 0)
        action_row.setSpacing(8)
        self.render_btn = make_button("提前渲染并缓存", "primary", "sparkles", icon_color="#041925", height=46)
        self.render_btn.setIconSize(QSize(18, 18))
        self.render_btn.clicked.connect(self._on_render_clicked)
        self.render_btn.setToolTip("AI 解析并校验每帧渲染指令 → C11 DLL 确定性计算 → 独立参考真值逐像素校验 → 原子写入缓存")
        action_row.addWidget(self.render_btn, 1)
        self.cancel_btn = make_button("", "danger", "stop", icon_color="#FF9CAE", height=46)
        self.cancel_btn.setFixedWidth(46)
        self.cancel_btn.setIconSize(QSize(17, 17))
        self.cancel_btn.setToolTip("取消当前渲染并清理未完成缓存")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self._cancel_render)
        action_row.addWidget(self.cancel_btn)
        v.addLayout(action_row)
        v.addSpacing(4)
        note = label("AI 解析指令  ·  C11 精确算像素  ·  零滤镜", 10, 500, "#5E7B98")
        note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        v.addWidget(note)
        self._lockable = [self.model_combo, self.conc_slider, self.compute_combo, self.cache_toggle,
                          self.path_btn, self.video_btn, self.image_btn, self.program_btn]
        return panel

    def _build_stage(self) -> QWidget:
        panel = GlassPanel(self.root, radius=18, accent="#4C8DFF")
        v = QVBoxLayout(panel)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(0)
        header = QHBoxLayout()
        header.setContentsMargins(2, 0, 2, 0)
        header.setSpacing(7)
        header.addWidget(label("小屏区", 15, 700, "#EEF8FF"))
        self.view_toggle = SegmentedControl([("virtual", "AI 输出", "cpu"), ("reference", "参考真值", "target"), ("split", "左右对照", "layers")], "virtual", panel, compact=True)
        self.view_toggle.setFixedWidth(300)
        self.view_toggle.setToolTip("切换小屏区：AI 虚拟显卡实际输出 / 独立 NumPy 双精度参考真值 / 左右分屏逐像素对照")
        self.view_toggle.changed.connect(self._on_view_mode_changed)
        header.addSpacing(5)
        header.addWidget(self.view_toggle)
        header.addStretch(1)
        self.stage_meta = label("等待内容", 10, 500, "#7896B3", "JetBrains Mono")
        self.stage_meta.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        header.addWidget(self.stage_meta)
        v.addLayout(header)
        v.addSpacing(8)
        self.screen = SmallScreenWidget(panel)
        v.addWidget(self.screen, 1)
        v.addSpacing(9)
        transport = QHBoxLayout()
        transport.setContentsMargins(0, 0, 0, 0)
        transport.setSpacing(4)
        self.play_btn = make_button("开始播放", "primary", "play", icon_color="#041925", height=41)
        self.play_btn.setFixedWidth(132)
        self.play_btn.setIconSize(QSize(16, 16))
        self.play_btn.setEnabled(False)
        self.play_btn.setToolTip("只读取已缓存的 AI 虚拟显卡输出帧，不再调用 AI、C11 计算内核、参考渲染器或任何滤镜")
        self.play_btn.clicked.connect(self._on_play_clicked)
        transport.addWidget(self.play_btn)
        transport.addSpacing(3)
        self.prev_btn = IconButton("skip-back", size=34, icon_size=16, color="#8AA8C2", tooltip="上一帧（读取缓存）")
        self.prev_btn.clicked.connect(lambda: self.playback.step(-1))
        self.prev_btn.setEnabled(False)
        transport.addWidget(self.prev_btn)
        self.next_btn = IconButton("skip-forward", size=34, icon_size=16, color="#8AA8C2", tooltip="下一帧（读取缓存）")
        self.next_btn.clicked.connect(lambda: self.playback.step(1))
        self.next_btn.setEnabled(False)
        transport.addWidget(self.next_btn)
        self.loop_btn = IconButton("loop", size=34, icon_size=16, color="#8AA8C2", tooltip="循环回放", checkable=True, accent=CYAN)
        self.loop_btn.setChecked(True)
        self.loop_btn.setEnabled(False)
        self.loop_btn.toggled.connect(self._on_loop_toggled)
        transport.addWidget(self.loop_btn)
        transport.addSpacing(5)
        self.transport_slider = QSlider(Qt.Orientation.Horizontal, panel)
        self.transport_slider.setRange(0, 0)
        self.transport_slider.setSingleStep(1)
        self.transport_slider.setPageStep(1)
        self.transport_slider.setFixedHeight(24)
        self.transport_slider.setCursor(Qt.CursorShape.PointingHandCursor)
        self.transport_slider.setEnabled(False)
        self.transport_slider.setToolTip("拖动时间轴，直接定位到任意缓存帧")
        self.transport_slider.valueChanged.connect(self._on_slider_value)
        transport.addWidget(self.transport_slider, 1)
        transport.addSpacing(5)
        self.time_label = label("00:00.0 / 00:00.0", 10, 500, "#718FA9", "JetBrains Mono")
        self.time_label.setFixedWidth(118)
        self.time_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        transport.addWidget(self.time_label)
        v.addLayout(transport)
        return panel

    def _build_right_panel(self) -> QWidget:
        panel = GlassPanel(self.root, radius=18, accent=VIOLET)
        panel.setFixedWidth(310)
        v = QVBoxLayout(panel)
        v.setContentsMargins(16, 14, 16, 12)
        v.setSpacing(0)
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        accent = QWidget()
        accent.setFixedSize(3, 15)
        accent.setStyleSheet("background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #B8A2FF, stop:1 #4C8DFF); border-radius: 1.5px;")
        header.addWidget(accent)
        header.addSpacing(7)
        header.addWidget(label("渲染遥测", 15, 700, "#EEF8FF"))
        header.addStretch(1)
        self.telemetry_pill = StatusPill("待命", "muted", height=23)
        header.addWidget(self.telemetry_pill)
        v.addLayout(header)
        v.addSpacing(3)
        ring_row = QHBoxLayout()
        ring_row.addStretch(1)
        self.ring = ProgressRing(panel, diameter=124)
        ring_row.addWidget(self.ring)
        ring_row.addStretch(1)
        v.addLayout(ring_row)
        v.addSpacing(2)
        self.phase_label = label("等待任务 · 零滤镜确定性计算", 11, 500, "#7F9DB9")
        self.phase_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.phase_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        v.addWidget(self.phase_label)
        v.addSpacing(5)
        metric_grid = QGridLayout()
        metric_grid.setContentsMargins(0, 0, 0, 0)
        metric_grid.setHorizontalSpacing(6)
        self.psnr_tile = StatTile("PSNR / dB", "--")
        self.mae_tile = StatTile("MAE", "--")
        self.match_tile = StatTile("像素一致率", "--")
        for idx, tile in enumerate((self.psnr_tile, self.mae_tile, self.match_tile)):
            tile.title.setFont(make_font(9, 500, SUB))
            tile.value.setFont(make_font(14, 600, "Space Grotesk"))
            tile.layout().setContentsMargins(7, 5, 5, 5)
            tile.setToolTip("C11 虚拟显卡输出与独立双精度 NumPy 参考真值的逐帧误差统计（存两套帧，缓存体积相应增加）")
            metric_grid.addWidget(tile, 0, idx)
        v.addLayout(metric_grid)
        v.addSpacing(7)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(8)
        self.frames_tile = StatTile("已计算帧", "0 / 0")
        self.throughput_tile = StatTile("AI 吞吐", "0.0 tok/s")
        self.cache_tile = StatTile("缓存占用", "0 B")
        self.elapsed_tile = StatTile("已用时间", "00:00.0")
        for tile in (self.throughput_tile, self.cache_tile):
            tile.value.setFont(make_font(17, 600, "Space Grotesk"))
        grid.addWidget(self.frames_tile, 0, 0)
        grid.addWidget(self.throughput_tile, 0, 1)
        grid.addWidget(self.cache_tile, 1, 0)
        grid.addWidget(self.elapsed_tile, 1, 1)
        v.addLayout(grid)
        v.addSpacing(10)
        core_head = QHBoxLayout()
        core_head.setContentsMargins(0, 0, 0, 0)
        core_head.addWidget(label("并发核心阵列", 11, 600, "#AFC7DD"))
        core_head.addStretch(1)
        self.cores_summary = label("05 槽位待命", 9, 500, "#627F9D", "JetBrains Mono")
        core_head.addWidget(self.cores_summary)
        v.addLayout(core_head)
        v.addSpacing(3)
        self.cores = CoreMatrix(self.settings.concurrency, panel)
        v.addWidget(self.cores)
        v.addSpacing(6)
        insight = QFrame(panel)
        insight.setObjectName("insightBox")
        insight.setStyleSheet(
            "QFrame#insightBox { background: rgba(8, 22, 40, 190); border: 1px solid rgba(49, 86, 120, 135); border-radius: 11px; }"
            "QLabel { border: none; background: transparent; }"
        )
        box = QVBoxLayout(insight)
        box.setContentsMargins(11, 7, 10, 7)
        box.setSpacing(2)
        ih = QHBoxLayout()
        ih.setContentsMargins(0, 0, 0, 0)
        ih.setSpacing(5)
        icon = QLabel()
        icon.setPixmap(qicon("sparkles", CYAN_SOFT, 12).pixmap(12, 12))
        ih.addWidget(icon)
        ih.addWidget(label("AI 指令解析", 10, 700, CYAN_SOFT))
        ih.addStretch(1)
        self.insight_stage = label("TOOL CALL", 8, 500, "#647F9D", "JetBrains Mono")
        ih.addWidget(self.insight_stage)
        box.addLayout(ih)
        self.insight_label = label("等待 AI 解析首帧渲染指令…", 11, 500, "#AFC7DD")
        self.insight_label.setWordWrap(True)
        self.insight_label.setMinimumHeight(30)
        self.insight_label.setMaximumHeight(32)
        self.insight_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        box.addWidget(self.insight_label)
        v.addWidget(insight)
        return panel

    def _build_footer(self) -> QWidget:
        footer = QWidget(self.root)
        footer.setFixedHeight(22)
        row = QHBoxLayout(footer)
        row.setContentsMargins(5, 0, 3, 0)
        row.setSpacing(6)
        self.footer_dot = QLabel("●")
        self.footer_dot.setFont(make_font(9, 700, "Manrope"))
        self.footer_dot.setStyleSheet(f"color: {GREEN}; background: transparent;")
        row.addWidget(self.footer_dot)
        self.footer_state = label("系统就绪 · 真实 GPU 自主渲染全屏", 10, 500, "#7996B1")
        row.addWidget(self.footer_state)
        row.addStretch(1)
        self.footer_cache = label("", 9, 500, "#5D7B97", "JetBrains Mono")
        row.addWidget(self.footer_cache)
        row.addSpacing(10)
        keycap = QLabel("ESC")
        keycap.setFont(make_font(8, 700, "JetBrains Mono"))
        keycap.setStyleSheet("color: #9BBBD3; background: rgba(19, 38, 58, 200); border: 1px solid rgba(71, 111, 146, 170); border-radius: 5px; padding: 1px 5px;")
        row.addWidget(keycap)
        self.footer_esc = label("紧急停止并归还 GPU", 10, 500, "#718EA9")
        row.addWidget(self.footer_esc)
        return footer

    def _initialize_window_geometry(self) -> None:
        screen = QApplication.primaryScreen()
        avail = screen.availableGeometry() if screen else None
        if avail is None:
            self.resize(1340, 720)
            return
        width = min(1348, max(1200, avail.width() - 12))
        height = min(738, max(690, avail.height() - 8))
        self.setMinimumSize(min(1220, width), min(692, height))
        self.resize(width, height)
        self.move(avail.x() + (avail.width() - width) // 2, avail.y() + (avail.height() - height) // 2)

    # ================================================================== settings & controls
    def _model_choices(self) -> list[str]:
        items: list[str] = []
        for name in [self.settings.model, *MODEL_CHOICES]:
            if name and name not in items:
                items.append(name)
        return items

    def _sync_controls_from_settings(self) -> None:
        self._syncing = True
        try:
            self.model_combo.clear()
            self.model_combo.addItems(self._model_choices())
            self.model_combo.setCurrentText(self.settings.model or DEFAULT_MODEL)
            self.conc_slider.setValue(max(1, min(100, int(self.settings.concurrency))))
            self.conc_value.setText(f"{self.settings.concurrency:02d} 路")
            idx = self.compute_combo.findData(self.settings.compute_mode)
            self.compute_combo.setCurrentIndex(idx if idx >= 0 else 0)
            self.cache_toggle.set_value(self.settings.cache_mode)
        finally:
            self._syncing = False
        self._update_cache_controls()
        if not self.engine.is_active:
            self.cores.set_concurrency(self.settings.concurrency)

    def _update_cache_controls(self) -> None:
        mode = self.settings.cache_mode
        if mode == "ram":
            self.cache_hint.setText(f"上限 {self.settings.ram_limit_mb} MB")
            icon_name, icon_color = "memory", "#7DE8C8"
            full = f"内存驻留 · numpy 原始帧 · 安全上限 {self.settings.ram_limit_mb} MB"
            display = f"内存驻留 · numpy 帧 · 上限 {self.settings.ram_limit_mb} MB"
        else:
            self.cache_hint.setText("持久化 .npy")
            icon_name, icon_color = "folder-open", "#68C8EC"
            full = f"存储目录 · {self.settings.cache_dir}"
            parts = Path(self.settings.cache_dir).parts
            tail = "\\".join(parts[-2:]) if len(parts) > 1 else self.settings.cache_dir
            display = f"磁盘目录 · {tail}"
        self.path_btn.setIcon(qicon(icon_name, icon_color, 15))
        fm = QFontMetrics(make_font(10, 500, "JetBrains Mono"))
        available = max(120, self.path_btn.width() - 42)
        self.path_btn.setText(fm.elidedText(display, Qt.TextElideMode.ElideMiddle, available))
        self.path_btn.setToolTip(full + ("\n点击更换硬盘缓存目录" if mode == "disk" else "\n点击打开设置调整 RAM 安全上限"))

    def _schedule_save(self) -> None:
        if not self._syncing:
            self._save_timer.start()

    def _save_preferences(self) -> None:
        try:
            save_settings(self.settings)
        except OSError as exc:
            log.warning("preferences save failed: %s", exc)
            self._toast("偏好设置保存失败，请检查 data 目录写入权限", "warn", 4200)

    def _on_model_changed(self, text: str) -> None:
        if self._syncing or not text:
            return
        self.settings.model = text
        self._schedule_save()

    def _on_compute_mode_changed(self, index: int) -> None:
        if self._syncing or index < 0:
            return
        value = self.compute_combo.itemData(index)
        if value:
            self.settings.compute_mode = str(value)
            if self.settings.compute_mode == "pure_math":
                self._toast("AI 纯数学推理模式：仅支持 8×6 单三角形验证图元，输出由 AI 直接推理并被评分", "info", 4200)
            self._schedule_save()

    def _on_view_mode_changed(self, mode: str) -> None:
        if mode not in VIEW_MODES:
            return
        self._view_mode = mode
        self.screen.set_view_mode(mode)
        if mode == "split":
            self._toast("左右分屏：左侧为 AI 虚拟显卡实际输出，右侧为独立双精度参考真值", "info", 3000)

    def _on_concurrency_changed(self, value: int) -> None:
        self.conc_value.setText(f"{value:02d} 路")
        if self._syncing:
            return
        self.settings.concurrency = int(value)
        if not self.engine.is_active:
            self.cores.set_concurrency(value)
            self.cores_summary.setText(f"{value:02d} 槽位待命")
        self._refresh_footer()
        self._schedule_save()

    def _on_cache_mode_changed(self, mode: str) -> None:
        if self._syncing:
            return
        self.settings.cache_mode = mode
        self._update_cache_controls()
        self._refresh_footer()
        self._schedule_save()
        self._toast("缓存介质已切换为 " + ("内存 RAM · 输出帧 + 参考真值帧" if mode == "ram" else "硬盘 DISK · .npy 输出帧 + 参考真值帧"), "info", 2800)

    def _choose_cache_dir(self) -> None:
        if self.engine.is_active:
            return
        if self.settings.cache_mode == "ram":
            self._open_settings()
            return
        initial = self.settings.cache_dir if Path(self.settings.cache_dir).exists() else str(ROOT)
        directory = QFileDialog.getExistingDirectory(self, "选择硬盘缓存目录", initial)
        if directory:
            self.settings.cache_dir = os.path.normpath(directory)
            self._update_cache_controls()
            self._save_preferences()
            self._refresh_footer()
            self._toast("硬盘缓存目录已更新", "success", 2600)

    def _refresh_api_pill(self) -> None:
        if not self.settings.api_key:
            self.titlebar.set_api_pill("API 未配置", "danger")
        elif self._api_verified:
            self.titlebar.set_api_pill("AI 网关在线", "success")
        else:
            self.titlebar.set_api_pill("API 已配置", "info")

    def _open_settings(self) -> None:
        dialog = SettingsDialog(self, self.settings)
        if dialog.exec() != dialog.DialogCode.Accepted or dialog.result_settings is None:
            return
        self.settings = dialog.result_settings
        self._save_preferences()
        self._sync_controls_from_settings()
        self._api_verified = False
        self._refresh_api_pill()
        self._refresh_footer()
        self._toast("设置已保存 · 新任务将使用更新后的模型、并发与分辨率护栏", "success")

    # ================================================================== asset loading
    def _toast(self, message: str, level: str = "info", duration: int | None = None) -> None:
        self._toast_widget.show_message(message, level, duration)

    def _initial_dir(self, kind: str) -> str:
        samples = ROOT / "assets" / "samples"
        if samples.is_dir():
            return str(samples)
        return str(ROOT)

    def _load_video_dialog(self) -> None:
        if self.engine.is_active:
            self._toast("当前正在渲染，请先等待完成或取消后再切换内容", "warn")
            return
        path, _ = QFileDialog.getOpenFileName(self, "加载视频", self._initial_dir("video"), "视频文件 (*.mp4 *.mov *.avi *.mkv *.webm *.m4v *.mpg *.mpeg);;所有文件 (*.*)")
        if path:
            self._load_asset_async("video", path)

    def _load_image_dialog(self) -> None:
        if self.engine.is_active:
            self._toast("当前正在渲染，请先等待完成或取消后再切换内容", "warn")
            return
        path, _ = QFileDialog.getOpenFileName(self, "加载图片", self._initial_dir("image"), "图片文件 (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff);;所有文件 (*.*)")
        if path:
            self._load_asset_async("image", path)

    def _load_program_dialog(self) -> None:
        if self.engine.is_active:
            self._toast("当前正在计算，请先等待完成或取消后再切换指令流", "warn")
            return
        dialog = ProgramDialog(self)
        if dialog.exec() != dialog.DialogCode.Accepted:
            return
        if dialog.choice == "builtin" and dialog.program is not None:
            try:
                asset = load_program_asset(dialog.program)
            except Exception as exc:
                self._toast(f"无法准备渲染指令流：{exc}", "error")
                return
            self._install_asset(asset)
            self._toast(f"已载入 3D 指令流 · {asset.name} · {asset.task_count} 帧", "success", 3200)
            return
        filters = {"obj": "Wavefront OBJ (*.obj)", "json": "AETHER GPU JSON (*.json)", "aegp": "AEGP 二进制 Draw Call 流 (*.aegp *.bin)"}
        start = str(ROOT / "assets" / "sample_3d") if (ROOT / "assets" / "sample_3d").is_dir() else str(ROOT)
        path, _ = QFileDialog.getOpenFileName(self, "选择 3D 渲染指令流", start, filters.get(dialog.choice, "所有文件 (*.*)") + ";;所有文件 (*.*)")
        if path:
            self._load_asset_async("program", path)

    def _make_program_asset(self, program: Any) -> RenderAsset:
        return load_program_asset(program)

    def _load_asset_async(self, kind: str, path: str) -> None:
        if self._loading:
            return
        self._loading = True
        self._set_loading_controls(True)
        message = {"video": "正在解码视频并整理原始源帧，请稍候…", "image": "正在读取原始图片并归一化分辨率…", "program": "正在解析 3D 渲染指令流并生成首帧预览…"}[kind]
        self._toast(message, "info", 2600)
        max_frames = self.settings.max_video_frames
        max_side = self.settings.max_render_side
        bridge = self._load_bridge

        def work() -> None:
            try:
                if kind == "video":
                    asset = load_video(path, max_frames=max_frames, max_side=max_side)
                elif kind == "image":
                    asset = load_image(path, max_side=max_side)
                else:
                    asset = load_program_asset(load_program_any(path, width=320, height=240, frames=12))
                result = (kind, asset, "")
            except (MediaError, ProgramError, OSError, ValueError) as exc:
                result = (kind, None, str(exc) or type(exc).__name__)
            except Exception as exc:  # defensive thread boundary
                result = (kind, None, f"无法解码该文件（{type(exc).__name__}：{exc}）")
            try:
                bridge.done.emit(result)
            except RuntimeError:
                pass

        import threading
        threading.Thread(target=work, name=f"aether-load-{kind}", daemon=True).start()

    def _set_loading_controls(self, busy: bool) -> None:
        for btn in (self.video_btn, self.image_btn, self.program_btn):
            btn.setEnabled(not busy and not self.engine.is_active)
        if busy:
            self.render_btn.setEnabled(False)
        else:
            self._update_primary_button(self.engine.get_snapshot())

    def _on_asset_worker_done(self, payload: object) -> None:
        kind, asset, error = payload  # type: ignore[misc]
        self._loading = False
        self._set_loading_controls(False)
        if error or asset is None:
            self._toast(error or "加载失败：文件无法解码", "error")
            return
        self._install_asset(asset)
        if asset.kind == "video" and asset.sampled:
            self._toast(f"已载入视频 · {asset.task_count} 帧（原 {asset.source_frames} 帧均匀采样，保持原时长）", "info", 5200)
        elif asset.kind == "draw":
            self._toast(f"已载入 3D 指令流 · {asset.name} · {asset.task_count} 帧 · {asset.width}×{asset.height}", "success", 3600)
        else:
            self._toast(f"已载入{asset.kind_label} · {asset.name} · {asset.width}×{asset.height}", "success", 3000)

    def _install_asset(self, asset: RenderAsset) -> None:
        if self.takeover.active:
            self.takeover.revoke("已切换内容源 · 接管授权自动撤销", notify=False)
        self._cache_ready = False
        self.playback.unload()
        self.asset = asset
        self._current_store = None
        self._current_manifest = None
        self.screen.set_view_mode(self._view_mode)
        self.screen.set_source(asset.hero, asset.name, asset.display_meta())
        self.stage_meta.setText(asset.display_meta())
        self._reset_telemetry_idle(asset)
        self._api_verified = False
        self._refresh_api_pill()
        self._refresh_footer()
        self._update_primary_button(self.engine.get_snapshot())

    def _reset_metrics_tiles(self, current: dict[str, Any] | None = None) -> None:
        def fmt_psnr(m: dict[str, Any] | None) -> str:
            if not m:
                return "--"
            return "∞" if m.get("psnr_db") is None else f"{float(m['psnr_db']):.2f}"

        def fmt_mae(m: dict[str, Any] | None) -> str:
            return "--" if not m else f"{float(m['mae']):.6f}"

        def fmt_match(m: dict[str, Any] | None) -> str:
            return "--" if not m else f"{float(m['pixel_match_percent']):.2f}%"

        self.psnr_tile.set_value(fmt_psnr(current), GREEN if current and current.get("psnr_db") is None else CYAN_SOFT if current else TEXT_SOFT)
        self.mae_tile.set_value(fmt_mae(current), GREEN if current and float(current.get("mae", 1)) == 0 else AMBER if current else TEXT_SOFT)
        self.match_tile.set_value(fmt_match(current), GREEN if current and float(current.get("pixel_match_percent", 0)) == 100 else AMBER if current else TEXT_SOFT)

    def _reset_telemetry_idle(self, asset: RenderAsset | None) -> None:
        total = asset.task_count if asset else 0
        self.ring.set_state(0.0, "idle")
        self.telemetry_pill.set_status("待命" if asset is None else "指令就绪", "muted" if asset is None else "info")
        self.phase_label.setText("等待任务 · 零滤镜确定性计算" if asset is None else "尚未调用 AI · 等待「提前渲染并缓存」")
        set_label_color(self.phase_label, "#7F9DB9")
        self.frames_tile.set_value(f"0 / {total}", TEXT_SOFT)
        self.throughput_tile.set_value("0.0 tok/s", "#8EB2CE")
        self.cache_tile.title.setText("缓存占用 · " + ("RAM" if self.settings.cache_mode == "ram" else "DISK"))
        self.cache_tile.set_value("0 B", "#A7B7E8")
        self.elapsed_tile.set_value("00:00.0", TEXT_SOFT)
        self._reset_metrics_tiles(None)
        self.cores.set_concurrency(self.settings.concurrency)
        self.cores_summary.setText(f"{self.settings.concurrency:02d} 槽位待命")
        self.insight_label.setText("等待 AI 解析首帧渲染指令…" if asset is None else "等待 AI 解析并校验指令，随后由 C11 内核计算…")
        self.insight_stage.setText("TOOL CALL")
        self.insight_label.setToolTip("")

    # ================================================================== rendering lifecycle
    def _prepare_for_new_render(self) -> None:
        if self.takeover.active:
            self.takeover.revoke("开始新的 AI 预渲染 · 接管授权已撤销", notify=False)
        self._cache_ready = False
        self.playback.unload()
        self._current_store = None
        self._current_manifest = None
        self._job_notices.clear()
        self._library_playback = False
        assert self.asset is not None
        self.screen.begin_rendering(self.asset.hero, self.asset.name, self.asset.display_meta())
        self.stage_meta.setText(self.asset.display_meta())
        self.insight_label.setText("AI 正在解析渲染指令并校验工具调用；C11 内核算像素，参考真值同步校验…")
        self.insight_stage.setText("PURE MATH" if self.settings.compute_mode == "pure_math" else "TOOL CALL")
        self.ring.set_state(0.0, "running")
        self.frames_tile.set_value(f"0 / {self.asset.task_count}", TEXT_SOFT)
        self.throughput_tile.set_value("0.0 tok/s", CYAN_SOFT)
        self.cache_tile.title.setText("缓存占用 · " + ("RAM" if self.settings.cache_mode == "ram" else "DISK"))
        self.cache_tile.set_value("0 B", "#A7B7E8")
        self.elapsed_tile.set_value("00:00.0", TEXT_SOFT)
        self._reset_metrics_tiles(None)
        self.cores.set_concurrency(self.settings.concurrency)
        self.cores_summary.setText(f"{self.settings.concurrency:02d} 槽位 · 即将启动")

    def _on_render_clicked(self) -> None:
        status = self.engine.get_snapshot().get("status", "idle")
        if status == RUNNING:
            self.engine.pause()
            return
        if status == PAUSED:
            self.engine.resume()
            return
        if status == "cancelling":
            return
        if self._loading:
            return
        if self.asset is None:
            self._toast("当前为离线缓存回放；请先重新加载视频、图片或 3D 指令流，再启动确定性计算", "info", 4300)
            return
        if not self.settings.api_key:
            self._toast("尚未配置 API Key，请点击右上角设置", "error")
            self._open_settings()
            return
        self._prepare_for_new_render()
        try:
            started = self.engine.start(self.asset, self.settings)
        except Exception as exc:
            self._toast(f"无法启动渲染：{exc}", "error")
            return
        if not started:
            self._toast("渲染引擎正忙，请稍候", "warn")

    def _cancel_render(self) -> None:
        if self.engine.get_snapshot().get("status") in (RUNNING, PAUSED):
            self.engine.cancel()

    def _update_primary_button(self, snap: dict[str, Any]) -> None:
        status = snap.get("status", "idle")
        self.render_btn.setIconSize(QSize(18, 18))
        if status == RUNNING:
            self.render_btn.setText("暂停渲染")
            self.render_btn.setIcon(qicon("pause", "#041925", 18, "#526B82"))
            self.render_btn.setEnabled(True)
            self.cancel_btn.setEnabled(True)
        elif status == PAUSED:
            self.render_btn.setText("继续渲染")
            self.render_btn.setIcon(qicon("play", "#041925", 18, "#526B82"))
            self.render_btn.setEnabled(True)
            self.cancel_btn.setEnabled(True)
        elif status == "cancelling":
            self.render_btn.setText("正在取消…")
            self.render_btn.setIcon(qicon("stop", "#526B82", 18, "#526B82"))
            self.render_btn.setEnabled(False)
            self.cancel_btn.setEnabled(False)
        else:
            self.render_btn.setText("提前渲染并缓存")
            self.render_btn.setIcon(qicon("sparkles", "#041925", 18, "#526B82"))
            self.render_btn.setEnabled(not self._loading)
            self.cancel_btn.setEnabled(False)

    def _set_controls_locked(self, locked: bool) -> None:
        for widget in self._lockable:
            widget.setEnabled(not locked)

    def _phase_text(self, snap: dict[str, Any]) -> str:
        status = snap.get("status", "idle")
        phase = snap.get("phase", "")
        if status == PAUSED:
            return "已暂停 · 在途请求将安全收尾"
        if status == "cancelling":
            return "正在取消并回收资源…"
        if status == COMPLETED:
            return "缓存已封存 · 可切换真值对照或零 AI 回放"
        if status == FAILED:
            return "任务未完成 · 请检查网关或缓存设置"
        if status == CANCELLED:
            return "已取消 · 半成品缓存已回收"
        if status == RUNNING:
            if phase == "finalizing":
                base = "校验输出帧与参考真值并封存"
            elif snap.get("compute_mode") == "pure_math":
                base = "AI 纯数学推理三角形像素"
            else:
                base = "AI 解析指令 · C11 内核并行计算"
            eta = snap.get("eta")
            if eta is not None and float(snap.get("progress", 0.0)) < 1.0:
                base += f" · 剩余 {format_elapsed(float(eta))}"
            return base
        return "等待任务 · 零滤镜确定性计算"

    def _on_engine_snapshot(self, snap: dict[str, Any]) -> None:
        self._snap = snap
        status = snap.get("status", "idle")
        phase = snap.get("phase", "")
        self._set_controls_locked(status in (RUNNING, PAUSED, "cancelling"))
        self._update_primary_button(snap)
        self.ring.set_state(float(snap.get("progress", 0.0)), status)
        pill_map = {
            "idle": ("待命", "muted"), RUNNING: ("实时计算", "info"), PAUSED: ("已暂停", "warn"),
            "cancelling": ("清理中", "warn"), COMPLETED: ("已封存", "success"), FAILED: ("已中止", "danger"),
            CANCELLED: ("已取消", "muted"),
        }
        text, tone = pill_map.get(status, ("待命", "muted"))
        self.telemetry_pill.set_status(text, tone, pulse=(status == RUNNING))
        self.phase_label.setText(self._phase_text(snap))
        phase_colors = {RUNNING: "#86DFF5", PAUSED: AMBER, COMPLETED: "#92F4D3", FAILED: "#FF9CAE", CANCELLED: "#9EB3C8"}
        set_label_color(self.phase_label, phase_colors.get(status, "#7F9DB9"))
        total = int(snap.get("total_frames", 0))
        done = int(snap.get("frames_done", 0))
        self.frames_tile.set_value(f"{done} / {total}", GREEN if status == COMPLETED else CYAN_SOFT if done else TEXT_SOFT)
        self.cache_tile.title.setText("缓存占用 · " + ("RAM" if snap.get("cache_mode") == "ram" else "DISK"))
        self.cache_tile.set_value(format_bytes(int(snap.get("cache_bytes", 0))), "#B5B3FF")
        self.elapsed_tile.set_value(format_elapsed(float(snap.get("elapsed", 0.0))), TEXT_SOFT)
        self.throughput_tile.set_value(format_rate(float(snap.get("tokens_per_sec", 0.0))) + " tok/s", CYAN_SOFT)
        current_metrics = snap.get("metrics_current") or snap.get("metrics_summary")
        self._reset_metrics_tiles(current_metrics)
        slots = snap.get("slots") or []
        self.cores.set_slots(slots, status)
        if slots:
            counts: dict[str, int] = {}
            for s in slots:
                counts[str(s.get("state", "idle"))] = counts.get(str(s.get("state", "idle")), 0) + 1
            if status in (RUNNING, PAUSED, "cancelling"):
                parts = []
                if counts.get("thinking"):
                    parts.append(f"{counts['thinking']} 解析")
                if counts.get("rendering"):
                    parts.append(f"{counts['rendering']} 计算")
                if counts.get("done"):
                    parts.append(f"{counts['done']} 完成")
                self.cores_summary.setText(" · ".join(parts) if parts else f"{len(slots):02d} 槽位就绪")
            elif status == COMPLETED:
                self.cores_summary.setText(f"{len(slots):02d} 槽位 · 已封存")
            elif status in (FAILED, CANCELLED):
                self.cores_summary.setText(f"{len(slots):02d} 槽位 · 已释放")
        if snap.get("current_note"):
            self.insight_label.setText(str(snap["current_note"]))
            self.insight_label.setToolTip(str(snap["current_note"]))
        if snap.get("title"):
            self.insight_stage.setText("PURE MATH · AI" if snap.get("compute_mode") == "pure_math" else "C11 KERNEL")
            if status in (RUNNING, PAUSED):
                self.stage_meta.setText(f"{snap['title']} · {snap.get('style_label') or '确定性计算'} · {total} 帧")
        if status == RUNNING:
            self.screen.set_progress(float(snap.get("progress", 0.0)))
        job_id = str(snap.get("job_id") or "")
        if status == FAILED and (job_id, "failed") not in self._job_notices:
            self._job_notices.add((job_id, "failed"))
            self._toast(str(snap.get("error") or "确定性计算失败"), "error", 6800)
            self._api_verified = False
            self._refresh_api_pill()
        if status == CANCELLED and (job_id, "cancelled") not in self._job_notices:
            self._job_notices.add((job_id, "cancelled"))
            self._toast("任务已取消 · 在途 AI 请求已中止，半成品缓存已清理", "warn", 4200)
        if status in (FAILED, CANCELLED) and self.asset is not None:
            self.screen.set_source(self.asset.hero, self.asset.name, self.asset.display_meta())
            self.stage_meta.setText(self.asset.display_meta())
        self._refresh_footer()

    def _on_engine_frame(self, index: int, frame: Any) -> None:
        if self.screen._mode == "rendering":
            self.screen.set_live_frame(frame, index)
            snap = self.engine.get_snapshot()
            self.screen.set_progress(float(snap.get("progress", 0.0)))

    def _on_reference_ready(self, index: int, reference: Any, metrics: dict[str, Any]) -> None:
        if self.screen._mode == "rendering":
            self.screen.set_reference_frame(reference)
            self._reset_metrics_tiles(metrics)

    def _on_telemetry_tick(self) -> None:
        if not self.engine.is_active:
            return
        snap = self.engine.get_snapshot()
        status = snap.get("status")
        tps = float(snap.get("tokens_per_sec", 0.0)) if status == RUNNING else 0.0
        self.elapsed_tile.set_value(format_elapsed(float(snap.get("elapsed", 0.0))), TEXT_SOFT)
        self.throughput_tile.set_value(format_rate(tps) + " tok/s", CYAN_SOFT if tps > 0 else "#6C8FAA")
        total = int(snap.get("total_frames", 0))
        done = int(snap.get("frames_done", 0))
        self.frames_tile.set_value(f"{done} / {total}", CYAN_SOFT if done else TEXT_SOFT)
        self.cache_tile.set_value(format_bytes(int(snap.get("cache_bytes", 0))), "#B5B3FF")
        self.phase_label.setText(self._phase_text(snap))
        self._reset_metrics_tiles(snap.get("metrics_current") or snap.get("metrics_summary"))
        usage = snap.get("usage") or {}
        if usage:
            self.insight_label.setToolTip(
                f"累计 {int(usage.get('total_tokens') or 0):,} tokens · 费用约 ¥{float(usage.get('cost_cny') or 0):.4f} · {int(usage.get('requests') or 0)} 次真实请求"
            )

    def _on_engine_completed(self, payload: object) -> None:
        store = payload["store"]  # type: ignore[index]
        manifest = payload["manifest"]  # type: ignore[index]
        self._api_verified = True
        self._refresh_api_pill()
        self._show_cached_result(store, manifest, from_library=False)
        stats = manifest.get("stats") or {}
        avg = float(stats.get("throughput_tokens_per_second") or 0.0)
        self.throughput_tile.set_value(format_rate(avg) + " tok/s", CYAN_SOFT)
        total = int(store.total_frames)
        ms = (manifest.get("stats") or {}).get("metrics_summary") or {}
        psnr = "∞" if ms.get("psnr_db") is None else f"{float(ms.get('psnr_db')):.2f} dB"
        self._toast(f"确定性计算完成 · {total} 帧输出与参考真值已封存 · 一致率 {float(ms.get('pixel_match_percent') or 0):.2f}% · PSNR {psnr}", "success", 5800)

    # ================================================================== cached playback & library
    def _manifest_meta(self, info: dict[str, Any]) -> str:
        kind = str(info.get("kind") or "")
        if kind == "video":
            text = f"视频 · {int(info.get('frames') or 0)} 帧 · {float(info.get('fps') or 1):.2f} fps · {float(info.get('duration') or 0):.2f}s"
            if info.get("sampled"):
                text += " · 均匀采样"
            return text
        if kind == "image":
            return f"图片 · {int(info.get('width') or 0)} × {int(info.get('height') or 0)} · 单帧"
        return f"3D 指令流 · {int(info.get('frames') or 0)} 帧 · {int(info.get('width') or 0)} × {int(info.get('height') or 0)}"

    def _show_cached_result(self, store: FrameStore, manifest: dict[str, Any], *, from_library: bool) -> None:
        self._current_store = store
        self._current_manifest = manifest
        self._cache_ready = True
        self._library_playback = bool(from_library)
        if from_library:
            self.asset = None
        info = manifest.get("asset") or {}
        look = manifest.get("look") or {}
        stats = manifest.get("stats") or {}
        self.stage_meta.setText(self._manifest_meta(info))
        title = str(look.get("title") or info.get("name") or "AETHER PROGRAM")
        subtitle = str(look.get("subtitle") or "")
        cache_label = "硬盘 DISK · 持久化 .npy" if store.mode == "disk" else "内存 RAM · numpy 帧缓冲"
        self.screen.set_cache_metadata(title, subtitle, cache_label)
        if from_library and str(look.get("compute_mode") or "") in COMPUTE_MODES:
            # Reflect the mode that actually produced this sealed cache in the left control deck.
            self.settings.compute_mode = str(look["compute_mode"])
            self._syncing = True
            try:
                idx = self.compute_combo.findData(self.settings.compute_mode)
                if idx >= 0:
                    self.compute_combo.setCurrentIndex(idx)
            finally:
                self._syncing = False
        if from_library:
            total = int(store.total_frames)
            self.ring.set_state(1.0, COMPLETED)
            self.telemetry_pill.set_status("离线回放", "success")
            self.phase_label.setText("硬盘缓存离线回放与对照 · 未调用 AI · 可随时开始播放")
            set_label_color(self.phase_label, "#92F4D3")
            self.frames_tile.set_value(f"{total} / {total}", GREEN)
            avg = float(stats.get("throughput_tokens_per_second") or 0.0)
            self.throughput_tile.set_value(format_rate(avg) + " tok/s", CYAN_SOFT)
            self.cache_tile.title.setText("缓存占用 · " + ("RAM" if store.mode == "ram" else "DISK"))
            self.cache_tile.set_value(format_bytes(int(manifest.get("cache_bytes") or store.used_bytes)), "#B5B3FF")
            self.elapsed_tile.set_value(format_elapsed(float(stats.get("elapsed_seconds") or 0.0)), TEXT_SOFT)
            self._reset_metrics_tiles(stats.get("metrics_summary") or {})
            workers = max(1, int(stats.get("workers_executed") or 1))
            limit = max(workers, int(stats.get("worker_limit") or workers))
            slots = [{"id": i + 1, "state": "done" if i < workers else "idle"} for i in range(limit)]
            self.cores.set_slots(slots, COMPLETED)
            self.cores_summary.setText(f"{workers:02d} 核已封存 · 0 次实时调用")
            frames = manifest.get("frames") or []
            note = ""
            if frames:
                last = frames[-1]
                meta = last.get("metadata") if isinstance(last, dict) else None
                if isinstance(meta, dict):
                    note = str(meta.get("note") or "")
            if not note:
                note = "缓存与参考真值已校验封存，可切换 AI 输出 / 参考真值 / 左右对照。"
            self.insight_label.setText(note)
            self.insight_label.setToolTip(note)
            self.insight_stage.setText("PURE MATH · AI" if look.get("compute_mode") == "pure_math" else "C11 KERNEL")
        try:
            self.playback.load(store, manifest)
        except Exception as exc:
            log.exception("failed to load playback")
            self._toast(f"无法载入缓存回放：{exc}", "error")
            return
        self._refresh_footer()

    def _on_playback_frame(self, index: int, frame: Any) -> None:
        if not self._cache_ready:
            return
        self.screen.set_cache_frame(frame, index)
        try:
            if self._current_store is not None:
                self.screen.set_reference_frame(self._current_store.get_reference(index))
        except (CacheError, OSError):
            pass
        self.takeover.set_frame(index, frame)
        if self._current_manifest is not None:
            frames = self._current_manifest.get("frames") or []
            if 0 <= index < len(frames) and isinstance(frames[index], dict):
                metadata = frames[index].get("metadata")
                if isinstance(metadata, dict) and metadata.get("note"):
                    note = str(metadata["note"])
                    self.insight_label.setText(f"第 {index + 1:02d} 帧 · {note}")
                    self.insight_label.setToolTip(note)
            look = self._current_manifest.get("look") or {}
            if isinstance(look, dict):
                self.insight_stage.setText("PURE MATH · AI" if look.get("compute_mode") == "pure_math" else "C11 KERNEL")

    def _on_playback_state(self, state: dict[str, Any]) -> None:
        self._play_state = state
        loaded = bool(state.get("loaded")) and self._cache_ready
        total = int(state.get("total") or 0)
        index = int(state.get("index") or 0)
        playing = bool(state.get("playing"))
        ended = bool(state.get("ended"))
        self._transport_guard = True
        self.transport_slider.setRange(0, max(0, total - 1))
        self.transport_slider.setValue(index)
        self._transport_guard = False
        self.play_btn.setEnabled(loaded)
        multi = loaded and total > 1
        for btn in (self.prev_btn, self.next_btn, self.transport_slider):
            btn.setEnabled(multi)
        self.loop_btn.setEnabled(multi)
        if not loaded:
            self.play_btn.setText("开始播放")
            self.play_btn.setIcon(qicon("play", "#041925", 16, "#526B82"))
            self.time_label.setText("00:00.0 / 00:00.0")
            set_label_color(self.time_label, "#718FA9")
            self.screen.set_playing(False)
        else:
            if playing:
                self.play_btn.setText("暂停播放")
                self.play_btn.setIcon(qicon("pause", "#041925", 16, "#526B82"))
            elif ended:
                self.play_btn.setText("重新播放")
                self.play_btn.setIcon(qicon("play", "#041925", 16, "#526B82"))
            elif index > 0:
                self.play_btn.setText("继续播放")
                self.play_btn.setIcon(qicon("play", "#041925", 16, "#526B82"))
            else:
                self.play_btn.setText("开始播放")
                self.play_btn.setIcon(qicon("play", "#041925", 16, "#526B82"))
            self.screen.set_playing(playing)
            fps = max(0.25, float(state.get("fps") or 1.0))
            if total <= 1:
                self.time_label.setText("单帧 · STILL")
            else:
                self.time_label.setText(f"{format_timecode(index / fps)} / {format_timecode(total / fps)}")
            set_label_color(self.time_label, CYAN_SOFT if playing else "#A9C6DE" if index > 0 else "#718FA9")
            if playing:
                self.telemetry_pill.set_status("缓存直出", "success", pulse=True)
                self.phase_label.setText("缓存直出中 · 仅读取已验证 AI 帧 · 0 次 AI 推理")
                set_label_color(self.phase_label, GREEN)
            elif ended:
                self.telemetry_pill.set_status("回放完成", "success", pulse=False)
                self.phase_label.setText("缓存回放完成 · 全部画面来自本地 AI 帧缓冲")
                set_label_color(self.phase_label, "#92F4D3")
            elif index > 0:
                self.telemetry_pill.set_status("回放暂停", "warn", pulse=False)
                self.phase_label.setText("回放已暂停 · 当前帧来自本地 AI 缓存")
                set_label_color(self.phase_label, AMBER)
            elif self._library_playback:
                self.telemetry_pill.set_status("离线回放", "success", pulse=False)
                self.phase_label.setText("硬盘缓存离线回放 · 未调用 AI · 可随时开始播放")
                set_label_color(self.phase_label, "#92F4D3")
            else:
                self.telemetry_pill.set_status("缓存就绪", "success", pulse=False)
                self.phase_label.setText("缓存已就绪 · 点击「开始播放」零 AI 回放")
                set_label_color(self.phase_label, "#92F4D3")
        self._refresh_footer()

    def _on_play_clicked(self) -> None:
        if not self._cache_ready or self.playback.store is None:
            self._toast("还没有可播放的 AI 缓存，请先点击「提前渲染并缓存」", "warn")
            return
        self.playback.toggle()

    def _on_loop_toggled(self, checked: bool) -> None:
        self.playback.set_loop(checked)

    def _on_slider_value(self, value: int) -> None:
        if self._transport_guard or not self._cache_ready or self.playback.store is None:
            return
        if value != self.playback.snapshot().get("index"):
            self.playback.seek(value)

    def _open_library(self) -> None:
        dialog = CacheLibraryDialog(self, self.settings.cache_dir, on_open=self._library_open, on_delete=self._library_delete)
        dialog.exec()

    def _library_open(self, entry: dict[str, Any]) -> bool:
        if self.engine.is_active:
            self._toast("当前有 AI 任务正在运行，请先等待完成或取消后再载入其他缓存", "warn")
            return False
        try:
            store = open_disk_cache(entry)
        except (CacheError, OSError) as exc:
            self._toast(f"无法打开这份缓存：{exc}", "error")
            return False
        if self.takeover.active:
            self.takeover.revoke("已切换到其他缓存内容 · 接管授权自动撤销", notify=False)
        self.playback.pause()
        self.playback.unload()
        manifest = dict(store.manifest)
        self._show_cached_result(store, manifest, from_library=True)
        look = manifest.get("look") or {}
        self._toast(f"已载入缓存《{look.get('title') or manifest.get('id')}》· 回放全程不调用 AI", "success", 4300)
        return True

    def _library_delete(self, entry: dict[str, Any]) -> tuple[bool, str]:
        target = Path(entry.get("_dir") or "").resolve()
        loaded_deleted = False
        if self._current_store is not None and getattr(self._current_store, "mode", "") == "disk":
            current_dir = Path(self._current_store.dir).resolve()
            if current_dir == target:
                loaded_deleted = True
                self._cache_ready = False
                self.playback.pause()
                self.playback.unload()
                if self.takeover.active:
                    self.takeover.revoke("当前缓存已删除 · 接管授权自动撤销", notify=False)
                self._current_store = None
                self._current_manifest = None
        try:
            delete_disk_cache(entry, self.settings.cache_dir)
        except (CacheError, OSError) as exc:
            return False, f"删除失败：{exc}"
        if loaded_deleted:
            if self.engine.last_store is not None and getattr(self.engine.last_store, "mode", "") == "disk":
                self.engine._last_store = None
                self.engine._last_manifest = None
            self.asset = None
            self.screen.set_empty()
            self.stage_meta.setText("等待内容")
            self._reset_telemetry_idle(None)
            self._refresh_footer()
        return True, "已永久删除该硬盘缓存"

    # ================================================================== explicit takeover & safety
    def _on_authorize_clicked(self) -> None:
        if self.takeover.active:
            self.takeover.release_to_gpu(manual=True)
        else:
            self.takeover.request_selection()

    def _on_refill_clicked(self) -> None:
        region = self._takeover_state.get("region")
        if not self.takeover.active or not isinstance(region, dict):
            self._toast("请先手动框选、确认并授权接管一个坐标区域", "info", 3000)
            return
        try:
            self.playback.pause()
            captured = capture_authorized_region(region)
            out, info = deterministic_refill_region(captured, target_width=int(region["width"]), target_height=int(region["height"]), tile_height=96)
            if self.takeover._is_main_minimized() or not self.takeover.active:
                self._toast("主控已最小化或授权已撤销，回填内容未送显", "warn")
                return
            self.takeover.set_frame(-1, out, source="captured_refill")
            kernel = info["kernel_vs_reference"]
            self._toast(f"授权区 {info['width']}×{info['height']} 已采集并经 {info['tiles']} 个 C11 分块回填 · 内核/参考 MAE {kernel['mae']:.6f}", "success", 5000)
            self._refresh_footer()
        except (CaptureError, OSError, ValueError) as exc:
            self._toast(f"授权区采集回填未完成：{exc}", "error", 5200)
        except Exception as exc:
            log.exception("authorized rectangle refill failed")
            self._toast(f"授权区采集回填异常：{type(exc).__name__}: {exc}", "error", 5200)

    def _style_button(self, button: QPushButton) -> None:
        button.style().unpolish(button)
        button.style().polish(button)
        button.update()

    def _on_takeover_state(self, state: dict[str, Any]) -> None:
        self._takeover_state = state
        active = bool(state.get("active"))
        if active:
            region = state.get("region") or {}
            x, y, w, h = int(region.get("x", 0)), int(region.get("y", 0)), int(region.get("width", 0)), int(region.get("height", 0))
            self.safety_pill.set_status(f"已授权接管  ({x}, {y}, {w}×{h})", "warn", pulse=True)
            captured = state.get("source") == "captured_refill"
            self.safety_desc.setText("授权区真实桌面经 C11 YUV 确定性回填 · 最小化立即归还" if captured else "仅授权坐标范围由本应用缓存输出帧软件送显 · 最小化立即归还")
            set_label_color(self.safety_desc, "#E8C78F")
            self.refill_btn.setEnabled(True)
            self.authorize_btn.setText("立即归还 GPU")
            self.authorize_btn.setProperty("variant", "danger")
            self.authorize_btn.setIcon(qicon("shield-off", "#FFB3C1", 15))
            self._style_button(self.authorize_btn)
            self.authorize_btn.setToolTip("立即释放覆盖层，指定坐标范围恢复由真实 GPU 渲染")
        else:
            self.refill_btn.setEnabled(False)
            self.safety_pill.set_status("仅预渲染模式 · 真实 GPU 持有全屏", "info", pulse=False)
            self.safety_desc.setText("小屏区是应用内预览，不接管系统桌面")
            set_label_color(self.safety_desc, "#829CB8")
            self.authorize_btn.setText("选择屏幕坐标并授权接管")
            self.authorize_btn.setProperty("variant", "secondary")
            self.authorize_btn.setIcon(qicon("target", CYAN_SOFT, 15))
            self._style_button(self.authorize_btn)
            self.authorize_btn.setToolTip("手动框选并确认桌面坐标后，才由本应用内的输出帧覆盖层送给 GDI · 不安装驱动、不注入进程")
        if state.get("selector_open"):
            self.footer_state.setText("正在等待手动框选并确认授权坐标 · Esc 取消选区")
        self._refresh_footer()

    def _refresh_footer(self) -> None:
        active_takeover = bool(self._takeover_state.get("active"))
        status = self._snap.get("status", "idle") if self._snap else "idle"
        playing = bool(self._play_state.get("playing"))
        if active_takeover:
            if self._takeover_state.get("source") == "captured_refill":
                color, text, esc = AMBER, "授权覆盖层生效 · 授权区真实桌面经 C11 YUV444 确定性回填 · 最小化立即归还", "紧急停止并立即归还 GPU"
            else:
                color, text, esc = AMBER, "授权覆盖层生效 · 仅指定坐标范围由本应用缓存输出帧软件送显", "紧急停止并立即归还 GPU"
        elif status in (RUNNING, PAUSED, "cancelling"):
            color, text, esc = CYAN, "确定性渲染在后台执行 · 模型解析指令 · C11 内核与参考真值计算 · 可暂停 / 取消", "紧急停止并取消全部 AI 任务"
        elif playing:
            color, text, esc = GREEN, "缓存直出中 · 仅读取已验证的输出帧 · 0 次 AI 请求 · 0 次 C11 计算", "紧急停止播放并归还 GPU"
        elif self._cache_ready:
            color, text, esc = GREEN, "输出帧与参考真值已封存 · 真实 GPU 保留全屏渲染 · 小屏区不被接管", "紧急停止并归还 GPU"
        elif self.asset is not None:
            color, text, esc = "#6FC8EA", "渲染指令已载入 · 尚未调用 AI · 点击「提前渲染并缓存」开始", "紧急停止并归还 GPU"
        else:
            color, text, esc = GREEN, "系统就绪 · 真实 GPU 自主渲染全屏 · 无屏幕区域被接管", "紧急停止并归还 GPU"
        self.footer_dot.setStyleSheet(f"color: {color}; background: transparent;")
        self.footer_state.setText(text)
        set_label_color(self.footer_state, "#809DB8")
        self.footer_esc.setText(esc)
        set_label_color(self.footer_esc, "#C5D7E8" if active_takeover or status in (RUNNING, PAUSED) else "#718EA9")
        mode = self.settings.cache_mode
        if status in (RUNNING, PAUSED, "cancelling"):
            mode = str(self._snap.get("cache_mode") or mode)
            usage = int(self._snap.get("cache_bytes") or 0)
            self.footer_cache.setText(f"缓存 {mode.upper()} · {format_bytes(usage)} · 配额 {self.settings.ram_limit_mb} MB RAM")
        elif self._current_store is not None:
            self.footer_cache.setText(f"缓存 {self._current_store.mode.upper()} · {format_bytes(self._current_store.used_bytes)}")
        else:
            quota = f"上限 {self.settings.ram_limit_mb} MB" if mode == "ram" else os.path.basename(self.settings.cache_dir.rstrip("\\/")) or "cache"
            self.footer_cache.setText(f"缓存 {mode.upper()} · {quota}")

    def _emergency_stop(self) -> None:
        status = self.engine.get_snapshot().get("status", "idle")
        had_job = status in (RUNNING, PAUSED, "cancelling")
        had_grant = self.takeover.active
        was_playing = bool(self._play_state.get("playing"))
        if had_job:
            self.engine.cancel()
        if had_grant:
            self.takeover.release_to_gpu(manual=True)
        if was_playing:
            self.playback.pause()
        if had_job or had_grant or was_playing:
            parts = []
            if had_job:
                parts.append("AI 任务已紧急停止")
            if had_grant:
                parts.append("接管覆盖层已释放并归还真实 GPU")
            if was_playing:
                parts.append("缓存播放已暂停")
            self._toast(" · ".join(parts), "warn", 4800)
        else:
            self._toast("当前没有运行中的 AI 任务、播放或接管授权，桌面处于安全状态", "info", 3200)

    # ================================================================== window events
    def _toggle_maximize(self) -> None:
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def changeEvent(self, event: QEvent) -> None:
        if event.type() == QEvent.Type.WindowStateChange:
            state = self.windowState()
            if hasattr(self, "takeover"):
                self.takeover.handle_main_window_state(state)
            if hasattr(self, "titlebar"):
                self.titlebar.set_maximized(self.isMaximized())
            if hasattr(self, "root"):
                self.root.update()
        super().changeEvent(event)

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        if hasattr(self, "_toast_widget"):
            self._toast_widget.reposition()
        if hasattr(self, "path_btn"):
            self._update_cache_controls()

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if self.engine.is_active:
            event.ignore()
            return
        mime = event.mimeData()
        if mime.hasUrls():
            for url in mime.urls():
                if url.isLocalFile():
                    suffix = Path(url.toLocalFile()).suffix.lower()
                    if suffix in (".mp4", ".mov", ".avi", ".mkv", ".webm", ".m4v", ".mpg", ".mpeg", ".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".obj", ".json", ".aegp", ".bin"):
                        event.acceptProposedAction()
                        return
        event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        if self.engine.is_active or self._loading:
            event.ignore()
            return
        mime = event.mimeData()
        if not mime.hasUrls():
            event.ignore()
            return
        for url in mime.urls():
            if not url.isLocalFile():
                continue
            path = Path(url.toLocalFile())
            suffix = path.suffix.lower()
            if suffix in (".mp4", ".mov", ".avi", ".mkv", ".webm", ".m4v", ".mpg", ".mpeg"):
                event.acceptProposedAction()
                self._load_asset_async("video", str(path))
                return
            if suffix in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"):
                event.acceptProposedAction()
                self._load_asset_async("image", str(path))
                return
            if suffix in (".obj", ".json", ".aegp", ".bin"):
                event.acceptProposedAction()
                self._load_asset_async("program", str(path))
                return
        self._toast("暂不支持该文件类型；可拖入 MP4 / MOV / AVI / 图片，或 OBJ / GPU JSON / AEGP 渲染指令流", "warn", 4200)
        event.ignore()

    def closeEvent(self, event: QCloseEvent) -> None:
        try:
            self._save_timer.stop()
            self._telemetry_timer.stop()
            self.playback.pause()
            self.takeover.shutdown()
            self.engine.shutdown()
            if not self._syncing:
                save_settings(self.settings)
        except Exception:
            log.exception("cleanup on close failed")
        finally:
            super().closeEvent(event)
