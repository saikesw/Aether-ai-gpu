"""Bit-exact local frame caches: RAM arrays or persisted .npy frames with manifests."""

from __future__ import annotations

import json
import os
import secrets
import shutil
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

import numpy as np

from .media import RenderAsset


class CacheError(RuntimeError):
    """The cache could not be created, written, or read."""


class CacheCapacityError(CacheError):
    """Writing would exceed the configured RAM safety budget."""


def new_job_id() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(2)


def _atomic_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


@dataclass
class FrameStore:
    mode: str                       # ram | disk
    job_id: str
    cache_root: Path
    width: int
    height: int
    total_frames: int
    ram_limit_bytes: int = 512 * 1024 * 1024
    manifest: dict[str, Any] = field(default_factory=dict)
    frames: list[np.ndarray | None] = field(default_factory=list)
    references: list[np.ndarray | None] = field(default_factory=list)
    meta: list[dict[str, Any] | None] = field(default_factory=list)
    _lock: threading.RLock = field(default_factory=threading.RLock, repr=False)
    used_bytes: int = 0
    written: int = 0
    written_refs: int = 0
    finalized: bool = False
    with_reference: bool = False

    def __post_init__(self) -> None:
        self.mode = self.mode.lower()
        if self.mode not in ("ram", "disk"):
            raise CacheError(f"不支持的缓存介质：{self.mode}")
        if self.width <= 0 or self.height <= 0 or self.total_frames <= 0:
            raise CacheError("缓存尺寸或帧数无效")
        self.cache_root = Path(self.cache_root).expanduser().resolve()
        predicted = self.width * self.height * 3 * self.total_frames * (2 if self.with_reference else 1)
        if self.mode == "ram":
            if predicted > self.ram_limit_bytes:
                raise CacheCapacityError(
                    f"内存缓存需要 {predicted / 1048576:.1f} MB，超过安全上限 {self.ram_limit_bytes / 1048576:.0f} MB；"
                    "请切换为硬盘缓存或在设置中提高 RAM 上限。"
                )
            self.frames = [None] * self.total_frames
            self.references = [None] * self.total_frames
            self.meta = [None] * self.total_frames
        else:
            self.dir = self.cache_root / self.job_id
            try:
                self.dir.mkdir(parents=True, exist_ok=False)
            except OSError as exc:
                raise CacheError(f"无法创建硬盘缓存目录：{exc}") from exc
            self.frames = []
        self.manifest = {
            "schema": "aether.frame-cache/1",
            "id": self.job_id,
            "status": "writing",
            "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "storage": {
                "mode": self.mode,
                "root": str(self.dir) if self.mode == "disk" else "RAM",
                "index_format": "frame_%04d.npy + reference_%04d.npy" if self.mode == "disk" else "numpy.ndarray in memory",
                "dtype": "uint8",
                "channels": "RGB",
                "reference_stored": bool(self.with_reference),
            },
            "frames": [],
        }

    @property
    def frame_shape(self) -> tuple[int, int, int]:
        return (self.height, self.width, 3)

    def _validate(self, frame: np.ndarray) -> np.ndarray:
        arr = np.asarray(frame)
        if arr.dtype != np.uint8:
            raise CacheError(f"缓存仅接受 uint8 帧，收到 {arr.dtype}")
        if arr.shape != self.frame_shape:
            raise CacheError(f"帧尺寸不匹配：期望 {self.frame_shape}，收到 {arr.shape}")
        return np.ascontiguousarray(arr)

    def put_frame(self, index: int, frame: np.ndarray, meta: dict[str, Any] | None = None) -> None:
        if not 0 <= index < self.total_frames:
            raise CacheError("帧索引越界")
        arr = self._validate(frame)
        with self._lock:
            if self.finalized:
                raise CacheError("缓存已封存，不能继续写入")
            if self.mode == "ram":
                if self.frames[index] is not None:
                    self.used_bytes -= int(self.frames[index].nbytes)
                else:
                    self.written += 1
                buf = arr.copy()
                buf.setflags(write=False)
                self.frames[index] = buf
                self.used_bytes += int(buf.nbytes)
                if self.used_bytes > self.ram_limit_bytes:
                    raise CacheCapacityError("写入时超过内存缓存安全上限")
                self.meta[index] = meta
            else:
                target = self.dir / f"frame_{index:04d}.npy"
                tmp = self.dir / f".frame_{index:04d}.{threading.get_ident()}.tmp"
                try:
                    with open(tmp, "wb") as handle:
                        np.save(handle, arr, allow_pickle=False)
                        handle.flush()
                        os.fsync(handle.fileno())
                    old_size = target.stat().st_size if target.exists() else 0
                    os.replace(tmp, target)
                except OSError as exc:
                    try:
                        tmp.unlink(missing_ok=True)
                    except OSError:
                        pass
                    raise CacheError(f"写入硬盘帧缓存失败：{exc}") from exc
                self.used_bytes += target.stat().st_size - old_size
                if old_size == 0:
                    self.written += 1
                if index < len(self.meta):
                    self.meta[index] = meta
                else:
                    while len(self.meta) < self.total_frames:
                        self.meta.append(None)
                    self.meta[index] = meta

    def get_frame(self, index: int) -> np.ndarray:
        if not 0 <= index < self.total_frames:
            raise CacheError("帧索引越界")
        with self._lock:
            if self.mode == "ram":
                arr = self.frames[index]
                if arr is None:
                    raise CacheError(f"RAM 缓存中第 {index} 帧尚未生成")
                return arr
            path = self.dir / f"frame_{index:04d}.npy"
            if not path.is_file():
                raise CacheError(f"硬盘缓存第 {index} 帧缺失")
            try:
                arr = np.load(path, mmap_mode="r", allow_pickle=False)
            except (OSError, ValueError) as exc:
                raise CacheError(f"硬盘缓存第 {index} 帧损坏") from exc
            if arr.dtype != np.uint8 or tuple(arr.shape) != self.frame_shape:
                raise CacheError(f"硬盘缓存第 {index} 帧格式不匹配")
            # Return an independent writable copy: releasing the memmap also releases the
            # Windows file handle so a completed cache can be deleted without locks.
            return np.array(arr, dtype=np.uint8, copy=True, order="C")

    def put_reference(self, index: int, frame: np.ndarray) -> None:
        """Store the independent reference truth for one frame (same codec as AI output)."""
        if not 0 <= index < self.total_frames:
            raise CacheError("参考帧索引越界")
        arr = self._validate(frame)
        with self._lock:
            if self.finalized:
                raise CacheError("缓存已封存，不能继续写入")
            if self.mode == "ram":
                if self.references[index] is not None:
                    self.used_bytes -= int(self.references[index].nbytes)
                else:
                    self.written_refs += 1
                buf = arr.copy()
                buf.setflags(write=False)
                self.references[index] = buf
                self.used_bytes += int(buf.nbytes)
                if self.used_bytes > self.ram_limit_bytes:
                    raise CacheCapacityError("写入参考帧时超过内存缓存安全上限")
                return
            target = self.dir / f"reference_{index:04d}.npy"
            tmp = self.dir / f".reference_{index:04d}.{threading.get_ident()}.tmp"
            try:
                with open(tmp, "wb") as handle:
                    np.save(handle, arr, allow_pickle=False)
                    handle.flush()
                    os.fsync(handle.fileno())
                old_size = target.stat().st_size if target.exists() else 0
                os.replace(tmp, target)
            except OSError as exc:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
                raise CacheError(f"写入硬盘参考帧失败：{exc}") from exc
            if old_size == 0:
                self.written_refs += 1
            self.used_bytes += target.stat().st_size - old_size

    def get_reference(self, index: int) -> np.ndarray:
        if not 0 <= index < self.total_frames:
            raise CacheError("参考帧索引越界")
        with self._lock:
            if self.mode == "ram":
                arr = self.references[index] if index < len(self.references) else None
                if arr is None:
                    raise CacheError(f"RAM 缓存中没有第 {index} 帧参考真值")
                return arr
            path = self.dir / f"reference_{index:04d}.npy"
            if not path.is_file():
                raise CacheError(f"硬盘缓存缺少第 {index} 帧参考真值")
            arr = np.load(path, mmap_mode="r", allow_pickle=False)
            if arr.dtype != np.uint8 or tuple(arr.shape) != self.frame_shape:
                raise CacheError("参考帧格式不匹配")
            return np.array(arr, dtype=np.uint8, copy=True, order="C")

    @property
    def complete(self) -> bool:
        refs_ok = (not self.with_reference) or self.written_refs == self.total_frames
        return self.written == self.total_frames and refs_ok and self.used_bytes > 0

    def finalize(self, *, asset: RenderAsset, recipe: dict[str, Any], usage: dict[str, Any], stats: dict[str, Any]) -> dict[str, Any]:
        if not self.complete:
            raise CacheError(f"缓存尚未完整：{self.written}/{self.total_frames}")
        with self._lock:
            if self.mode == "disk":
                # A byte-exact verification pass ensures playback never reads a partial cache.
                for i in range(self.total_frames):
                    arr = np.load(self.dir / f"frame_{i:04d}.npy", mmap_mode="r", allow_pickle=False)
                    if arr.shape != self.frame_shape or arr.dtype != np.uint8:
                        raise CacheError(f"缓存校验失败：第 {i} 帧")
                # Force each file to be readable before publishing completion.
                for i in range(self.total_frames):
                    self.get_frame(i)
                    if self.with_reference:
                        self.get_reference(i)
            self.finalized = True
            manifest = dict(self.manifest)
            manifest.update({
                "status": "complete",
                "completed_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                "asset": asset.summary(),
                "look": recipe,
                "frames": [
                    {
                        "index": i,
                        "file": f"frame_{i:04d}.npy" if self.mode == "disk" else f"ram://{self.job_id}/frame/{i}",
                        "reference_file": (f"reference_{i:04d}.npy" if self.mode == "disk" else f"ram://{self.job_id}/reference/{i}") if self.with_reference else None,
                        "metadata": self.meta[i] if i < len(self.meta) else None,
                    }
                    for i in range(self.total_frames)
                ],
                "usage": usage,
                "stats": stats,
                "cache_bytes": self.used_bytes,
            })
            self.manifest = manifest
            if self.mode == "disk":
                _atomic_json(self.dir / "manifest.json", manifest)
            return manifest

    def discard(self) -> None:
        with self._lock:
            if self.finalized:
                return
            if self.mode == "ram":
                self.frames = [None] * self.total_frames
                self.references = [None] * self.total_frames
                self.used_bytes = 0
                self.written = 0
                self.written_refs = 0
            elif hasattr(self, "dir") and self.dir.exists():
                shutil.rmtree(self.dir, ignore_errors=True)
                self.used_bytes = 0
                self.written = 0
                self.written_refs = 0

    def close(self) -> None:
        """Release resident RAM when a cache is replaced."""
        if self.mode == "ram":
            with self._lock:
                self.frames = [None] * self.total_frames
                self.references = [None] * self.total_frames
                self.used_bytes = 0


