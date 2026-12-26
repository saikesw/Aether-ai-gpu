from __future__ import annotations

import copy
import ctypes
import json
import math
import random
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from aether.config import ROOT
from aether.core.gpu_ir import (
    ProgramError, decode_program_binary, encode_program_binary, load_obj_mesh, load_program_any,
    make_cube_program, make_octahedron_program, make_pure_math_program, pure_math_allowed,
)
from aether.core.native_gpu import NativeGpuError, core_version, core_version_string, gdi_present, render_3d, yuv444_tile_to_rgb
from aether.core.pixel_ops import rgb_to_yuv444_bt709_limited
from aether.core.reference import aggregate_metrics, compare_rgb, render_3d_reference, yuv444_to_rgb_reference
from aether.core.schema import TOOL_DRAW, TOOL_MEDIA, TOOL_PURE_MATH, ProtocolError, normalize_tool_call, parse_pure_math_pixels


class SchemaAndProgramTests(unittest.TestCase):
    def test_native_core_version_contract(self) -> None:
        self.assertEqual(core_version(), 200)
        self.assertIn("2.0.0", core_version_string())
        self.assertIn("C11", core_version_string())

    def test_builtin_programs_are_real_indexed_meshes(self) -> None:
        cube = make_cube_program(320, 240, 12)
        self.assertEqual((cube.task_count, cube.width, cube.height), (12, 320, 240))
        f = cube.frames[0]
        self.assertEqual((len(f["mesh"]["positions"]) // 3, len(f["mesh"]["indices"]) // 3, len(f["lights"])), (24, 12, 3))
        self.assertEqual(len(f["mvp"]), 16)
        self.assertEqual(len(f["model"]), 16)
        self.assertEqual(f["material"]["specular"] > 0, True)
        self.assertTrue(all(cube.frames[i]["mvp"] != cube.frames[i + 1]["mvp"] for i in range(11)))
        octa = make_octahedron_program(320, 240, 12)
        self.assertEqual((len(octa.frames[0]["mesh"]["positions"]) // 3, len(octa.frames[0]["mesh"]["indices"]) // 3), (24, 8))
        tiny = make_pure_math_program()
        self.assertEqual((tiny.width, tiny.height, tiny.task_count), (8, 6, 1))
        self.assertTrue(pure_math_allowed(tiny))
        self.assertFalse(pure_math_allowed(cube))
        self.assertEqual(tiny.frames[0]["lights"], [])

    def test_tool_call_envelope_validation(self) -> None:
        draw = {"tool": TOOL_DRAW, "frame_index": 3, "shading": "blinn_phong", "vertex_count": 24, "triangle_count": 12,
                "light_count": 3, "gamma_mode": 1, "cull_mode": 0, "note": "ok"}
        expected = {"vertex_count": 24, "triangle_count": 12, "light_count": 3, "gamma_mode": 1, "cull_mode": 0, "width": 320, "height": 240}
        call = normalize_tool_call(draw, kind="draw", frame_index=3, expected=expected)
        self.assertEqual((call["execute"], call["width"], call["height"]), ("aether_gpu_core.dll!aether_render_3d", 320, 240))
        for key, bad in (("tool", "aether.art.style"), ("frame_index", 2), ("triangle_count", 11), ("gamma_mode", 0), ("shading", "tone_map")):
            broken = dict(draw)
            broken[key] = bad
            with self.assertRaises(ProtocolError):
                normalize_tool_call(broken, kind="draw", frame_index=3, expected=expected)
        media = {"tool": TOOL_MEDIA, "frame_index": 0, "pixel_format": "YUV444P", "color_space": "BT.709", "range": "limited", "width": 960, "height": 590, "gamma": 1.0}
        good = normalize_tool_call(media, kind="media", frame_index=0, expected={"width": 960, "height": 590})
        self.assertIn("aether_yuv444_to_rgb_tile", good["execute"])
        for key, bad in (("range", "full"), ("gamma", 2.2), ("color_space", "BT.601"), ("width", 959)):
            broken = dict(media)
            broken[key] = bad
            with self.assertRaises(ProtocolError):
                normalize_tool_call(broken, kind="media", frame_index=0, expected={"width": 960, "height": 590})

    def test_pure_math_pixel_matrix_parser(self) -> None:
        rows = [[f"#{r:02x}5080" for _ in range(3)] for r in range(2)]
        data = {"tool": TOOL_PURE_MATH, "frame_index": 0, "screen_vertices": [[1, 1], [7, 1], [1, 6]], "pixels": rows}
        call = normalize_tool_call(data, kind="pure_math", frame_index=0, expected={})
        self.assertEqual(call["tool"], TOOL_PURE_MATH)
        verts, grid = parse_pure_math_pixels(data, 3, 2)
        self.assertEqual(verts[2], [1.0, 6.0])
        self.assertEqual(grid[1][0], [0x01, 0x50, 0x80])
        for bad in ([], [[[0, 0, 0]] * 3], [[[256, 0, 0]] * 3] * 2, [[[0, 0]] * 3] * 2):
            with self.assertRaises(ProtocolError):
                parse_pure_math_pixels({"pixels": bad}, 3, 2)


class NativeRasterizerTests(unittest.TestCase):
    def test_cube_c11_matches_independent_float64_reference_exactly(self) -> None:
        program = make_cube_program(320, 240, 12)
        for idx in (0, 7):
            frame = program.frames[idx]
            a = render_3d(frame)
            b = render_3d(frame)
            np.testing.assert_array_equal(a, b)
            ref = render_3d_reference(frame)
            m = compare_rgb(a, ref)
            self.assertEqual((m["psnr_db"], m["mae"], m["pixel_match_percent"], m["max_abs_diff"]), (None, 0.0, 100.0, 0))
            self.assertEqual(a.shape, (240, 320, 3))
            self.assertEqual(a.dtype, np.uint8)
            self.assertGreater(len(np.unique(a.reshape(-1, 3), axis=0)), 12)
        self.assertEqual(program.frames[0]["mvp"] != program.frames[7]["mvp"], True)

    def test_faceted_polyhedron_accurate_and_transform_sensitive(self) -> None:
        program = make_octahedron_program(320, 240, 12)
        a = render_3d(program.frames[3])
        ref = render_3d_reference(program.frames[3])
        m = compare_rgb(a, ref)
        self.assertGreater(m["psnr_db"], 85.0)
        self.assertLess(m["mae"], 0.001)
        self.assertGreater(m["pixel_match_percent"], 99.99)
        self.assertLessEqual(m["max_abs_diff"], 1)
        other = render_3d(program.frames[5])
        self.assertGreater(int(np.count_nonzero(a != other)), 1000)

    def test_pure_math_triangle_reference_truth(self) -> None:
        frame = make_pure_math_program().frames[0]
        a = render_3d(frame)
        ref = render_3d_reference(frame)
        np.testing.assert_array_equal(a, ref)
        red = a[..., 0]
        expected = [[0, 0, 0, 0, 0, 0, 0, 0], [0, 64, 64, 64, 64, 64, 0, 0], [0, 64, 64, 64, 64, 0, 0, 0],
                    [0, 64, 64, 64, 0, 0, 0, 0], [0, 64, 64, 0, 0, 0, 0, 0], [0, 64, 0, 0, 0, 0, 0, 0]]
        self.assertEqual(red.tolist(), expected)
        covered = a[..., 0] == 64
        self.assertTrue(np.all(a[covered] == np.array([64, 128, 255], dtype=np.uint8)))
        self.assertTrue(np.all(a[~covered] == 0))
        self.assertEqual(int(covered.sum()), int(np.count_nonzero(expected)))

    def test_bad_native_raster_inputs_return_clear_errors(self) -> None:
        frame = copy.deepcopy(make_cube_program(64, 48, 1).frames[0])
        frame["mesh"]["indices"][0] = 99
        with self.assertRaises(NativeGpuError):
            render_3d(frame)
        frame = copy.deepcopy(make_cube_program(64, 48, 1).frames[0])
        frame["mesh"]["normals"] = frame["mesh"]["normals"][:-3]
        with self.assertRaises((NativeGpuError, ValueError, IndexError)):
            render_3d(frame)
        frame = copy.deepcopy(make_cube_program(64, 48, 1).frames[0])
        frame["lights"] = []
        a = render_3d(frame)
        self.assertEqual(a.shape, (48, 64, 3))


class NativePixelAndMetricsTests(unittest.TestCase):
    def test_yuv444_bt709_c_matches_independent_reference_and_tiles(self) -> None:
        rng = np.random.default_rng(20261225)
        rgb = rng.integers(0, 256, (90, 160, 3), dtype=np.uint8)
        y, u, v = rgb_to_yuv444_bt709_limited(rgb)
        self.assertEqual((y.shape, u.shape, v.shape), ((90, 160),) * 3)
        c = yuv444_tile_to_rgb(y, u, v, 160, 90)
        ref = yuv444_to_rgb_reference(y, u, v, 160, 90)
        m = compare_rgb(c, ref)
        self.assertEqual((m["psnr_db"], m["mae"], m["pixel_match_percent"], m["max_abs_diff"]), (None, 0.0, 100.0, 0))
        tiled = np.zeros_like(c)
        for ty in range(0, 90, 17):
            yuv444_tile_to_rgb(y, u, v, 160, 90, tile=(0, ty, 160, min(17, 90 - ty)), out=tiled)
        np.testing.assert_array_equal(tiled, c)

    def test_yuv_resample_gamma_and_full_range_follow_reference(self) -> None:
        rng = np.random.default_rng(42)
        rgb = rng.integers(0, 256, (37, 53, 3), dtype=np.uint8)
        y, u, v = rgb_to_yuv444_bt709_limited(rgb)
        for matrix, gamma in ((0, 1.0), (0, 0.72), (1, 1.0)):
            c = yuv444_tile_to_rgb(y, u, v, 91, 64, matrix=matrix, gamma=gamma)
            ref = yuv444_to_rgb_reference(y, u, v, 91, 64, matrix=matrix, gamma=gamma)
            m = compare_rgb(c, ref)
            self.assertTrue(m["psnr_db"] is None or m["psnr_db"] > 80.0)
            self.assertLess(m["mae"], 0.02)
            self.assertGreater(m["pixel_match_percent"], 99.0)
        with self.assertRaises(NativeGpuError):
            yuv444_tile_to_rgb(y, u, v[:-1], 20, 20)

    def test_original_image_fidelity_is_measured_quantization_not_lossless_rgb(self) -> None:
        src = ROOT / "assets" / "samples" / "lakeshore_dusk.jpg"
        rgb = np.asarray(Image.open(src).convert("RGB").resize((960, 590), Image.Resampling.LANCZOS), dtype=np.uint8)
        y, u, v = rgb_to_yuv444_bt709_limited(rgb)
        restored = yuv444_tile_to_rgb(y, u, v, 960, 590)
        ref = yuv444_to_rgb_reference(y, u, v, 960, 590)
        np.testing.assert_array_equal(restored, ref)
        m = compare_rgb(restored, rgb)
        self.assertEqual(m["pixels"], 566400)
        self.assertGreater(m["psnr_db"], 45.0)
        self.assertLess(m["mae"], 1.0)
        self.assertLessEqual(m["max_abs_diff"], 3)
        self.assertLess(m["pixel_match_percent"], 100.0)  # 8-bit round-trip is not bit-exact RGB

    def test_psnr_mae_exact_match_rate_formulas(self) -> None:
        a = np.zeros((4, 4, 3), dtype=np.uint8)
        self.assertEqual(compare_rgb(a, a)["psnr_db"], None)
        self.assertEqual(compare_rgb(a, a)["pixel_match_percent"], 100.0)
        b = a.copy()
        b[0, 0] = [3, 0, 0]
        m = compare_rgb(b, a)
        expected_mse = 9.0 / 48.0
        self.assertAlmostEqual(m["mse"], expected_mse, places=12)
        self.assertAlmostEqual(m["psnr_db"], 10.0 * math.log10(65025.0 / expected_mse), places=10)
        self.assertAlmostEqual(m["mae"], 3.0 / 48.0, places=12)
        self.assertAlmostEqual(m["pixel_match_percent"], 15.0 / 16.0 * 100.0, places=10)
        self.assertAlmostEqual(m["channel_match_percent"], 47.0 / 48.0 * 100.0, places=10)
        agg = aggregate_metrics([m, compare_rgb(a, a)])
        self.assertAlmostEqual(agg["mae"], m["mae"] / 2.0, places=12)
        self.assertAlmostEqual(agg["psnr_db"], m["psnr_db"] + 10.0 * math.log10(2.0), places=9)
        self.assertEqual(agg["frames"], 2)
        with self.assertRaises(ValueError):
            compare_rgb(np.zeros((3, 3, 3), np.uint8), np.zeros((4, 3, 3), np.uint8))

    def test_gdi_present_to_a_real_but_hidden_win32_window(self) -> None:
        if sys.platform != "win32":
            self.skipTest("Win32 GDI only")
        user32 = ctypes.windll.user32
        user32.CreateWindowExW.restype = ctypes.c_void_p
        user32.CreateWindowExW.argtypes = [ctypes.c_uint, ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        hwnd = user32.CreateWindowExW(0, "STATIC", "AETHER GDI selftest", 0, 900, 900, 96, 64, None, None, None, None)
        self.assertTrue(hwnd)
        try:
            frame = render_3d(make_cube_program(96, 64, 4).frames[0])
            self.assertGreater(gdi_present(hwnd, frame), 0)
            self.assertGreater(gdi_present(hwnd, frame, 0, 0, 128, 96), 0)
            self.assertEqual(gdi_present(0, frame), 0)
            with self.assertRaises(NativeGpuError):
                gdi_present(hwnd, np.zeros((3, 3), dtype=np.uint8))
        finally:
            user32.DestroyWindow(ctypes.c_void_p(hwnd))


class InstructionStreamTests(unittest.TestCase):
    def test_aegp_binary_roundtrip_and_corruption_rejection(self) -> None:
        program = make_cube_program(96, 64, 3)
        raw = encode_program_binary(program)
        self.assertEqual(raw[:4], b"AEGP")
        frames, meta = decode_program_binary(raw)
        self.assertEqual((len(frames), meta["title"]), (3, "AEGP BINARY STREAM"))
        for i in range(3):
            np.testing.assert_array_equal(render_3d(frames[i]), render_3d(program.frames[i]))
            np.testing.assert_allclose(frames[i]["mvp"], program.frames[i]["mvp"], rtol=0, atol=2e-6)
        for broken in (b"not-aegp-file", raw[:20], raw[:len(raw) // 2]):
            with self.assertRaises(ProgramError):
                decode_program_binary(broken)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "stream.aegp"
            path.write_bytes(raw)
            loaded = load_program_any(path)
            self.assertEqual(loaded.task_count, 3)
            np.testing.assert_array_equal(render_3d(loaded.frames[1]), render_3d(program.frames[1]))

    def test_json_stream_loader_and_validation(self) -> None:
        base = make_cube_program(64, 48, 2).frames
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "draws.json"
            path.write_text(json.dumps({"protocol": "aether.gpu-ir/1", "title": "UNIT JSON", "frames": base}), encoding="utf-8")
            loaded = load_program_any(path)
            self.assertEqual((loaded.title, loaded.task_count), ("UNIT JSON", 2))
            np.testing.assert_array_equal(render_3d(loaded.frames[0]), render_3d(base[0]))
            bad = copy.deepcopy(base)
            bad[0]["mesh"]["indices"][0] = 500
            path.write_text(json.dumps({"frames": bad}), encoding="utf-8")
            with self.assertRaises(ProgramError):
                load_program_any(path)
            path.write_text("{broken", encoding="utf-8")
            with self.assertRaises(ProgramError):
                load_program_any(path)

    def test_obj_loader_triangulates_and_renders(self) -> None:
        obj = "\n".join([
            "# unit tetrahedron with per-face normals omitted to test computed fallback",
            "v 0 1 0", "v -0.9 -0.7 0.8", "v 0.9 -0.7 0.8", "v 0 -0.7 -1",
            "vn 0 0 1", "f 1 3 2", "f 1 2 4", "f 2 3 4", "f 3 1 4",
        ])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "unit.obj"
            path.write_text(obj, encoding="utf-8")
            mesh = load_obj_mesh(path)
            self.assertEqual((len(mesh["positions"]) // 3, len(mesh["indices"]) // 3), (4, 4))
            program = load_program_any(path, width=96, height=72, frames=3)
            self.assertEqual((program.task_count, program.title), (3, "OBJ · unit"))
            frame = program.frames[0]
            a = render_3d(frame)
            self.assertGreater(int(np.count_nonzero(a.sum(axis=2))), 100)
            self.assertEqual(compare_rgb(a, render_3d_reference(frame))["max_abs_diff"] <= 1, True)
            wrong = Path(tmp) / "wrong.obj"
            wrong.write_text("v 0 0 0\nf 1 2 99\n", encoding="utf-8")
            with self.assertRaises(ProgramError):
                load_obj_mesh(wrong)
            with self.assertRaises(ProgramError):
                load_program_any(Path(tmp) / "other.xyz")


if __name__ == "__main__":
    unittest.main()
