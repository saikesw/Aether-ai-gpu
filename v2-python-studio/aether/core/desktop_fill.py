"""Authorized-rectangle desktop capture and deterministic C11 YUV444 software refill.

This is deliberately a user-authorised, rectangle-only READ of the desktop followed by an
in-process deterministic re-encode. It is not a screen driver, not an injection mechanism and
does not capture anything until the user presses the refill button on an active grant.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from .native_gpu import yuv444_tile_to_rgb
from .pixel_ops import rgb_to_yuv444_bt709_limited
from .reference import compare_rgb, yuv444_to_rgb_reference


class CaptureError(RuntimeError):
    pass


def capture_authorized_region(region: dict[str, Any], *, grab=None) -> np.ndarray:
    """Capture exactly the granted work-area rectangle as RGB24.

    In production `grab` is a QScreen.grabWindow bound to the authorized QRect. Injecting it
    allows deterministic offline tests without touching any real desktop pixels.
    """
    x, y, w, h = [int(region[k]) for k in ("x", "y", "width", "height")]
    if w <= 0 or h <= 0 or w > 4096 or h > 4096:
        raise CaptureError("授权区域尺寸非法")
    if grab is None:
        try:
            from PySide6.QtGui import QGuiApplication
            from PySide6.QtCore import QRect
            screen = QGuiApplication.primaryScreen()
            if screen is None:
                raise CaptureError("没有可用的主屏幕")
            available = screen.availableGeometry()
            rect = QRect(x, y, w, h)
            if not available.contains(rect):
                raise CaptureError("采集被拒绝：矩形超出可用工作区或覆盖任务栏")
            grab = lambda: screen.grabWindow(0, x, y, w, h)
        except ImportError as exc:
            raise CaptureError(f"Qt 屏幕接口不可用：{exc}") from exc
    try:
        pixmap = grab()
    except Exception as exc:
        raise CaptureError(f"桌面矩形采集失败（用户态抓屏边界）：{exc}") from exc
    if pixmap is None or pixmap.isNull():
        raise CaptureError("桌面矩形采集返回空图像（可能受硬件叠加层或用户态抓屏限制）")
    try:
        from PySide6.QtGui import QImage
        image = pixmap.toImage().convertToFormat(QImage.Format.Format_RGB888)
        w_img, h_img = image.width(), image.height()
        if w_img <= 0 or h_img <= 0:
            raise CaptureError("采集图像尺寸为空")
        ptr = image.constBits()
        stride = image.bytesPerLine()
        arr = np.frombuffer(ptr, dtype=np.uint8, count=h_img * stride).reshape(h_img, stride)
        # Detach from the QImage-owned buffer: the local image is released when this function returns.
        rgb = np.array(arr[:, :w_img * 3].reshape(h_img, w_img, 3), dtype=np.uint8, copy=True, order="C")
    except CaptureError:
        raise
    except Exception as exc:
        raise CaptureError(f"无法读取采集的图像缓冲：{exc}") from exc
    return rgb


def deterministic_refill_region(rgb: np.ndarray, *, target_width: int | None = None, target_height: int | None = None,
                                tile_height: int = 128) -> tuple[np.ndarray, dict[str, Any]]:
    """Encode captured RGB as BT.709 limited YUV444p and restore it through C11 + independent ref.

    Tiles are vertically sliced through the real C API so the authorized region can be refilled
    incrementally. Gamma=1, identity full-range RGB output. This is colour-space round-trip only;
    no artistic filter or model is involved.
    """
    arr = np.ascontiguousarray(rgb, dtype=np.uint8)
    if arr.ndim != 3 or arr.shape[2] != 3 or arr.shape[0] <= 0 or arr.shape[1] <= 0:
        raise CaptureError("确定性回填需要非空 RGB24 帧")
    src_h, src_w = arr.shape[:2]
    dw, dh = int(target_width or src_w), int(target_height or src_h)
    if dw > 4096 or dh > 4096 or tile_height <= 0:
        raise CaptureError("回填目标尺寸或分块高度非法")
    yy, uu, vv = rgb_to_yuv444_bt709_limited(arr)
    c_out = np.empty((dh, dw, 3), dtype=np.uint8)
    for ty in range(0, dh, tile_height):
        th = min(tile_height, dh - ty)
        yuv444_tile_to_rgb(yy, uu, vv, dw, dh, gamma=1.0, tile=(0, ty, dw, th), out=c_out)
    ref_out = yuv444_to_rgb_reference(yy, uu, vv, dw, dh, gamma=1.0)
    metrics = compare_rgb(c_out, ref_out)
    return c_out, {"source": "authorized_desktop_rect", "pipeline": "RGB24 -> BT.709 limited YUV444p -> C11 YUV444->RGB24",
                   "width": dw, "height": dh, "tiles": (dh + tile_height - 1) // tile_height,
                   "kernel_vs_reference": metrics, "original_rgb_roundtrip": compare_rgb(c_out, arr) if (dw, dh) == (src_w, src_h) else None}
