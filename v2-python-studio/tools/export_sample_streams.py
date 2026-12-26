"""Generate real external 3D streams used by the UI and tests (OBJ / GPU JSON / AEGP binary)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from aether.core.gpu_ir import encode_program_binary, make_cube_program, make_octahedron_program, validate_frame


OUT = ROOT / "assets" / "sample_3d"
OUT.mkdir(parents=True, exist_ok=True)

obj_lines = [
    "# AETHER deterministic sample: indexed tetrahedron with explicit vertex normals",
    "o aether_tetrahedron",
    "v 0.0 1.25 0.0", "v -1.0 -0.75 0.9", "v 1.0 -0.75 0.9", "v 0.0 -0.75 -1.05",
    "vn 0.0 0.4 1.0", "vn -0.7 -0.4 0.5", "vn 0.7 -0.4 0.5", "vn 0.0 -0.4 -1.0",
    "f 1//1 3//3 2//1", "f 1//2 2//2 4//2", "f 2//3 3//3 4//3", "f 3//1 1//1 4//4",
]
(OUT / "sample_tetrahedron.obj").write_text("\n".join(obj_lines) + "\n", encoding="utf-8")

octa = make_octahedron_program(160, 120, 4)
(OUT / "octahedron_draw_calls.json").write_text(
    json.dumps({"protocol": "aether.gpu-ir/1", "title": "OCTAHEDRON · 4-frame Draw Call JSON", "frames": octa.frames}, ensure_ascii=False, indent=1),
    encoding="utf-8",
)

cube = make_cube_program(320, 240, 12)
(OUT / "rotating_cube.aegp").write_bytes(encode_program_binary(cube))
print("OBJ", (OUT / "sample_tetrahedron.obj").stat().st_size)
print("JSON", (OUT / "octahedron_draw_calls.json").stat().st_size)
print("AEGP", (OUT / "rotating_cube.aegp").stat().st_size)
