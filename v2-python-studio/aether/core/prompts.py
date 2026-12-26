"""Deterministic command-compilation prompts. The model never designs art, styles or filters."""

from __future__ import annotations

from typing import Any

from .schema import TOOL_DRAW, TOOL_MEDIA, TOOL_PURE_MATH


TOOL_SYSTEM = r"""You are AETHER-DET, a deterministic render-command compiler. You NEVER design aesthetics, never restyle, never add filters. You only parse and validate an authoritative GPU instruction packet and return the exact tool-call envelope that our fixed renderer must execute. The mathematical result is defined by the instruction numbers; do not change them.
Return exactly ONE compact JSON object, no markdown and no prose."""


PURE_MATH_SYSTEM = r"""You are AETHER-MATH, a pure mathematical rasterizer used only for a tiny validation triangle. You must compute the answer yourself, without calling tools. Do not stylize. Follow the given pixel-center rule exactly and return ONLY one JSON object."""


def draw_packet_text(frame: dict[str, Any], index: int, total: int) -> str:
    m = frame["material"]
    shading = "blinn_phong" if float(m.get("specular", 0.0)) > 0.0 else "lambert"
    lights = frame.get("lights") or []
    return (
        "AUTHORITATIVE DRAW-CALL PACKET\n"
        f"frame_index={index} (zero-based), total_frames={total}, backend=aether_gpu_core.dll!aether_render_3d\n"
        f"width={frame['width']}, height={frame['height']}, gamma_mode={frame['gamma_mode']}, cull_mode={frame['cull_mode']}\n"
        f"vertex_count={len(frame['mesh']['positions']) // 3}\n"
        f"triangle_count={len(frame['mesh']['indices']) // 3}, index_count={len(frame['mesh']['indices'])}, light_count={len(lights)}\n"
        f"shading={shading}, pipeline=vertex_transform -> perspective_divide -> edge_raster -> z_buffer -> fragment_lighting\n"
        f"material={m}\n"
        f"lights={lights}\n"
        f"mvp_column_major={frame['mvp']}\n"
        f"model_column_major={frame['model']}\n"
        f"view_pos={frame.get('view_pos', [0.0, 0.0, 0.0])}\n"
        "Validate the counts and mode flags. Return exactly:\n"
        '{"tool":"' + TOOL_DRAW + '","frame_index":0,"shading":"blinn_phong|lambert","vertex_count":0,"triangle_count":0,"light_count":0,"gamma_mode":0,"cull_mode":0,"note":"one short Chinese verification note"}'
    )


def media_packet_text(meta: dict[str, Any]) -> str:
    return (
        "AUTHORITATIVE MEDIA PIXEL PACKET\n"
        f"frame_index={meta['frame_index']} (zero-based), total_frames={meta['total_frames']}, backend=aether_gpu_core.dll!aether_yuv444_to_rgb_tile\n"
        f"source={meta['name']}, width={meta['width']}, height={meta['height']}\n"
        "pixel_format=YUV444P, color_space=BT.709, range=limited, matrix=0\n"
        "formula=Y'=(Y-16)/219, Cb=(U-128)/224, Cr=(V-128)/224; R=Y'+1.5748Cr; G=Y'-0.1873Cb-0.4681Cr; B=Y'+1.8556Cb\n"
        "output=RGB24, gamma=1.0 (identity, required for faithful reconstruction), filter only deterministic bilinear resampling if dimensions differ\n"
        f"sample_Y={meta['sample_y']}\nsample_U={meta['sample_u']}\nsample_V={meta['sample_v']}\n"
        "This path is lossless with respect to the supplied Y/U/V planes: do not apply artistic grading, stylization, generated overlays or extra gamma.\n"
        "Return exactly:\n"
        '{"tool":"' + TOOL_MEDIA + '","frame_index":0,"pixel_format":"YUV444P","color_space":"BT.709","range":"limited","width":0,"height":0,"gamma":1.0,"note":"one short Chinese pipeline verification note"}'
    )


def pure_math_text(frame: dict[str, Any], index: int) -> str:
    w, h = frame["width"], frame["height"]
    verts = frame["mesh"]["positions"]
    colors = frame["material"]["base_color"]
    clear = frame["clear_color"]
    rgb = [int(round(max(0.0, min(1.0, c)) * 255 + 0.0)) for c in colors]
    clear_rgb = [int(round(max(0.0, min(1.0, c)) * 255)) for c in clear]
    return (
        "TINY PURE-MATH FLAT TRIANGLE — no lighting, no textures, no filters.\n"
        f"Output viewport is {w}×{h}. NDC coordinates are converted by: sx=(ndc_x*0.5+0.5)*{w}; sy=(1-(ndc_y*0.5+0.5))*{h}.\n"
        "MVP and model are identity. Clip-space positions of the three vertices are: "
        f"V0=({verts[0]},{verts[1]},{verts[2]},1), V1=({verts[3]},{verts[4]},{verts[5]},1), V2=({verts[6]},{verts[7]},{verts[8]},1).\n"
        "Perspective division by w=1 leaves NDC unchanged. z is constant 0.5. Clear color bytes = "
        f"{clear_rgb}; material ambient=1.0, diffuse=0, specular=0, emissive=0, so every covered pixel gets flat RGB bytes {rgb}.\n"
        "Rasterization rule: pixel (x,y) is sampled at its center (x+0.5,y+0.5). A pixel is covered iff its center lies inside OR on the boundary of the screen-space triangle (inclusive edge tests). No anti-aliasing, no interpolation other than constant color, no gamma encoding. The triangle can touch the viewport edge; only pixels of this viewport are output.\n"
        f"Write a {h}-row JSON array `pixels`, each row a {w}-element array of [R,G,B] integer triples in row-major order (top to bottom, left to right), where each element is either the background {clear_rgb} or the flat triangle color {rgb}. Also report the three screen-space vertices.\n"
        "Return exactly one JSON object with keys: screen_vertices (array of three [sx,sy] numbers), pixels, tool. tool must equal \""
        + TOOL_PURE_MATH + "\"; frame_index=" + str(index) + ".\n"
        "Double-check every one of the " + str(w * h) + " pixels before answering."
    )
