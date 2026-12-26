"""ctypes bridge to the C11 deterministic software GPU core (aether_gpu_core.dll)."""

from __future__ import annotations

import ctypes
import sys
import threading
from pathlib import Path
from typing import Any

import numpy as np

from ..config import ROOT


class NativeGpuError(RuntimeError):
    pass


class C_GPULight(ctypes.Structure):
    _fields_ = [("direction", ctypes.c_float * 3), ("color", ctypes.c_float * 3),
                ("intensity", ctypes.c_float), ("_pad", ctypes.c_float)]


class C_GPUMaterial(ctypes.Structure):
    _fields_ = [("base_color", ctypes.c_float * 3), ("ambient", ctypes.c_float), ("diffuse", ctypes.c_float),
                ("specular", ctypes.c_float), ("shininess", ctypes.c_float), ("emissive", ctypes.c_float)]


class C_GPURenderParams(ctypes.Structure):
    _fields_ = [
        ("width", ctypes.c_int32), ("height", ctypes.c_int32), ("vertex_count", ctypes.c_int32),
        ("index_count", ctypes.c_int32), ("light_count", ctypes.c_int32), ("cull_mode", ctypes.c_int32),
        ("gamma_mode", ctypes.c_int32), ("_reserved0", ctypes.c_int32),
        ("positions", ctypes.POINTER(ctypes.c_float)), ("normals", ctypes.POINTER(ctypes.c_float)),
        ("indices", ctypes.POINTER(ctypes.c_int32)), ("mvp", ctypes.POINTER(ctypes.c_float)),
        ("model", ctypes.POINTER(ctypes.c_float)), ("normal_matrix", ctypes.POINTER(ctypes.c_float)),
        ("view_pos", ctypes.POINTER(ctypes.c_float)), ("lights", ctypes.POINTER(C_GPULight)),
        ("material", ctypes.POINTER(C_GPUMaterial)), ("clear_color", ctypes.POINTER(ctypes.c_float)),
        ("out_rgb", ctypes.POINTER(ctypes.c_uint8)),
    ]


class C_GPUYuvParams(ctypes.Structure):
    _fields_ = [
        ("y", ctypes.POINTER(ctypes.c_uint8)), ("u", ctypes.POINTER(ctypes.c_uint8)), ("v", ctypes.POINTER(ctypes.c_uint8)),
        ("src_width", ctypes.c_int32), ("src_height", ctypes.c_int32),
        ("stride_y", ctypes.c_int32), ("stride_u", ctypes.c_int32), ("stride_v", ctypes.c_int32),
        ("dst_width", ctypes.c_int32), ("dst_height", ctypes.c_int32),
        ("tile_x", ctypes.c_int32), ("tile_y", ctypes.c_int32), ("tile_width", ctypes.c_int32), ("tile_height", ctypes.c_int32),
        ("out_stride", ctypes.c_int32), ("matrix", ctypes.c_int32), ("gamma", ctypes.c_double),
        ("out_rgb", ctypes.POINTER(ctypes.c_uint8)),
    ]


_LOCK = threading.RLock()
_DLL: ctypes.CDLL | None = None
_DLL_PATH: Path | None = None


def dll_path() -> Path:
    return ROOT / "native_core" / "aether_gpu_core.dll"


def _load() -> ctypes.CDLL:
    global _DLL, _DLL_PATH
    with _LOCK:
        path = dll_path()
        if _DLL is not None and _DLL_PATH == path:
            return _DLL
        if not path.is_file():
            raise NativeGpuError(f"找不到原生核心 {path}；请运行 native_core\\build.bat 编译")
        if sys.platform == "win32" and hasattr(sys, "getwindowsversion") and sys.getwindowsversion().build >= 22000:
            # Allow discovery of DLLs placed next to the application, nothing is downloaded.
            pass
        try:
            dll = ctypes.CDLL(str(path))
        except OSError as exc:
            raise NativeGpuError(f"无法加载原生核心：{exc}") from exc
        dll.aether_core_version.restype = ctypes.c_int
        dll.aether_core_version_string.restype = ctypes.c_char_p
        dll.aether_core_version_string.argtypes = []
        dll.aether_render_3d.argtypes = [ctypes.POINTER(C_GPURenderParams)]
        dll.aether_render_3d.restype = ctypes.c_int
        dll.aether_yuv444_to_rgb_tile.argtypes = [ctypes.POINTER(C_GPUYuvParams)]
        dll.aether_yuv444_to_rgb_tile.restype = ctypes.c_int
        dll.aether_gdi_present.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint8), ctypes.c_int, ctypes.c_int,
                                            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int]
        dll.aether_gdi_present.restype = ctypes.c_int
        _DLL = dll
        _DLL_PATH = path
        return dll


