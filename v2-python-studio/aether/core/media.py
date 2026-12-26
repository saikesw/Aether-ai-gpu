"""Load video, images and deterministic 3D instruction streams into renderable assets."""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image


class MediaError(RuntimeError):
    """A media file could not be decoded."""


VIDEO_EXTENSIONS = {".mp4", ".mov", ".avi", ".mkv", ".webm", ".m4v", ".mpg", ".mpeg", ".wmv"}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".gif"}
MAX_LONG_SIDE = 960


@dataclass
class RenderAsset:
    kind: str                       # image | video | draw
    name: str
    frames: list[np.ndarray] = field(default_factory=list)
    width: int = 0
    height: int = 0
    fps: float = 1.0
    output_fps: float = 1.0
    duration: float = 1.0
    path: str | None = None
    prompt: str = ""
    source_frames: int = 1
    source_width: int = 0
    source_height: int = 0
    source_fps: float = 1.0
    sampled: bool = False
    fingerprint: str = ""
    program: Any = None
    preview_frame: np.ndarray | None = None
    pure_math: bool = False

    @property
    def task_count(self) -> int:
        if self.kind == "draw":
            return len(self.program.frames) if self.program is not None else 0
        return len(self.frames)

    @property
    def is_video(self) -> bool:
        return self.kind == "video"

    @property
    def hero(self) -> np.ndarray | None:
        if self.kind == "draw":
            return self.preview_frame
        return self.frames[0] if self.frames else None

    @property
    def kind_label(self) -> str:
        return {"image": "图片", "video": "视频", "draw": "3D 指令流"}.get(self.kind, self.kind)

    def display_meta(self) -> str:
        if self.kind == "draw":
            p = self.program
            count = len(p.frames) if p is not None else 0
            source = Path(str(p.source)).name if p is not None else ""
            return f"3D 渲染指令流 · {count} 帧 · {self.width} × {self.height} · {source}"
        if self.kind == "image":
            return f"图片 · {self.width} × {self.height} · 单帧"
        text = f"视频 · {self.task_count} 帧 · {self.output_fps:.2f} fps · {self.duration:.2f}s"
        if self.sampled:
            text += " · 已均匀采样"
        return text

    def summary(self) -> dict[str, Any]:
        return {
            "kind": self.kind, "name": self.name, "width": self.width, "height": self.height,
            "fps": self.output_fps, "duration": self.duration, "frames": self.task_count,
            "source_frames": self.source_frames, "sampled": self.sampled, "fingerprint": self.fingerprint,
            "source_width": self.source_width, "source_height": self.source_height,
            "pixel_format": "RGB24" if self.kind == "video" else "RGB24",
        }


def _target_size(width: int, height: int, max_side: int = MAX_LONG_SIDE) -> tuple[int, int]:
    if width <= 0 or height <= 0:
        raise MediaError("媒体尺寸无效")
    scale = min(1.0, float(max_side) / float(max(width, height)))
    nw = max(2, int(round(width * scale)))
    nh = max(2, int(round(height * scale)))
    # Even dimensions make RGB24 rows cleanly aligned for software bitmap delivery.
    nw -= nw % 2
    nh -= nh % 2
    return nw, nh


def _fingerprint(parts: list[str]) -> str:
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()[:20]


def load_image(path: str | Path, *, name: str | None = None, max_side: int = MAX_LONG_SIDE) -> RenderAsset:
    p = Path(path)
    if not p.is_file():
        raise MediaError(f"找不到图片文件：{p.name}")
    try:
        raw = np.fromfile(str(p), dtype=np.uint8)
        decoded = cv2.imdecode(raw, cv2.IMREAD_COLOR)
    except Exception as exc:
        raise MediaError(f"无法读取图片：{p.name}") from exc
    if decoded is None or decoded.size == 0:
        raise MediaError(f"图片格式不受支持或文件已损坏：{p.name}")
    src_h, src_w = decoded.shape[:2]
    rgb = cv2.cvtColor(decoded, cv2.COLOR_BGR2RGB)
    nw, nh = _target_size(src_w, src_h, max_side)
    if (nw, nh) != (src_w, src_h):
        rgb = cv2.resize(rgb, (nw, nh), interpolation=cv2.INTER_AREA)
    frame = np.ascontiguousarray(rgb, dtype=np.uint8)
    stat = p.stat()
    return RenderAsset(
        kind="image", name=(name or p.name), frames=[frame], width=nw, height=nh,
        fps=1.0, output_fps=1.0, duration=1.0, path=str(p.resolve()),
        source_frames=1, source_width=src_w, source_height=src_h, source_fps=1.0,
        fingerprint=_fingerprint([str(p.resolve()), str(stat.st_size), str(stat.st_mtime_ns), "image", str(max_side)]),
    )


