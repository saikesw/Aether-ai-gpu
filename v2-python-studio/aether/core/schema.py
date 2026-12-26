"""Wire contracts for deterministic rendering. No artistic styles or post filters exist here."""

from __future__ import annotations

import math
from typing import Any


PROTOCOL = "aether.gpu-ir/1"
COMPUTE_MODES = {
    "tool": ("AI 解析指令 + C11 内核执行", ""),
    "pure_math": ("AI 纯数学推理 · 低分辨率验证", ""),
}
VIEW_MODES = {"virtual": "AI 虚拟显卡", "reference": "参考真值", "split": "左右对照"}
TOOL_DRAW = "aether.render.draw_frame"
TOOL_MEDIA = "aether.render.yuv444_frame"
TOOL_PURE_MATH = "aether.pure_math.triangle"


class ProtocolError(RuntimeError):
    """The model returned a command that does not match the deterministic instruction packet."""


def clamp_float(value: Any, low: float, high: float, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(number):
        return default
    return max(low, min(high, number))


def _vec(value: Any, count: int, default: float = 0.0) -> list[float]:
    if not isinstance(value, (list, tuple)) or len(value) < count:
        return [default] * count
    return [clamp_float(value[i], -1e9, 1e9, default) for i in range(count)]


def normalize_tool_call(data: Any, *, kind: str, frame_index: int, expected: dict[str, Any]) -> dict[str, Any]:
    """Validate the small deterministic tool-call envelope returned by the LLM."""
    if not isinstance(data, dict):
        raise ProtocolError("AI 工具调用不是 JSON 对象")
    tool = str(data.get("tool") or "").strip()
    expected_tool = {"draw": TOOL_DRAW, "media": TOOL_MEDIA, "pure_math": TOOL_PURE_MATH}.get(kind, "")
    if tool != expected_tool:
        raise ProtocolError(f"工具名不匹配：期望 {expected_tool}，收到 {tool or '空'}")
    try:
        index = int(data.get("frame_index"))
    except (TypeError, ValueError) as exc:
        raise ProtocolError("工具调用缺少有效 frame_index") from exc
    if index != frame_index:
        raise ProtocolError(f"帧号不匹配：期望 {frame_index}，收到 {index}")
    call = {"tool": tool, "frame_index": index}
    if kind == "draw":
        if str(data.get("shading") or "").lower() not in ("lambert", "blinn_phong"):
            raise ProtocolError("shading 必须是 lambert 或 blinn_phong")
        call["shading"] = str(data["shading"]).lower()
        call["vertex_count"] = int(data.get("vertex_count", -1))
        call["triangle_count"] = int(data.get("triangle_count", -1))
        call["light_count"] = int(data.get("light_count", -1))
        if call["vertex_count"] != expected["vertex_count"] or call["triangle_count"] != expected["triangle_count"] or call["light_count"] != expected["light_count"]:
            raise ProtocolError("AI 解析出的顶点/三角形/光源数量与指令包不一致")
        call["gamma_mode"] = int(data.get("gamma_mode", -1))
        call["cull_mode"] = int(data.get("cull_mode", -1))
        if call["gamma_mode"] not in (0, 1) or call["cull_mode"] not in (0, 1, 2):
            raise ProtocolError("gamma_mode/cull_mode 非法")
        if call["gamma_mode"] != expected["gamma_mode"] or call["cull_mode"] != expected["cull_mode"]:
            raise ProtocolError("AI 解析出的 gamma/cull 参数与指令包不一致")
        call["width"], call["height"] = int(expected["width"]), int(expected["height"])
        call["execute"] = "aether_gpu_core.dll!aether_render_3d"
    elif kind == "media":
        if str(data.get("pixel_format") or "").upper() not in ("YUV444P", "YUV444"):
            raise ProtocolError("pixel_format 必须是 YUV444P")
        if str(data.get("color_space") or "").upper().replace(".", "").replace("-", "") not in ("BT709",):
            raise ProtocolError("color_space 必须是 BT.709")
        if str(data.get("range") or "").lower() != "limited":
            raise ProtocolError("range 必须是 limited")
        w, h = int(data.get("width", -1)), int(data.get("height", -1))
        if (w, h) != (expected["width"], expected["height"]):
            raise ProtocolError("AI 解析出的媒体尺寸与帧包不一致")
        try:
            gamma = float(data.get("gamma", -1.0))
        except (TypeError, ValueError) as exc:
            raise ProtocolError("gamma 非法") from exc
        if not math.isfinite(gamma) or abs(gamma - 1.0) > 1e-9:
            raise ProtocolError("原画保真路径要求 gamma=1.0，不做额外色调处理")
        call.update({"pixel_format": "YUV444P", "color_space": "BT.709", "range": "limited", "width": w, "height": h,
                     "gamma": 1.0, "execute": "aether_gpu_core.dll!aether_yuv444_to_rgb_tile"})
    else:
        call["execute"] = "pure_math_output"
    return call


def parse_pure_math_pixels(data: dict[str, Any], width: int, height: int) -> tuple[Any, list[list[list[int]]]]:
    """Parse the pixels and screen vertices of the AI pure-math triangle verifier."""
    pixels = data.get("pixels")
    if isinstance(pixels, str):
        try:
            import json
            pixels = json.loads(pixels)
        except Exception as exc:
            raise ProtocolError("pixels 字符串不是合法 JSON") from exc
    if not isinstance(pixels, list) or len(pixels) != height:
        raise ProtocolError(f"AI 像素矩阵行数应为 {height}")
    grid: list[list[list[int]]] = []
    for row in pixels:
        if isinstance(row, str):
            row = row.split()
        if not isinstance(row, list) or len(row) != width:
            raise ProtocolError(f"AI 像素矩阵每行应有 {width} 个像素")
        out_row: list[list[int]] = []
        for pixel in row:
            if isinstance(pixel, str):
                text = pixel.strip().lstrip("#")
                try:
                    if text.startswith("[") or text.startswith("("):
                        import json
                        pixel = json.loads(text.replace("(", "[").replace(")", "]"))
                    elif len(text) == 6:
                        pixel = [int(text[i:i + 2], 16) for i in (0, 2, 4)]
                except Exception as exc:
                    raise ProtocolError("AI 像素颜色格式非法") from exc
            if isinstance(pixel, str) and "," in pixel:
                try:
                    pixel = [int(x) for x in pixel.split(",")]
                except ValueError as exc:
                    raise ProtocolError("AI 像素颜色格式非法") from exc
            if not isinstance(pixel, (list, tuple)) or len(pixel) != 3:
                raise ProtocolError("AI 像素必须是 [R,G,B]")
            try:
                rgb = [int(pixel[0]), int(pixel[1]), int(pixel[2])]
            except (TypeError, ValueError) as exc:
                raise ProtocolError("AI 像素 RGB 必须是整数") from exc
            if any(v < 0 or v > 255 for v in rgb):
                raise ProtocolError("AI 像素 RGB 超出 0..255")
            out_row.append(rgb)
        grid.append(out_row)
    vertices = data.get("screen_vertices")
    norm_vertices: list[list[float]] = []
    if isinstance(vertices, list):
        for v in vertices[:8]:
            if isinstance(v, (list, tuple)) and len(v) >= 2:
                try:
                    norm_vertices.append([float(v[0]), float(v[1])])
                except (TypeError, ValueError):
                    pass
    return norm_vertices, grid
