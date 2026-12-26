"""One shared headless Qt application for all automated tests."""

from __future__ import annotations

import os
import logging

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
logging.getLogger("aether").setLevel(logging.CRITICAL + 1)

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])