def load_video(path: str | Path, *, max_frames: int = 36, name: str | None = None, max_side: int = MAX_LONG_SIDE) -> RenderAsset:
    p = Path(path)
    if not p.is_file():
        raise MediaError(f"找不到视频文件：{p.name}")
    capture = cv2.VideoCapture(str(p))
    if not capture.isOpened():
        raise MediaError(f"无法打开视频：{p.name}。请确认已安装 OpenCV 且编码受支持。")
    try:
        src_w = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        src_h = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        src_fps = float(capture.get(cv2.CAP_PROP_FPS) or 0.0)
        reported = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if src_w <= 0 or src_h <= 0:
            ok, probe = capture.read()
            if not ok or probe is None:
                raise MediaError(f"视频没有可解码的画面：{p.name}")
            src_h, src_w = probe.shape[:2]
            capture.set(cv2.CAP_PROP_POS_FRAMES, 0)
        if not math.isfinite(src_fps) or src_fps <= 0.05:
            src_fps = 24.0
        nw, nh = _target_size(src_w, src_h, max_side)
        cap = max(1, min(120, int(max_frames)))
        if reported > 0:
            total = reported
            if total > cap:
                targets = sorted(set(int(round(v)) for v in np.linspace(0, total - 1, cap)))
                sampled = True
            else:
                targets = list(range(total))
                sampled = False
        else:
            # Some containers omit frame count; decode sequentially with a safety ceiling.
            targets = []
            sampled = False
            total = 0
        target_set = set(targets)
        frames: list[np.ndarray] = []
        index = 0
        max_needed = max(targets) if targets else None
        while True:
            if max_needed is not None and index > max_needed:
                break
            ok, bgr = capture.read()
            if not ok or bgr is None:
                break
            if reported <= 0:
                total += 1
                if len(frames) < cap:
                    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
                    if (nw, nh) != (src_w, src_h):
                        rgb = cv2.resize(rgb, (nw, nh), interpolation=cv2.INTER_AREA)
                    frames.append(np.ascontiguousarray(rgb, dtype=np.uint8))
                else:
                    sampled = True
                    # Unknown length: keep decoding only to report a truthful source frame total.
                    continue
            elif index in target_set:
                rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
                if (nw, nh) != (src_w, src_h):
                    rgb = cv2.resize(rgb, (nw, nh), interpolation=cv2.INTER_AREA)
                frames.append(np.ascontiguousarray(rgb, dtype=np.uint8))
            index += 1
    finally:
        capture.release()
    if not frames:
        raise MediaError(f"视频没有可解码的帧：{p.name}")
    if reported > 0 and len(frames) < len(targets):
        # Some codecs report more frames than are decodable; keep the frames we actually have.
        total = max(len(frames), index)
        sampled = True
    output_fps = src_fps * len(frames) / max(1, total if sampled else len(frames))
    output_fps = max(0.25, min(60.0, output_fps))
    duration = len(frames) / output_fps
    stat = p.stat()
    return RenderAsset(
        kind="video", name=(name or p.name), frames=frames, width=nw, height=nh, fps=src_fps,
        output_fps=output_fps, duration=duration, path=str(p.resolve()), source_frames=int(total),
        source_width=src_w, source_height=src_h, source_fps=src_fps, sampled=sampled,
        fingerprint=_fingerprint([str(p.resolve()), str(stat.st_size), str(stat.st_mtime_ns), "video", str(cap), str(max_side)]),
    )


def load_program_asset(program: Any) -> RenderAsset:
    """Wrap a validated RenderProgram into a renderable asset and rasterize its preview via C."""
    if program is None or not getattr(program, "frames", None):
        raise MediaError("3D 渲染指令流为空")
    from .native_gpu import render_3d
    first = program.frames[0]
    preview = render_3d(first)
    frames_count = len(program.frames)
    fps = float(program.fps) if hasattr(program, "fps") else (6.0 if frames_count > 1 else 1.0)
    return RenderAsset(
        kind="draw", name=program.title, frames=[], width=int(first["width"]), height=int(first["height"]),
        fps=fps, output_fps=fps, duration=frames_count / fps, path=str(program.source), prompt=program.description,
        source_frames=frames_count, source_width=int(first["width"]), source_height=int(first["height"]), source_fps=fps,
        fingerprint=_fingerprint([program.title, str(program.source), str(frames_count), str(first["width"]), str(first["height"]), "gpu-ir-1"]),
        program=program, preview_frame=preview, pure_math=bool(program.pure_math),
    )


def encode_frame(frame: np.ndarray, max_side: int = 512, quality: int = 82) -> str:
    from .ai_client import encode_frame_data_url
    return encode_frame_data_url(frame, max_side=max_side, quality=quality)


def make_contact_sheet(frames: list[np.ndarray], max_tiles: int = 6, tile_width: int = 240) -> np.ndarray:
    """Compose evenly spaced storyboard tiles; used only for the master art-direction call."""
    if not frames:
        raise MediaError("没有可合成的源帧")
    count = min(max_tiles, len(frames))
    indices = [int(round(v)) for v in np.linspace(0, len(frames) - 1, count)]
    src_h, src_w = frames[0].shape[:2]
    tile_h = max(1, int(round(tile_width * src_h / src_w)))
    cols = 3 if count > 1 else 1
    rows = int(math.ceil(count / cols))
    gap = 8
    canvas = np.full((rows * tile_h + (rows - 1) * gap, cols * tile_width + (cols - 1) * gap, 3), 7, dtype=np.uint8)
    for slot, idx in enumerate(indices):
        resized = cv2.resize(frames[idx], (tile_width, tile_h), interpolation=cv2.INTER_AREA)
        r, c = divmod(slot, cols)
        y, x = r * (tile_h + gap), c * (tile_width + gap)
        canvas[y:y + tile_h, x:x + tile_width] = resized
    return canvas


def save_png(frame: np.ndarray, path: str | Path) -> None:
    Image.fromarray(frame).save(path, format="PNG")