def list_disk_caches(cache_root: str | Path) -> list[dict[str, Any]]:
    """Scan completed disk manifests, newest first."""
    root = Path(cache_root).expanduser().resolve()
    entries: list[dict[str, Any]] = []
    if not root.is_dir():
        return entries
    for child in root.iterdir():
        manifest = child / "manifest.json"
        if not child.is_dir() or not manifest.is_file():
            continue
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
            if data.get("status") == "complete" and isinstance(data.get("frames"), list):
                data["_dir"] = str(child)
                entries.append(data)
        except (OSError, ValueError):
            continue
    entries.sort(key=lambda item: str(item.get("created_at", "")), reverse=True)
    return entries


def open_disk_cache(entry: dict[str, Any]) -> FrameStore:
    """Rehydrate a completed disk cache for zero-AI playback after app restart."""
    directory = Path(entry["_dir"])
    asset_info = entry.get("asset") or {}
    store = object.__new__(FrameStore)
    store.mode = "disk"
    store.job_id = str(entry.get("id") or directory.name)
    store.cache_root = directory.parent
    store.dir = directory
    store.width = int(asset_info.get("width") or 0)
    store.height = int(asset_info.get("height") or 0)
    store.total_frames = len(entry.get("frames") or [])
    store.ram_limit_bytes = 0
    store.frames = []
    store.references = []
    store.written_refs = store.total_frames if entry.get("storage", {}).get("reference_stored") else 0
    store.with_reference = bool(entry.get("storage", {}).get("reference_stored"))
    store._lock = threading.RLock()
    store.manifest = dict(entry)
    store.manifest.pop("_dir", None)
    store.meta = [f.get("metadata") for f in entry.get("frames", [])]
    try:
        names = [f"frame_{i:04d}.npy" for i in range(store.total_frames)]
        if store.with_reference:
            names += [f"reference_{i:04d}.npy" for i in range(store.total_frames)]
        store.used_bytes = sum((directory / name).stat().st_size for name in names)
    except OSError as exc:
        raise CacheError("缓存文件不完整，无法打开") from exc
    store.written = store.total_frames
    store.finalized = True
    return store


def delete_disk_cache(entry: dict[str, Any], cache_root: str | Path) -> None:
    """Delete one completed cache directory only if it lives beneath the configured cache root."""
    root = Path(cache_root).expanduser().resolve()
    target = Path(entry["_dir"]).resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise CacheError("拒绝删除缓存根目录之外的路径") from exc
    if target == root or not target.is_dir():
        return
    shutil.rmtree(target)


def directory_usage(path: str | Path) -> tuple[int, int]:
    """Return (used bytes, free bytes) for the volume holding path."""
    target = Path(path).expanduser()
    while not target.exists():
        if target.parent == target:
            break
        target = target.parent
    try:
        usage = shutil.disk_usage(target)
        return usage.used, usage.free
    except OSError:
        return 0, 0
