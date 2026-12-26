"""Real-API v2 acceptance: deterministic Draw Calls, faithful media and pure-math scoring.

Requires a configured gateway in .env / DPAPI settings. Never prints or persists the API key.
Frames and manifests are produced by the production RenderEngine and stored in data/cache.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PIL import Image
from PySide6.QtCore import QCoreApplication

from aether import __version__
from aether.config import ROOT as APP_ROOT, load_settings
from aether.core.engine import RenderEngine
from aether.core.gpu_ir import make_cube_program, make_pure_math_program
from aether.core.media import load_image, load_program_asset, load_video
from aether.core.native_gpu import core_version_string
from aether.core.reference import aggregate_metrics, compare_rgb


APP = QCoreApplication.instance() or QCoreApplication([])
DOCS = APP_ROOT / "docs" / "acceptance"
DOCS.mkdir(parents=True, exist_ok=True)


def wait_terminal(engine: RenderEngine, timeout: float = 240.0) -> dict:
    end = time.time() + timeout
    while time.time() < end:
        APP.processEvents()
        snap = engine.get_snapshot()
        if snap["status"] in ("completed", "failed", "cancelled"):
            if engine._worker is not None:
                engine._worker.join(4.0)
            APP.processEvents()
            return engine.get_snapshot()
        time.sleep(0.025)
    engine.cancel()
    raise TimeoutError("real acceptance job exceeded timeout")


def run_job(name: str, asset, settings, source_frames: list[np.ndarray] | None = None) -> dict:
    engine = RenderEngine()
    engine.start(asset, settings)
    snap = wait_terminal(engine)
    if snap["status"] != "completed":
        raise RuntimeError(f"{name}: {snap['status']} {snap.get('error')}")
    manifest = engine._last_manifest or {}
    store = engine.last_store
    assert store is not None and manifest.get("status") == "complete"
    info = {
        "name": name, "status": snap["status"], "title": snap["title"], "compute_mode": snap["compute_mode"],
        "asset_kind": snap["asset_kind"], "frames": store.total_frames, "width": asset.width, "height": asset.height,
        "cache_mode": store.mode, "cache_dir": store.dir.name if store.mode == "disk" else None,
        "cache_bytes": store.used_bytes, "cache_written": store.written, "reference_written": store.written_refs,
        "elapsed_seconds": round(float(snap["elapsed"]), 3), "usage": snap["usage"],
        "tokens_per_second": round(float(snap.get("tokens_per_sec") or 0.0), 3),
        "metrics_summary": manifest["stats"]["metrics_summary"],
        "frame_metrics": manifest["look"].get("frame_metrics", []),
        "workers_executed": manifest["stats"].get("workers_executed"),
        "worker_limit": manifest["stats"].get("worker_limit"),
        "native_core": core_version_string(),
        "recipe_protocol": manifest["look"].get("protocol"),
        "notes": [str(t.get("note") or "") for t in manifest["look"].get("tool_trace", [])],
        "trace_tools": [str(t.get("tool") or "") for t in manifest["look"].get("tool_trace", [])],
    }
    if source_frames is not None:
        roundtrips = [compare_rgb(store.get_frame(i), source_frames[i]) for i in range(store.total_frames)]
        # aggregate_metrics over MSE yields a power PSNR; exact frames are represented by None.
        info["original_rgb_roundtrip"] = aggregate_metrics(roundtrips)
        info["original_rgb_roundtrip"]["max_abs_diff"] = max(x["max_abs_diff"] for x in roundtrips)
    output = store.get_frame(0)
    reference = store.get_reference(0)
    Image.fromarray(output).save(DOCS / f"{name}_frame00_output.png")
    Image.fromarray(reference).save(DOCS / f"{name}_frame00_reference.png")
    if store.total_frames > 1:
        mid = min(store.total_frames - 1, store.total_frames // 2)
        mid_out = store.get_frame(mid)
        Image.fromarray(mid_out).save(DOCS / f"{name}_frame{mid:02d}_output.png")
    if asset.kind == "video":
        Image.fromarray(source_frames[0]).save(DOCS / f"{name}_frame00_source.png")
    print(f"[{name}] completed frames={store.total_frames} elapsed={info['elapsed_seconds']}s bytes={store.used_bytes} "
          f"metrics={json.dumps(info['metrics_summary'], ensure_ascii=False)}", flush=True)
    return info


def main() -> int:
    settings = load_settings()
    if not settings.api_key:
        print("No API key configured; acceptance needs real gateway access", file=sys.stderr)
        return 2
    results = {"version": __version__, "native_core": core_version_string(), "model": settings.model,
               "concurrency_setting": settings.concurrency, "jobs": []}
    disk = settings.copy(cache_mode="disk", concurrency=5, compute_mode="tool")
    jobs = [
        ("v2-3d-cube", load_program_asset(make_cube_program(320, 240, 12)), None, disk),
        ("v2-fidelity-image", load_image(ROOT / "assets" / "samples" / "lakeshore_dusk.jpg"), None, disk.copy(concurrency=1)),
        ("v2-fidelity-video", load_video(ROOT / "assets" / "samples" / "lakeshore_breathing.mp4", max_frames=16), None, disk.copy(concurrency=5)),
        ("v2-pure-math", load_program_asset(make_pure_math_program()), None, disk.copy(concurrency=1, compute_mode="pure_math")),
    ]
    # The two media jobs also measure the honest round-trip against the original decoded RGB.
    jobs[1] = (jobs[1][0], jobs[1][1], jobs[1][1].frames, jobs[1][3])
    jobs[2] = (jobs[2][0], jobs[2][1], jobs[2][1].frames, jobs[2][3])
    for name, asset, originals, job_settings in jobs:
        result = run_job(name, asset, job_settings, originals)
        results["jobs"].append(result)
        (DOCS / "v2_acceptance.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print("WROTE", DOCS / "v2_acceptance.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
