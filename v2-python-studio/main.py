"""AETHER · AI Virtual GPU Studio — application entry point."""

from __future__ import annotations

import logging
import logging.handlers
import sys
import traceback
from pathlib import Path

from aether import __version__
from aether.config import DATA_DIR, ROOT


def _configure_logging() -> None:
    log_dir = DATA_DIR / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    formatter = logging.Formatter("%(asctime)s | %(levelname)-7s | %(name)s | %(message)s")
    file_handler = logging.handlers.RotatingFileHandler(
        log_dir / "aether.log", maxBytes=2_000_000, backupCount=2, encoding="utf-8"
    )
    file_handler.setFormatter(formatter)
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(file_handler)


def _install_excepthook() -> None:
    previous = sys.excepthook

    def hook(exc_type, exc_value, exc_tb):  # type: ignore[no-untyped-def]
        logging.getLogger("aether.crash").error(
            "unhandled exception:\n%s", "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
        )
        previous(exc_type, exc_value, exc_tb)

    sys.excepthook = hook


def main() -> int:
    _configure_logging()
    _install_excepthook()
    try:
        from PySide6.QtCore import QCoreApplication, Qt
        from PySide6.QtGui import QGuiApplication
        from PySide6.QtWidgets import QApplication
    except ImportError as exc:
        print("缺少图形界面依赖。请先执行：pip install -r requirements.txt\n" + str(exc), file=sys.stderr)
        return 2

    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("studio.aether.virtualgpu.1")
        except Exception:
            pass

    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName("AETHER AI Virtual GPU")
    app.setApplicationDisplayName("AETHER · AI 虚拟显卡")
    app.setOrganizationName("AETHER Studio")
    app.setApplicationVersion(__version__)
    app.setStyle("Fusion")
    from aether.ui.main_window import AetherMainWindow
    from aether.ui.theme import apply_theme
    apply_theme(app)
    logging.getLogger("aether.main").info("AETHER Studio %s starting · root=%s", __version__, ROOT)
    window = AetherMainWindow()
    window.show()
    code = app.exec()
    logging.getLogger("aether.main").info("AETHER Studio exited with code %s", code)
    return int(code)


if __name__ == "__main__":
    raise SystemExit(main())
