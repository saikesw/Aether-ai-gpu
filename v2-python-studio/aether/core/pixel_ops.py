"""Raw planar representation helpers. No artistic processing is performed here."""

from __future__ import annotations

import numpy as np


def rgb_to_yuv444_bt709_limited(rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Encode RGB24 as three full-resolution Y/U/V uint8 planes per ITU-R BT.709 limited range.

    This is the canonical internal representation of decoded media for the deterministic pixel core.
    It is a reversible colour-space transform (8-bit quantization aside), not an image effect.
    """
    arr = np.asarray(rgb)
    if arr.dtype != np.uint8 or arr.ndim != 3 or arr.shape[2] != 3:
        raise ValueError("RGB24 uint8 (H,W,3) required")
    rf = arr[..., 0].astype(np.float64) / 255.0
    gf = arr[..., 1].astype(np.float64) / 255.0
    bf = arr[..., 2].astype(np.float64) / 255.0
    y = 0.2126 * rf + 0.7152 * gf + 0.0722 * bf
    cb = (bf - y) / 1.8556
    cr = (rf - y) / 1.5748
    yy = np.clip(np.rint(16.0 + 219.0 * y), 0, 255).astype(np.uint8)
    uu = np.clip(np.rint(128.0 + 224.0 * cb), 0, 255).astype(np.uint8)
    vv = np.clip(np.rint(128.0 + 224.0 * cr), 0, 255).astype(np.uint8)
    return np.ascontiguousarray(yy), np.ascontiguousarray(uu), np.ascontiguousarray(vv)
