from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from aether.core.cache import (
    CacheCapacityError, CacheError, FrameStore, delete_disk_cache, list_disk_caches,
    open_disk_cache, directory_usage,
)
from aether.core.media import RenderAsset


def _asset(frames: int = 3, w: int = 40, h: int = 24, fps: float = 5.0) -> RenderAsset:
    return RenderAsset(kind="video" if frames > 1 else "image", name="unit.mp4", frames=[], width=w, height=h,
                       fps=fps, output_fps=fps, duration=frames / fps, source_frames=frames, source_width=w,
                       source_height=h, source_fps=fps, path="unit.mp4", fingerprint="unit")


def _frame(i: int, h: int = 24, w: int = 40) -> np.ndarray:
    arr = np.zeros((h, w, 3), dtype=np.uint8)
    arr[..., 0] = (i * 53) % 256
    arr[..., 1] = np.arange(w, dtype=np.uint8)[None, :]
    arr[..., 2] = np.arange(h, dtype=np.uint8)[:, None]
    return arr


class CacheTests(unittest.TestCase):
    def test_ram_store_roundtrip_limit_and_readonly(self) -> None:
        store = FrameStore("ram", "job", Path("unused"), 40, 24, 3, ram_limit_bytes=40 * 24 * 3 * 3)
        for i in range(3):
            store.put_frame(i, _frame(i), {"note": f"n{i}"})
        self.assertTrue(store.complete)
        self.assertEqual(store.used_bytes, 40 * 24 * 3 * 3)
        frame = store.get_frame(1)
        self.assertFalse(frame.flags.writeable)
        np.testing.assert_array_equal(frame, _frame(1))
        self.assertEqual(store.meta[2]["note"], "n2")
        with self.assertRaises(CacheCapacityError):
            FrameStore("ram", "big", Path("unused"), 960, 590, 2, ram_limit_bytes=1024)
        with self.assertRaises(CacheError):
            store.put_frame(0, np.zeros((24, 40), np.uint8))
        with self.assertRaises(CacheError):
            store.put_frame(1, _frame(1).astype(np.float32))

    def test_disk_store_finalize_reopen_playback_copy_and_delete(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = FrameStore("disk", "job-a", root, 40, 24, 3)
            for i in range(3):
                store.put_frame(i, _frame(i), {"note": f"n{i}"})
            self.assertTrue(store.complete)
            # Incomplete caches must stay invisible to the library.
            self.assertEqual(list_disk_caches(root), [])
            manifest = store.finalize(asset=_asset(), recipe={"protocol": "aether.gpu-ir/1", "title": "UNIT", "compute_mode": "tool"},
                                      usage={"requests": 4}, stats={"elapsed_seconds": 1.2})
            self.assertEqual(manifest["status"], "complete")
            self.assertTrue((store.dir / "manifest.json").is_file())
            entries = list_disk_caches(root)
            self.assertEqual(len(entries), 1)
            reopened = open_disk_cache(entries[0])
            for i in range(3):
                np.testing.assert_array_equal(reopened.get_frame(i), _frame(i))
            self.assertEqual(reopened.meta[1]["note"], "n1")
            self.assertEqual(manifest["frames"][1]["metadata"]["note"], "n1")
            self.assertEqual(reopened.total_frames, 3)
            # Returned disk frames are independent contiguous copies.
            got = reopened.get_frame(0)
            got[0, 0, 0] = 255
            self.assertNotEqual(int(reopened.get_frame(0)[0, 0, 0]), 255)
            self.assertEqual(reopened.used_bytes, sum((reopened.dir / f"frame_{i:04d}.npy").stat().st_size for i in range(3)))
            delete_disk_cache(entries[0], root)
            self.assertEqual(list_disk_caches(root), [])
            self.assertFalse((root / "job-a").exists())

    def test_discard_and_delete_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = FrameStore("disk", "partial", root, 40, 24, 2)
            store.put_frame(0, _frame(0))
            self.assertTrue((root / "partial").exists())
            # Failed jobs expose no valid manifest and discard removes the directory.
            store.discard()
            self.assertFalse((root / "partial").exists())
            outside = root.parent / "outside-cache-guard"
            outside.mkdir(exist_ok=True)
            try:
                with self.assertRaises(CacheError):
                    delete_disk_cache({"_dir": str(outside)}, root)
                self.assertTrue(outside.exists())
            finally:
                outside.rmdir()

    def test_disk_manifest_missing_frame_is_not_listed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bad = root / "bad"
            bad.mkdir()
            (bad / "manifest.json").write_text(json.dumps({"status": "complete", "frames": []}), encoding="utf-8")
            self.assertEqual(len(list_disk_caches(root)), 1)
            data = json.loads((bad / "manifest.json").read_text(encoding="utf-8"))
            data["status"] = "writing"
            (bad / "manifest.json").write_text(json.dumps(data), encoding="utf-8")
            self.assertEqual(list_disk_caches(root), [])
            used, free = directory_usage(root)
            self.assertGreater(used, 0)
            self.assertGreater(free, 0)

    def test_reference_frames_are_persisted_and_budgeted(self) -> None:
        frame_bytes = 40 * 24 * 3
        with self.assertRaises(CacheCapacityError):
            FrameStore("ram", "pair", Path("unused"), 40, 24, 3, ram_limit_bytes=frame_bytes * 5, with_reference=True)
        ram = FrameStore("ram", "pair", Path("unused"), 40, 24, 2, ram_limit_bytes=frame_bytes * 4, with_reference=True)
        for i in range(2):
            ram.put_frame(i, _frame(i))
            ram.put_reference(i, _frame(i + 1))
        self.assertTrue(ram.complete)
        self.assertEqual(ram.used_bytes, frame_bytes * 4)
        self.assertFalse(ram.get_reference(0).flags.writeable)
        np.testing.assert_array_equal(ram.get_reference(1), _frame(2))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = FrameStore("disk", "paired", root, 40, 24, 2, with_reference=True)
            for i in range(2):
                store.put_frame(i, _frame(i), {"note": f"pair{i}"})
            self.assertFalse(store.complete)
            for i in range(2):
                store.put_reference(i, _frame(i + 2))
            self.assertTrue(store.complete)
            manifest = store.finalize(asset=_asset(2, 40, 24), recipe={"protocol": "aether.gpu-ir/1", "compute_mode": "tool"}, usage={}, stats={})
            self.assertTrue(manifest["storage"]["reference_stored"])
            self.assertTrue((store.dir / "reference_0000.npy").is_file())
            reopened = open_disk_cache(list_disk_caches(root)[0])
            self.assertTrue(reopened.with_reference)
            self.assertEqual(reopened.written_refs, 2)
            for i in range(2):
                np.testing.assert_array_equal(reopened.get_frame(i), _frame(i))
                np.testing.assert_array_equal(reopened.get_reference(i), _frame(i + 2))
            self.assertEqual(reopened.used_bytes, sum((reopened.dir / name).stat().st_size for name in
                                                      ["frame_0000.npy", "frame_0001.npy", "reference_0000.npy", "reference_0001.npy"]))
            reopened.close()


if __name__ == "__main__":
    unittest.main()
