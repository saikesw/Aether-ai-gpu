"""AETHER GPU instruction streams: built-in meshes, OBJ/JSON/AEGP loaders and transforms."""

from __future__ import annotations

import json
import math
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from .schema import PROTOCOL, ProtocolError


class ProgramError(RuntimeError):
    pass


def _normalize(v: list[float]) -> list[float]:
    n = math.sqrt(sum(x * x for x in v))
    return [x / n for x in v] if n > 1e-15 else [0.0, 0.0, 1.0]


def _col_major(m: np.ndarray) -> list[float]:
    return np.asarray(m, dtype=np.float64).T.reshape(-1).tolist()


def rotation_y(angle: float) -> np.ndarray:
    c, s = math.cos(angle), math.sin(angle)
    return np.array([[c, 0, s, 0], [0, 1, 0, 0], [-s, 0, c, 0], [0, 0, 0, 1]], dtype=np.float64)


def rotation_x(angle: float) -> np.ndarray:
    c, s = math.cos(angle), math.sin(angle)
    return np.array([[1, 0, 0, 0], [0, c, -s, 0], [0, s, c, 0], [0, 0, 0, 1]], dtype=np.float64)


def look_at(eye: tuple[float, float, float], target: tuple[float, float, float], up: tuple[float, float, float]) -> np.ndarray:
    e = np.asarray(eye, dtype=np.float64)
    t = np.asarray(target, dtype=np.float64)
    u = np.asarray(up, dtype=np.float64)
    f = t - e
    f /= np.linalg.norm(f)
    s = np.cross(f, u)
    s /= np.linalg.norm(s)
    uu = np.cross(s, f)
    m = np.eye(4, dtype=np.float64)
    m[0, :3] = s
    m[1, :3] = uu
    m[2, :3] = -f
    m[:3, 3] = [-np.dot(s, e), -np.dot(uu, e), np.dot(f, e)]
    return m


def perspective(fov_y_deg: float, aspect: float, near: float, far: float) -> np.ndarray:
    f = 1.0 / math.tan(math.radians(fov_y_deg) / 2.0)
    m = np.zeros((4, 4), dtype=np.float64)
    m[0, 0] = f / aspect
    m[1, 1] = f
    m[2, 2] = (far + near) / (near - far)
    m[2, 3] = (2.0 * far * near) / (near - far)
    m[3, 2] = -1.0
    return m


def _mesh_cube() -> dict[str, Any]:
    positions: list[float] = []
    normals: list[float] = []
    indices: list[int] = []
    faces = [
        ((0, 0, 1), [(-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1)]),
        ((0, 0, -1), [(1, -1, -1), (-1, -1, -1), (-1, 1, -1), (1, 1, -1)]),
        ((1, 0, 0), [(1, -1, 1), (1, -1, -1), (1, 1, -1), (1, 1, 1)]),
        ((-1, 0, 0), [(-1, -1, -1), (-1, -1, 1), (-1, 1, 1), (-1, 1, -1)]),
        ((0, 1, 0), [(-1, 1, 1), (1, 1, 1), (1, 1, -1), (-1, 1, -1)]),
        ((0, -1, 0), [(-1, -1, -1), (1, -1, -1), (1, -1, 1), (-1, -1, 1)]),
    ]
    for normal, corners in faces:
        base = len(positions) // 3
        for corner in corners:
            positions.extend(float(x) for x in corner)
            normals.extend(float(x) for x in normal)
        indices.extend([base, base + 1, base + 2, base, base + 2, base + 3])
    return {"positions": positions, "normals": normals, "indices": indices}


def _mesh_octahedron() -> dict[str, Any]:
    signs = [(1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)]
    faces = [(0, 2, 4), (2, 1, 4), (1, 3, 4), (3, 0, 4), (2, 0, 5), (1, 2, 5), (3, 1, 5), (0, 3, 5)]
    positions: list[float] = []
    normals: list[float] = []
    indices: list[int] = []
    for face in faces:
        pts = [tuple(float(c) * 1.35 for c in signs[i]) for i in face]
        centroid = [sum(p[k] for p in pts) / 3.0 for k in range(3)]
        n = _normalize(centroid)
        base = len(positions) // 3
        for p in pts:
            positions.extend(p)
            normals.extend(n)
        indices.extend([base, base + 1, base + 2])
    return {"positions": positions, "normals": normals, "indices": indices}


