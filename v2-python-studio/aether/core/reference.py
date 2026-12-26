"""Independent double-precision NumPy reference rasterizer/decoder and pixel error metrics.

This module shares no rasterizer or YUV conversion code with C. It exists to measure whether
the C11 kernel matches an independent deterministic mathematical specification.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np


def _edge(ax: np.ndarray | float, ay: np.ndarray | float, bx: float, by: float, px: np.ndarray | float, py: np.ndarray | float) -> np.ndarray | float:
    return (px - ax) * (by - ay) - (py - ay) * (bx - ax)


def _norm3(v: np.ndarray) -> np.ndarray:
    n = np.sqrt(np.sum(v * v))
    return v / n if n > 1e-15 else np.array([0.0, 0.0, 1.0])


def _quant(linear: np.ndarray | float, gamma_mode: int) -> np.ndarray:
    v = np.clip(np.asarray(linear, dtype=np.float64), 0.0, 1.0)
    if gamma_mode == 1:
        v = np.where(v <= 0.0031308, 12.92 * v, 1.055 * np.power(v, 1.0 / 2.4) - 0.055)
    return np.floor(v * 255.0 + 0.5).astype(np.uint8)


def render_3d_reference(spec: dict[str, Any]) -> np.ndarray:
    width, height = int(spec["width"]), int(spec["height"])
    mesh = spec["mesh"]
    positions = np.asarray(mesh["positions"], dtype=np.float64).reshape(-1, 3)
    normals_raw = mesh.get("normals")
    normals_in = np.asarray(normals_raw, dtype=np.float64).reshape(-1, 3) if normals_raw is not None else None
    indices = np.asarray(mesh["indices"], dtype=np.int64).reshape(-1, 3)
    mvp = np.asarray(spec["mvp"], dtype=np.float64).reshape(4, 4).T
    model = np.asarray(spec["model"], dtype=np.float64).reshape(4, 4).T
    nm_raw = spec.get("normal_matrix")
    if nm_raw is not None:
        nm = np.asarray(nm_raw, dtype=np.float64).reshape(3, 3).T
    else:
        nm = model[:3, :3]
    view_pos = np.asarray(spec.get("view_pos", [0.0, 0.0, 0.0]), dtype=np.float64)
    material = spec["material"]
    base = np.asarray(material["base_color"], dtype=np.float64)
    ambient = float(material["ambient"])
    diffuse = float(material["diffuse"])
    specular = float(material["specular"])
    shininess = float(material["shininess"])
    emissive = float(material.get("emissive", 0.0))
    lights = []
    for light in spec.get("lights") or []:
        direction = np.asarray(light["direction"], dtype=np.float64)
        direction = -direction / np.sqrt(np.sum(direction * direction))
        lights.append((direction, np.asarray(light["color"], dtype=np.float64), float(light["intensity"])))
    gamma_mode = int(spec.get("gamma_mode", 0))
    cull_mode = int(spec.get("cull_mode", 0))
    clear = _quant(np.asarray(spec.get("clear_color", [0.0, 0.0, 0.0]), dtype=np.float64), gamma_mode)
    out = np.empty((height, width, 3), dtype=np.uint8)
    out[:, :, :] = clear
    depth = np.full((height, width), -np.finfo(np.float64).max, dtype=np.float64)
    pos4 = np.concatenate([positions, np.ones((len(positions), 1), dtype=np.float64)], axis=1)
    clip = pos4 @ mvp.T
    world = (pos4 @ model.T)[:, :3]
    if normals_in is not None:
        normals = normals_in @ nm.T
        lengths = np.sqrt(np.sum(normals * normals, axis=1, keepdims=True))
        normals = np.where(lengths > 1e-15, normals / np.maximum(lengths, 1e-300), np.array([0.0, 0.0, 1.0]))
    else:
        normals = np.zeros_like(world)
    w = clip[:, 3]
    with np.errstate(divide="ignore", invalid="ignore"):
        invw = np.where(np.abs(w) > 1e-15, 1.0 / w, 0.0)
    ndc_x, ndc_y, ndc_z = clip[:, 0] * invw, clip[:, 1] * invw, clip[:, 2] * invw
    sx = np.where(np.abs(w) > 1e-15, (ndc_x * 0.5 + 0.5) * width, 0.0)
    sy = np.where(np.abs(w) > 1e-15, (1.0 - (ndc_y * 0.5 + 0.5)) * height, 0.0)
    sz = np.where(np.abs(w) > 1e-15, ndc_z, -2.0)
    for tri in indices:
        ia, ib, ic = int(tri[0]), int(tri[1]), int(tri[2])
        if min(ia, ib, ic) < 0 or max(ia, ib, ic) >= len(positions):
            raise ValueError("reference index out of range")
        if w[ia] <= 1e-7 or w[ib] <= 1e-7 or w[ic] <= 1e-7:
            continue
        ax, ay, bx, by, cx, cy = sx[ia], sy[ia], sx[ib], sy[ib], sx[ic], sy[ic]
        area = _edge(ax, ay, bx, by, cx, cy)
        if abs(area) < 1e-12:
            continue
        if cull_mode == 1 and area < 0.0:
            continue
        if cull_mode == 2 and area > 0.0:
            continue
        minx = max(0, int(math.floor(min(ax, bx, cx))))
        maxx = min(width - 1, int(math.ceil(max(ax, bx, cx))) - 1)
        miny = max(0, int(math.floor(min(ay, by, cy))))
        maxy = min(height - 1, int(math.ceil(max(ay, by, cy))) - 1)
        if minx > maxx or miny > maxy:
            continue
        xs = np.arange(minx, maxx + 1, dtype=np.float64)[None, :] + 0.5
        ys = np.arange(miny, maxy + 1, dtype=np.float64)[:, None] + 0.5
        inv_area = 1.0 / area
        w0 = _edge(bx, by, cx, cy, xs, ys) * inv_area
        w1 = _edge(cx, cy, ax, ay, xs, ys) * inv_area
        w2 = _edge(ax, ay, bx, by, xs, ys) * inv_area
        inside = (w0 >= -1e-12) & (w1 >= -1e-12) & (w2 >= -1e-12)
        if not np.any(inside):
            continue
        z = w0 * sz[ia] + w1 * sz[ib] + w2 * sz[ic]
        sub_depth = depth[miny:maxy + 1, minx:maxx + 1]
        update = inside & (z > sub_depth)
        if not np.any(update):
            continue
        sub_depth[update] = z[update]
        if normals_in is not None:
            n = w0[..., None] * normals[ia] + w1[..., None] * normals[ib] + w2[..., None] * normals[ic]
        else:
            e1 = world[ib] - world[ia]
            e2 = world[ic] - world[ia]
            fn = np.cross(e1, e2)
            fn = _norm3(fn)
            n = np.broadcast_to(fn, w0.shape + (3,)).copy()
        lengths = np.sqrt(np.sum(n * n, axis=2, keepdims=True))
        n = np.where(lengths > 1e-15, n / np.maximum(lengths, 1e-300), np.array([0.0, 0.0, 1.0]))
        wp = (w0[..., None] * world[ia] + w1[..., None] * world[ib] + w2[..., None] * world[ic])
        view = view_pos[None, None, :] - wp
        lengths_v = np.sqrt(np.sum(view * view, axis=2, keepdims=True))
        view = np.where(lengths_v > 1e-15, view / np.maximum(lengths_v, 1e-300), np.array([0.0, 0.0, 1.0]))
        facing = np.sum(n * view, axis=2, keepdims=True)
        n = np.where(facing < 0.0, -n, n)
        col = base[None, None, :] * ambient + base[None, None, :] * emissive
        col = np.broadcast_to(col, w0.shape + (3,)).copy()
        for ldir, lcol, intensity in lights:
            ndotl = np.sum(n * ldir[None, None, :], axis=2, keepdims=True)
            positive = ndotl > 0.0
            safe_ndotl = np.where(positive, ndotl, 0.0)
            spec = np.zeros_like(safe_ndotl)
            if shininess > 0.0:
                half = ldir[None, None, :] + view
                lengths_h = np.sqrt(np.sum(half * half, axis=2, keepdims=True))
                half = np.where(lengths_h > 1e-15, half / np.maximum(lengths_h, 1e-300), np.array([0.0, 0.0, 1.0]))
                ndoth = np.sum(n * half, axis=2, keepdims=True)
                spec = np.where(positive & (ndoth > 0.0), np.power(np.maximum(ndoth, 0.0), shininess), 0.0)
            for k in range(3):
                li = lcol[k] * intensity
                col[..., k] += base[k] * diffuse * safe_ndotl[..., 0] * li + specular * spec[..., 0] * li
        quant = _quant(col, gamma_mode)
        region = out[miny:maxy + 1, minx:maxx + 1]
        region[update] = quant[update]
    return out


def _bilinear_ref(plane: np.ndarray, sx: np.ndarray, sy: np.ndarray) -> np.ndarray:
    h, w = plane.shape
    sx = np.clip(sx, 0.0, float(w - 1))
    sy = np.clip(sy, 0.0, float(h - 1))
    x0 = np.floor(sx).astype(np.int64)
    y0 = np.floor(sy).astype(np.int64)
    x1 = np.minimum(x0 + 1, w - 1)
    y1 = np.minimum(y0 + 1, h - 1)
    fx = sx - x0
    fy = sy - y0
    p = plane.astype(np.float64)
    a, b, c, d = p[y0, x0], p[y0, x1], p[y1, x0], p[y1, x1]
    return (a * (1.0 - fx) + b * fx) * (1.0 - fy) + (c * (1.0 - fx) + d * fx) * fy


def yuv444_to_rgb_reference(y: np.ndarray, u: np.ndarray, v: np.ndarray, dst_width: int, dst_height: int,
                            *, matrix: int = 0, gamma: float = 1.0, tile: tuple[int, int, int, int] | None = None,
                            out: np.ndarray | None = None) -> np.ndarray:
    yy, uu, vv = np.asarray(y), np.asarray(u), np.asarray(v)
    if yy.ndim != 2 or uu.shape != yy.shape or vv.shape != yy.shape:
        raise ValueError("Y/U/V must be same 2D shape")
    sh, sw = yy.shape
    if out is None:
        out = np.empty((dst_height, dst_width, 3), dtype=np.uint8)
    if tile is None:
        tx, ty, tw, th = 0, 0, dst_width, dst_height
    else:
        tx, ty, tw, th = tile
    dx = np.arange(tx, tx + tw, dtype=np.float64)[None, :]
    dy = np.arange(ty, ty + th, dtype=np.float64)[:, None]
    sx = (dx + 0.5) * sw / dst_width - 0.5
    sy = (dy + 0.5) * sh / dst_height - 0.5
    sxg, syg = np.broadcast_arrays(sx, sy)
    yl_s = _bilinear_ref(yy, sxg, syg)
    cb_s = _bilinear_ref(uu, sxg, syg)
    cr_s = _bilinear_ref(vv, sxg, syg)
    if matrix == 0:
        yl = (yl_s - 16.0) / 219.0
        cb = (cb_s - 128.0) / 224.0
        cr = (cr_s - 128.0) / 224.0
    elif matrix == 1:
        yl = yl_s / 255.0
        cb = (cb_s - 128.0) / 255.0
        cr = (cr_s - 128.0) / 255.0
    else:
        raise ValueError("unsupported matrix")
    r = np.clip(yl + 1.5748 * cr, 0.0, 1.0)
    g = np.clip(yl - 0.1873 * cb - 0.4681 * cr, 0.0, 1.0)
    b = np.clip(yl + 1.8556 * cb, 0.0, 1.0)
    if abs(gamma - 1.0) > 1e-12:
        r = np.power(r, 1.0 / gamma)
        g = np.power(g, 1.0 / gamma)
        b = np.power(b, 1.0 / gamma)
    rgb = np.stack([r, g, b], axis=2)
    vals = np.clip(np.floor(rgb * 255.0 + 0.5), 0.0, 255.0).astype(np.uint8)
    out[ty:ty + th, tx:tx + tw, :] = vals
    return out


def compare_rgb(output: np.ndarray, reference: np.ndarray) -> dict[str, Any]:
    a = np.asarray(output, dtype=np.int16)
    b = np.asarray(reference, dtype=np.int16)
    if a.shape != b.shape or a.ndim != 3 or a.shape[2] != 3:
        raise ValueError("compare_rgb expects equal H×W×3 arrays")
    diff = a - b
    absdiff = np.abs(diff)
    mae = float(np.mean(absdiff))
    mse = float(np.mean(diff.astype(np.float64) ** 2))
    psnr: float | None
    if mse == 0.0:
        psnr = None
    else:
        psnr = float(10.0 * math.log10((255.0 * 255.0) / mse))
    exact_pixels = np.all(a == b, axis=2)
    exact_channels = np.mean(absdiff == 0) * 100.0
    return {
        "psnr_db": psnr, "mae": mae, "mse": mse,
        "pixel_match_percent": float(np.mean(exact_pixels) * 100.0),
        "channel_match_percent": float(exact_channels),
        "max_abs_diff": int(np.max(absdiff)),
        "pixels": int(a.shape[0] * a.shape[1]),
    }


def aggregate_metrics(items: list[dict[str, Any]]) -> dict[str, Any]:
    if not items:
        return {"frames": 0, "psnr_db": None, "min_psnr_db": None, "mae": None, "pixel_match_percent": None,
                "channel_match_percent": None, "max_abs_diff": None}
    finite = [float(x["psnr_db"]) for x in items if x.get("psnr_db") is not None]
    maes = [float(x["mae"]) for x in items]
    mses = [float(x.get("mse", 0.0)) for x in items]
    mean_mse = float(np.mean(mses))
    avg_psnr: float | None
    if mean_mse == 0.0:
        avg_psnr = None
    else:
        avg_psnr = float(10.0 * math.log10((255.0 * 255.0) / mean_mse))
    return {
        "frames": len(items),
        "psnr_db": avg_psnr,
        "min_psnr_db": None if len(finite) < len(items) else (min(finite) if finite else None),
        "mae": float(np.mean(maes)),
        "pixel_match_percent": float(np.mean([float(x["pixel_match_percent"]) for x in items])),
        "channel_match_percent": float(np.mean([float(x["channel_match_percent"]) for x in items])),
        "max_abs_diff": int(max(int(x.get("max_abs_diff", 0)) for x in items)),
    }