def core_version() -> int:
    return int(_load().aether_core_version())


def core_version_string() -> str:
    raw = _load().aether_core_version_string()
    return raw.decode("utf-8", "replace") if raw else ""


def _float_ptr(arr: np.ndarray | None) -> Any:
    if arr is None:
        return ctypes.POINTER(ctypes.c_float)()
    a = np.ascontiguousarray(arr, dtype=np.float32)
    if a.size == 0:
        return ctypes.POINTER(ctypes.c_float)()
    return a.ctypes.data_as(ctypes.POINTER(ctypes.c_float))


_ERRORS = {
    -1: "空参数或缺少必要缓冲", -2: "输出尺寸无效", -3: "顶点/索引数量无效", -4: "光源数量无效",
    -5: "缺少光源数组", -6: "索引越界", -10: "原生内核内存分配失败",
}


def render_3d(spec: dict[str, Any]) -> np.ndarray:
    """Execute one Draw Call descriptor with the C11 rasterizer and return uint8 RGB24."""
    dll = _load()
    width, height = int(spec["width"]), int(spec["height"])
    mesh = spec["mesh"]
    positions = np.ascontiguousarray(mesh["positions"], dtype=np.float32)
    normals_raw = mesh.get("normals")
    normals = np.ascontiguousarray(normals_raw, dtype=np.float32) if normals_raw is not None else None
    indices = np.ascontiguousarray(mesh["indices"], dtype=np.int32)
    vertex_count = int(mesh.get("vertex_count") or len(positions) // 3)
    if len(positions) == 0 or len(positions) % 3 != 0 or vertex_count != len(positions) // 3:
        raise NativeGpuError("顶点缓冲长度与 vertex_count 不一致")
    if normals is not None and len(normals) != len(positions):
        raise NativeGpuError("法线缓冲长度必须与顶点位置一致")
    if len(indices) == 0 or len(indices) % 3 != 0 or np.any(indices < 0) or np.any(indices >= vertex_count):
        raise NativeGpuError("索引缓冲为空、非三元组或越界")
    mvp = np.ascontiguousarray(spec["mvp"], dtype=np.float32)
    model = np.ascontiguousarray(spec["model"], dtype=np.float32)
    if mvp.size != 16 or model.size != 16:
        raise NativeGpuError("mvp/model 必须为 16 元素矩阵（列主序）")
    normal_raw = spec.get("normal_matrix")
    normal_matrix = np.ascontiguousarray(normal_raw, dtype=np.float32) if normal_raw is not None else None
    if normal_matrix is not None and normal_matrix.size != 9:
        raise NativeGpuError("normal_matrix 必须为 9 元素")
    view_pos = np.ascontiguousarray(spec.get("view_pos", [0.0, 0.0, 0.0]), dtype=np.float32)
    if view_pos.size != 3:
        raise NativeGpuError("view_pos 必须为 3 元素")
    material_raw = spec["material"]
    mat = C_GPUMaterial((ctypes.c_float * 3)(*[float(x) for x in material_raw["base_color"]]),
                        float(material_raw["ambient"]), float(material_raw["diffuse"]), float(material_raw["specular"]),
                        float(material_raw["shininess"]), float(material_raw.get("emissive", 0.0)))
    lights_raw = spec.get("lights") or []
    lights_arr = (C_GPULight * max(1, len(lights_raw)))()
    for i, light in enumerate(lights_raw):
        lights_arr[i] = C_GPULight((ctypes.c_float * 3)(*[float(x) for x in light["direction"]]),
                                   (ctypes.c_float * 3)(*[float(x) for x in light["color"]]),
                                   float(light["intensity"]), 0.0)
    clear = np.ascontiguousarray(spec.get("clear_color", [0.0, 0.0, 0.0]), dtype=np.float32)
    out = np.empty((height, width, 3), dtype=np.uint8)
    params = C_GPURenderParams()
    params.width, params.height = width, height
    params.vertex_count, params.index_count, params.light_count = vertex_count, int(len(indices)), len(lights_raw)
    params.cull_mode, params.gamma_mode = int(spec.get("cull_mode", 0)), int(spec.get("gamma_mode", 0))
    params.positions = _float_ptr(positions)
    params.normals = _float_ptr(normals)
    params.indices = indices.ctypes.data_as(ctypes.POINTER(ctypes.c_int32))
    params.mvp = _float_ptr(mvp)
    params.model = _float_ptr(model)
    params.normal_matrix = _float_ptr(normal_matrix)
    params.view_pos = _float_ptr(view_pos)
    params.lights = lights_arr if lights_raw else ctypes.POINTER(C_GPULight)()
    params.material = ctypes.pointer(mat)
    params.clear_color = _float_ptr(clear)
    params.out_rgb = out.ctypes.data_as(ctypes.POINTER(ctypes.c_uint8))
    code = int(dll.aether_render_3d(ctypes.byref(params)))
    if code != 0:
        raise NativeGpuError(f"C11 3D 内核错误 {code}：{_ERRORS.get(code, '未知错误')}")
    return out


def yuv444_tile_to_rgb(y: np.ndarray, u: np.ndarray, v: np.ndarray, dst_width: int, dst_height: int, *,
                       matrix: int = 0, gamma: float = 1.0, tile: tuple[int, int, int, int] | None = None,
                       out: np.ndarray | None = None) -> np.ndarray:
    """Run the C11 BT.709 YUV444 → RGB24 pixel kernel. Optional ROI enables tiled execution."""
    dll = _load()
    yy = np.ascontiguousarray(y, dtype=np.uint8)
    uu = np.ascontiguousarray(u, dtype=np.uint8)
    vv = np.ascontiguousarray(v, dtype=np.uint8)
    if yy.ndim != 2 or uu.shape != yy.shape or vv.shape != yy.shape:
        raise NativeGpuError("Y/U/V 三个平面必须是同尺寸的二维 uint8 数组")
    src_h, src_w = yy.shape
    if out is None:
        out = np.empty((dst_height, dst_width, 3), dtype=np.uint8)
    else:
        out = np.ascontiguousarray(out, dtype=np.uint8)
        if out.shape != (dst_height, dst_width, 3):
            raise NativeGpuError("输出帧缓冲尺寸不匹配")
    if tile is None:
        tile = (0, 0, dst_width, dst_height)
    tx, ty, tw, th = [int(x) for x in tile]
    p = C_GPUYuvParams()
    p.y = yy.ctypes.data_as(ctypes.POINTER(ctypes.c_uint8))
    p.u = uu.ctypes.data_as(ctypes.POINTER(ctypes.c_uint8))
    p.v = vv.ctypes.data_as(ctypes.POINTER(ctypes.c_uint8))
    p.src_width, p.src_height = src_w, src_h
    p.stride_y = p.stride_u = p.stride_v = int(yy.strides[0])
    p.dst_width, p.dst_height = int(dst_width), int(dst_height)
    p.tile_x, p.tile_y, p.tile_width, p.tile_height = tx, ty, tw, th
    p.out_stride = int(out.strides[0])
    p.matrix = int(matrix)
    p.gamma = float(gamma)
    p.out_rgb = out.ctypes.data_as(ctypes.POINTER(ctypes.c_uint8))
    code = int(dll.aether_yuv444_to_rgb_tile(ctypes.byref(p)))
    if code != 0:
        raise NativeGpuError(f"C11 像素内核错误 {code}")
    return out


def gdi_present(hwnd: int, frame: np.ndarray, dst_x: int = 0, dst_y: int = 0, dst_w: int | None = None, dst_h: int | None = None) -> int:
    """Push RGB24 through Win32 SetDIBitsToDevice / StretchDIBits. Returns GDI scan lines or 0."""
    dll = _load()
    arr = np.ascontiguousarray(frame, dtype=np.uint8)
    if arr.ndim != 3 or arr.shape[2] != 3:
        raise NativeGpuError("GDI 送显需要 H×W×3 uint8 RGB24")
    h, w = arr.shape[:2]
    return int(dll.aether_gdi_present(ctypes.c_void_p(int(hwnd)), arr.ctypes.data_as(ctypes.POINTER(ctypes.c_uint8)),
                                      w, h, int(dst_x), int(dst_y), int(dst_w if dst_w is not None else w),
                                      int(dst_h if dst_h is not None else h)))