def _mesh_smooth_octahedron() -> dict[str, Any]:
    positions = [1.25, 0, 0, -1.25, 0, 0, 0, 1.35, 0, 0, -1.35, 0, 0, 0, 1.25, 0, 0, -1.25]
    indices = [0, 2, 4, 2, 1, 4, 1, 3, 4, 3, 0, 4, 2, 0, 5, 1, 2, 5, 3, 1, 5, 0, 3, 5]
    normals = []
    for i in range(0, len(positions), 3):
        normals.extend(_normalize(positions[i:i + 3]))
    return {"positions": positions, "normals": normals, "indices": indices}


def _default_draw(width: int, height: int, mesh: dict[str, Any], angle: float, *, base_color: list[float], clear: list[float], gamma_mode: int = 1) -> dict[str, Any]:
    eye = (0.0, 1.15, 5.6)
    model = rotation_y(angle) @ rotation_x(-0.46)
    view = look_at(eye, (0.0, 0.0, 0.0), (0.0, 1.0, 0.0))
    proj = perspective(43.0, width / float(height), 0.1, 80.0)
    mvp = proj @ view @ model
    return {
        "width": width, "height": height, "gamma_mode": gamma_mode, "cull_mode": 0,
        "clear_color": [float(x) for x in clear],
        "mesh": {"positions": list(mesh["positions"]), "normals": list(mesh["normals"]) if mesh.get("normals") is not None else None,
                 "indices": [int(x) for x in mesh["indices"]], "vertex_count": len(mesh["positions"]) // 3},
        "mvp": _col_major(mvp), "model": _col_major(model), "view": _col_major(view), "projection": _col_major(proj),
        "view_pos": list(eye),
        "lights": [
            {"direction": _normalize([-0.45, -0.75, -0.48]), "color": [1.0, 0.94, 0.86], "intensity": 0.92},
            {"direction": _normalize([0.65, 0.1, -0.75]), "color": [0.62, 0.78, 1.0], "intensity": 0.42},
            {"direction": _normalize([0.15, -0.42, 0.9]), "color": [0.95, 0.58, 0.38], "intensity": 0.22},
        ],
        "material": {"base_color": list(base_color), "ambient": 0.14, "diffuse": 0.82, "specular": 0.48, "shininess": 36.0, "emissive": 0.0},
    }


def make_cube_program(width: int = 320, height: int = 240, frames: int = 12, mesh: dict[str, Any] | None = None,
                      title: str = "ROTATING CUBE · 确定性 3D 指令流", description: str = "") -> "RenderProgram":
    mesh = mesh or _mesh_cube()
    out = []
    for i in range(frames):
        angle = 0.32 + i * (2.0 * math.pi / max(1, frames))
        out.append(_default_draw(width, height, mesh, angle, base_color=[0.86, 0.31, 0.16], clear=[0.012, 0.020, 0.036], gamma_mode=1))
    return RenderProgram(title=title, description=description or "内置立方体 · 24 顶点 / 12 三角形 · 旋转序列", frames=out,
                         source="builtin:cube", width=width, height=height)


def make_octahedron_program(width: int = 320, height: int = 240, frames: int = 12) -> "RenderProgram":
    mesh = _mesh_octahedron()
    out = []
    for i in range(frames):
        angle = 0.25 + i * (2.0 * math.pi / max(1, frames))
        frame = _default_draw(width, height, mesh, angle, base_color=[0.16, 0.62, 0.78], clear=[0.012, 0.016, 0.030], gamma_mode=1)
        frame["material"].update({"specular": 0.72, "shininess": 58.0, "ambient": 0.17})
        out.append(frame)
    return RenderProgram(title="FACETED POLYHEDRON · 八面体", description="内置多面体 · 24 个分面顶点 / 8 个三角形 · Blinn-Phong", frames=out,
                         source="builtin:octahedron", width=width, height=height)


def make_pure_math_program() -> "RenderProgram":
    """8×6 flat triangle crafted so no pixel center lies on the hypotenuse."""
    width, height = 8, 6
    positions = [-0.75, 2.0 / 3.0, 0.5, 0.75, 2.0 / 3.0, 0.5, -0.75, -1.0, 0.5]
    identity = [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]
    frame = {
        "width": width, "height": height, "gamma_mode": 0, "cull_mode": 0,
        "clear_color": [0.0, 0.0, 0.0], "mvp": identity, "model": identity, "view_pos": [0.0, 0.0, 2.0],
        "mesh": {"positions": positions, "normals": [0.0, 0.0, 1.0] * 3, "indices": [0, 1, 2], "vertex_count": 3},
        "lights": [],
        "material": {"base_color": [64.0 / 255.0, 128.0 / 255.0, 1.0], "ambient": 1.0, "diffuse": 0.0, "specular": 0.0, "shininess": 1.0, "emissive": 0.0},
    }
    return RenderProgram(title="PURE MATH TRIANGLE · 8×6", description="AI 纯数学推理验证图元 · 平面三角 / 无光照 / 无抗锯齿", frames=[frame],
                         source="builtin:pure_math", width=width, height=height, pure_math=True)


def pure_math_allowed(program: "RenderProgram") -> bool:
    if not program.pure_math or len(program.frames) != 1:
        return False
    f = program.frames[0]
    return f["width"] * f["height"] <= 64 and len(f["mesh"]["indices"]) == 3 and not (f.get("lights") or [])


@dataclass
class RenderProgram:
    title: str
    description: str
    frames: list[dict[str, Any]]
    source: str = "builtin"
    width: int = 320
    height: int = 240
    pure_math: bool = False
    binary_format: str = ""

    @property
    def task_count(self) -> int:
        return len(self.frames)

    def summary(self) -> dict[str, Any]:
        return {"protocol": PROTOCOL, "title": self.title, "description": self.description, "source": self.source,
                "frames": len(self.frames), "width": self.width, "height": self.height, "pure_math": self.pure_math,
                "vertex_count": len(self.frames[0]["mesh"]["positions"]) // 3 if self.frames else 0,
                "triangle_count": len(self.frames[0]["mesh"]["indices"]) // 3 if self.frames else 0}


def load_obj_mesh(path: str | Path) -> dict[str, Any]:
    p = Path(path)
    if not p.is_file():
        raise ProgramError(f"找不到 OBJ 模型：{p.name}")
    try:
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as exc:
        raise ProgramError(f"无法读取 OBJ：{exc}") from exc
    verts: list[tuple[float, float, float]] = []
    norms: list[tuple[float, float, float]] = []
    raw_faces: list[list[tuple[int, int]]] = []
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if parts[0] == "v" and len(parts) >= 4:
            verts.append((float(parts[1]), float(parts[2]), float(parts[3])))
        elif parts[0] == "vn" and len(parts) >= 4:
            norms.append((float(parts[1]), float(parts[2]), float(parts[3])))
        elif parts[0] == "f" and len(parts) >= 4:
            poly: list[tuple[int, int]] = []
            for token in parts[1:]:
                fields = token.split("/")
                vi = int(fields[0])
                vi = vi - 1 if vi > 0 else len(verts) + vi
                ni = -1
                if len(fields) >= 3 and fields[2]:
                    ni = int(fields[2])
                    ni = ni - 1 if ni > 0 else len(norms) + ni
                if vi < 0 or vi >= len(verts):
                    raise ProgramError("OBJ 面引用了不存在的顶点")
                poly.append((vi, ni))
            raw_faces.append(poly)
    if not verts or not raw_faces:
        raise ProgramError("OBJ 中没有可用的顶点或面")
    v_arr = np.asarray(verts, dtype=np.float64)
    center = (v_arr.max(axis=0) + v_arr.min(axis=0)) / 2.0
    extent = float(np.max(v_arr.max(axis=0) - v_arr.min(axis=0)))
    scale = 2.6 / max(1e-9, extent)
    v_arr = (v_arr - center) * scale
    # Expand into render-ready indexed vertices keyed by (position,normal).
    key_to_out: dict[tuple[int, int], int] = {}
    positions: list[float] = []
    out_normals: list[float] = []
    indices: list[int] = []
    has_vn = bool(norms) and all(ni >= 0 for poly in raw_faces for _, ni in poly)
    if not has_vn:
        acc: dict[int, np.ndarray] = {}
        for poly in raw_faces:
            for j in range(1, len(poly) - 1):
                ids = [poly[0][0], poly[j][0], poly[j + 1][0]]
                a, b, c = v_arr[ids[0]], v_arr[ids[1]], v_arr[ids[2]]
                fn = np.cross(b - a, c - a)
                for idx in ids:
                    acc[idx] = acc.get(idx, np.zeros(3)) + fn
        computed = []
        for i in range(len(verts)):
            n = acc.get(i, np.array([0.0, 0.0, 1.0]))
            ln = float(np.linalg.norm(n))
            computed.append(tuple(n / ln) if ln > 1e-15 else (0.0, 0.0, 1.0))
        norms = computed
    for poly in raw_faces:
        face_indices: list[int] = []
        for vi, ni in poly:
            normal_idx = ni if has_vn else vi
            if normal_idx < 0 or normal_idx >= len(norms):
                raise ProgramError("OBJ 法线索引越界")
            key = (vi, normal_idx)
            if key not in key_to_out:
                key_to_out[key] = len(positions) // 3
                positions.extend(float(x) for x in v_arr[vi])
                out_normals.extend(float(x) for x in _normalize(list(norms[normal_idx])))
            face_indices.append(key_to_out[key])
        for j in range(1, len(face_indices) - 1):
            indices.extend([face_indices[0], face_indices[j], face_indices[j + 1]])
    return {"positions": positions, "normals": out_normals, "indices": indices}


def validate_frame(raw: Any, default_width: int = 320, default_height: int = 240) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ProgramError("渲染指令帧不是对象")
    mesh = raw.get("mesh")
    if not isinstance(mesh, dict):
        raise ProgramError("渲染指令缺少 mesh")
    pos = [float(x) for x in mesh.get("positions", [])]
    idx = [int(x) for x in mesh.get("indices", [])]
    if len(pos) == 0 or len(pos) % 3 != 0 or len(idx) == 0 or len(idx) % 3 != 0:
        raise ProgramError("mesh positions/indices 长度非法")
    vcount = len(pos) // 3
    if any(i < 0 or i >= vcount for i in idx):
        raise ProgramError("mesh 索引越界")
    norm = mesh.get("normals")
    if norm is not None:
        norm = [float(x) for x in norm]
        if len(norm) != len(pos):
            raise ProgramError("normals 与 positions 数量不一致")
    material = raw.get("material") or {}
    base = [float(x) for x in material.get("base_color", [0.8, 0.8, 0.8])]
    if len(base) != 3:
        raise ProgramError("material.base_color 必须 3 元")
    mat = {"base_color": base, "ambient": float(material.get("ambient", 0.15)), "diffuse": float(material.get("diffuse", 0.8)),
           "specular": float(material.get("specular", 0.0)), "shininess": float(material.get("shininess", 1.0)),
           "emissive": float(material.get("emissive", 0.0))}
    lights = []
    for light in raw.get("lights") or []:
        d = [float(x) for x in light.get("direction", [0.0, -1.0, 0.0])]
        c = [float(x) for x in light.get("color", [1.0, 1.0, 1.0])]
        if len(d) != 3 or len(c) != 3:
            raise ProgramError("光源 direction/color 必须 3 元")
        lights.append({"direction": d, "color": c, "intensity": float(light.get("intensity", 1.0))})
    mvp = [float(x) for x in raw.get("mvp", [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1])]
    model = [float(x) for x in raw.get("model", [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1])]
    if len(mvp) != 16 or len(model) != 16:
        raise ProgramError("mvp/model 必须是 16 个 float（列主序）")
    view_pos = [float(x) for x in raw.get("view_pos", [0.0, 0.0, 0.0])]
    if len(view_pos) != 3:
        raise ProgramError("view_pos 必须 3 元")
    normal_matrix = raw.get("normal_matrix")
    if normal_matrix is not None:
        normal_matrix = [float(x) for x in normal_matrix]
        if len(normal_matrix) != 9:
            raise ProgramError("normal_matrix 必须 9 元")
    clear = [float(x) for x in raw.get("clear_color", [0.0, 0.0, 0.0])]
    if len(clear) != 3:
        raise ProgramError("clear_color 必须 3 元")
    w = int(raw.get("width") or default_width)
    h = int(raw.get("height") or default_height)
    if w <= 0 or h <= 0 or w > 4096 or h > 4096:
        raise ProgramError("渲染分辨率超出护栏（1..4096）")
    gamma = int(raw.get("gamma_mode", 0))
    cull = int(raw.get("cull_mode", 0))
    if gamma not in (0, 1) or cull not in (0, 1, 2):
        raise ProgramError("gamma_mode/cull_mode 非法")
    return {"width": w, "height": h, "gamma_mode": gamma, "cull_mode": cull, "clear_color": clear,
            "mesh": {"positions": pos, "normals": norm, "indices": idx, "vertex_count": vcount},
            "mvp": mvp, "model": model, "normal_matrix": normal_matrix, "view_pos": view_pos, "lights": lights, "material": mat}


def load_program_json(path: str | Path, default_width: int = 320, default_height: int = 240) -> RenderProgram:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ProgramError(f"无法读取 GPU JSON 指令流：{exc}") from exc
    if not isinstance(raw, dict) or not isinstance(raw.get("frames"), list) or not raw["frames"]:
        raise ProgramError("GPU JSON 必须包含非空 frames 数组")
    frames = [validate_frame(f, int(raw.get("width") or default_width), int(raw.get("height") or default_height)) for f in raw["frames"]]
    return RenderProgram(title=str(raw.get("title") or Path(path).stem), description=str(raw.get("description") or "外部 JSON Draw Call 序列"), frames=frames,
                         source=str(Path(path).resolve()), width=frames[0]["width"], height=frames[0]["height"], pure_math=bool(raw.get("pure_math", False)))


_AEGP_MAGIC = b"AEGP"
_AEGP_VERSION = 1
_FRAME_SPEC = struct.Struct("<8i11f")


def encode_program_binary(program: RenderProgram) -> bytes:
    out = bytearray(struct.pack("<4sII", _AEGP_MAGIC, _AEGP_VERSION, len(program.frames)))
    for frame in program.frames:
        mesh = frame["mesh"]
        pos = np.asarray(mesh["positions"], dtype="<f4")
        has_normals = mesh.get("normals") is not None
        norm = np.asarray(mesh["normals"], dtype="<f4") if has_normals else np.zeros(0, dtype="<f4")
        idx = np.asarray(mesh["indices"], dtype="<i4")
        mvp = np.asarray(frame["mvp"], dtype="<f4")
        model = np.asarray(frame["model"], dtype="<f4")
        view_pos = np.asarray(frame["view_pos"], dtype="<f4")
        nm = frame.get("normal_matrix")
        norm_mat = np.asarray(nm if nm is not None else [0.0] * 9, dtype="<f4")
        flags = (1 if has_normals else 0) | (2 if nm is not None else 0)
        mat = frame["material"]
        lights = frame.get("lights") or []
        header = _FRAME_SPEC.pack(
            int(frame["width"]), int(frame["height"]), int(frame["gamma_mode"]), int(frame["cull_mode"]), flags, len(lights),
            len(pos) // 3, len(idx),
            *[float(x) for x in frame["clear_color"]], *[float(x) for x in mat["base_color"]], float(mat["ambient"]), float(mat["diffuse"]),
            float(mat["specular"]), float(mat["shininess"]), float(mat.get("emissive", 0.0)),
        )
        out.extend(header)
        out.extend(pos.tobytes()); out.extend(norm.tobytes()); out.extend(idx.tobytes())
        out.extend(mvp.tobytes()); out.extend(model.tobytes()); out.extend(view_pos.tobytes()); out.extend(norm_mat.tobytes())
        for light in lights:
            out.extend(np.asarray([*light["direction"], 0.0, *light["color"], float(light["intensity"])], dtype="<f4").tobytes())
    return bytes(out)


def decode_program_binary(data: bytes) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    if len(data) < 12 or data[:4] != _AEGP_MAGIC:
        raise ProgramError("不是 AEGP 二进制 Draw Call 流（magic 不匹配）")
    magic, version, frame_count = struct.unpack_from("<4sII", data, 0)
    if version != _AEGP_VERSION:
        raise ProgramError(f"不支持的 AEGP 版本 {version}")
    if frame_count <= 0 or frame_count > 10000:
        raise ProgramError("AEGP 帧数非法")
    off = 12
    frames: list[dict[str, Any]] = []
    def need(nbytes: int) -> None:
        if off + nbytes > len(data):
            raise ProgramError("AEGP 文件截断")

    def take(fmt: str) -> tuple[Any, ...]:
        nonlocal off
        size = struct.calcsize(fmt)
        if off + size > len(data):
            raise ProgramError("AEGP 文件截断")
        vals = struct.unpack_from(fmt, data, off)
        off += size
        return vals

    for _ in range(frame_count):
        vals = take("<8i11f")
        width, height, gamma, cull, flags, light_count, vcount, icount = vals[:8]
        floats = vals[8:]
        if width <= 0 or height <= 0 or vcount <= 0 or icount <= 0 or vcount > 2_000_000 or icount > 6_000_000 or light_count > 64:
            raise ProgramError("AEGP 帧头字段非法")
        need(vcount * 12)
        pos = np.frombuffer(data, dtype="<f4", count=vcount * 3, offset=off).astype(np.float64); off += vcount * 12
        if flags & 1:
            need(vcount * 12)
            norm = np.frombuffer(data, dtype="<f4", count=vcount * 3, offset=off).astype(np.float64); off += vcount * 12
        else:
            norm = None
        need(icount * 4)
        idx = np.frombuffer(data, dtype="<i4", count=icount, offset=off).astype(np.int64); off += icount * 4
        need(64 + 64 + 12 + 36)
        mvp = np.frombuffer(data, dtype="<f4", count=16, offset=off).astype(np.float64); off += 64
        model = np.frombuffer(data, dtype="<f4", count=16, offset=off).astype(np.float64); off += 64
        view_pos = np.frombuffer(data, dtype="<f4", count=3, offset=off).astype(np.float64); off += 12
        nm = np.frombuffer(data, dtype="<f4", count=9, offset=off).astype(np.float64); off += 36
        lights = []
        for _l in range(light_count):
            vals_l = take("<8f")
            lights.append({"direction": list(vals_l[:3]), "color": list(vals_l[4:7]), "intensity": float(vals_l[7])})
        raw = {
            "width": width, "height": height, "gamma_mode": gamma, "cull_mode": cull, "clear_color": list(floats[:3]),
            "mvp": mvp.tolist(), "model": model.tolist(), "view_pos": view_pos.tolist(), "normal_matrix": nm.tolist() if (flags & 2) else None,
            "mesh": {"positions": pos.tolist(), "normals": norm.tolist() if norm is not None else None, "indices": idx.tolist()},
            "material": {"base_color": list(floats[3:6]), "ambient": floats[6], "diffuse": floats[7], "specular": floats[8], "shininess": floats[9], "emissive": floats[10]},
            "lights": lights,
        }
        frames.append(validate_frame(raw, width, height))
    meta = {"title": "AEGP BINARY STREAM", "description": f"AEGP v{version} 二进制 Draw Call 流 · {frame_count} 帧"}
    return frames, meta


def load_program_binary(path: str | Path) -> RenderProgram:
    try:
        data = Path(path).read_bytes()
    except OSError as exc:
        raise ProgramError(f"无法读取 AEGP 二进制流：{exc}") from exc
    frames, meta = decode_program_binary(data)
    return RenderProgram(title=Path(path).stem, description=meta["description"], frames=frames, source=str(Path(path).resolve()),
                         width=frames[0]["width"], height=frames[0]["height"])


def load_program_any(path: str | Path, width: int = 320, height: int = 240, frames: int = 12) -> RenderProgram:
    p = Path(path)
    suffix = p.suffix.lower()
    if suffix == ".obj":
        mesh = load_obj_mesh(p)
        return make_cube_program(width, height, frames, mesh=mesh, title=f"OBJ · {p.stem}", description=f"外部 OBJ 网格 · {len(mesh['positions']) // 3} 顶点 / {len(mesh['indices']) // 3} 三角形 · 旋转序列")
    if suffix == ".json":
        return load_program_json(p, width, height)
    if suffix in (".aegp", ".bin"):
        return load_program_binary(p)
    raise ProgramError("仅支持 .obj、GPU 指令 .json 或 .aegp 二进制流")
