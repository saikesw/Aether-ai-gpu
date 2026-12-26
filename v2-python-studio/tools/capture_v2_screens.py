"""Capture ONLY the application's own windows (win.grab()/dialog.grab()); never grabs the desktop."""

from __future__ import annotations

import sys
import time
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication

from aether.config import load_settings
from aether.core.cache import list_disk_caches, open_disk_cache
from aether.core.gpu_ir import make_cube_program
from aether.core.media import load_program_asset
from aether.ui import main_window as mw
from aether.ui.dialogs import CacheLibraryDialog, ProgramDialog, SettingsDialog
from aether.ui.theme import apply_theme


def pump(app: QApplication, seconds: float = 0.25) -> None:
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        app.processEvents()
        time.sleep(0.015)


def main() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    apply_theme(app)
    out = ROOT / "docs" / "screenshots"
    out.mkdir(parents=True, exist_ok=True)
    entries = list_disk_caches(load_settings().cache_dir)
    by_title = {str((e.get("look") or {}).get("title") or ""): e for e in entries}
    with patch.object(mw, "save_settings"):
        win = mw.AetherMainWindow()
        win.show()
        pump(app, 0.5)
        win.grab().save(str(out / "01-console-idle.png"))
        print("captured 01-console-idle.png", win.width(), win.height())
        win._install_asset(load_program_asset(make_cube_program(320, 240, 12)))
        pump(app, 0.35)
        win.grab().save(str(out / "02-source-cube-preview.png"))
        print("captured 02-source-cube-preview.png")
        try:
            for title, filename, mode in (
                ("ROTATING CUBE · 确定性 3D 指令流", "03-cube-tools-telemetry.png", "virtual"),
                ("PURE MATH TRIANGLE · 8×6", "04-pure-math-split.png", "split"),
                ("lakeshore_dusk.jpg", "05-lakeshore-fidelity-split.png", "split"),
            ):
                entry = by_title.get(title)
                if entry is None:
                    print("missing cache", title)
                    continue
                store = open_disk_cache(entry)
                manifest = dict(store.manifest)
                win.playback.pause()
                win.playback.unload()
                win._show_cached_result(store, manifest, from_library=True)
                win.view_toggle.set_value(mode)
                win._on_view_mode_changed(mode)
                pump(app, 0.6)
                win._toast_widget.hide()
                pump(app, 0.1)
                img = win.grab()
                img.save(str(out / filename))
                print("captured", filename, img.width(), img.height())
                win.playback.pause()
                win.playback.unload()
        finally:
            d = ProgramDialog(win)
            d.show()
            pump(app, 0.25)
            d.grab().save(str(out / "06-program-dialog.png"))
            d.close()
            d = SettingsDialog(win, win.settings)
            d.show()
            pump(app, 0.25)
            d.grab().save(str(out / "07-gateway-settings.png"))
            d.close()
            d = CacheLibraryDialog(win, win.settings.cache_dir)
            d.show()
            pump(app, 0.3)
            d.grab().save(str(out / "08-cache-library.png"))
            d.close()
            win.close()
            pump(app, 0.2)
    print("done")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
