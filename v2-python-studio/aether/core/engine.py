"""Deterministic AI virtual GPU job engine: LLM tool calls + C11 rasterizer + reference checks."""

from __future__ import annotations

import asyncio
import copy
import logging
import threading
import time
import traceback
from collections import deque
from typing import Any

import numpy as np
from PySide6.QtCore import QObject, Signal

from ..config import AppSettings
from .ai_client import AetherModelClient, AIClientError, AIUsage, ModelReply
from .cache import CacheCapacityError, CacheError, FrameStore, directory_usage, new_job_id
from .gpu_ir import RenderProgram, pure_math_allowed
from .media import RenderAsset
from .native_gpu import NativeGpuError, core_version_string, render_3d, yuv444_tile_to_rgb
from .pixel_ops import rgb_to_yuv444_bt709_limited
from .prompts import draw_packet_text, media_packet_text, pure_math_text
from .reference import aggregate_metrics, compare_rgb, render_3d_reference, yuv444_to_rgb_reference
from .schema import (
    COMPUTE_MODES, PROTOCOL, TOOL_DRAW, TOOL_MEDIA, ProtocolError, normalize_tool_call, parse_pure_math_pixels,
)


log = logging.getLogger("aether.engine")
IDLE, RUNNING, PAUSED, COMPLETED, FAILED, CANCELLED = "idle", "running", "paused", "completed", "failed", "cancelled"


def friendly_error(exc: BaseException) -> str:
    if isinstance(exc, (AIClientError, CacheError, NativeGpuError, ProtocolError)):
        return str(exc)
    if isinstance(exc, asyncio.TimeoutError):
        return "AI 推理等待超时，任务已安全停止，请稍后重试"
    return f"渲染任务异常终止（{type(exc).__name__}: {exc}）"


def _unwrap(exc: BaseException) -> BaseException:
    current = exc
    while isinstance(current, BaseExceptionGroup) and current.exceptions:
        current = current.exceptions[0]
    return current


class RenderEngine(QObject):
    snapshotChanged = Signal(dict)
    logged = Signal(str, str, float)
    frameReady = Signal(int, object)
    referenceReady = Signal(int, object, dict)
    completed = Signal(object)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._lock = threading.RLock()
        self._worker: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._main_task: asyncio.Task[Any] | None = None
        self._worker_tasks: list[asyncio.Task[Any]] = []
        self._pause_event = threading.Event()
        self._cancel_event = threading.Event()
        self._shutdown_event = threading.Event()
        self._asset: RenderAsset | None = None
        self._settings: AppSettings | None = None
        self._store: FrameStore | None = None
        self._usage = AIUsage()
        self._token_events: deque[tuple[float, int]] = deque()
        self._start_perf = 0.0
        self._pause_started: float | None = None
        self._paused_total = 0.0
        self._final_elapsed: float | None = None
        self._last_store: FrameStore | None = None
        self._last_manifest: dict[str, Any] | None = None
        self._slots: list[dict[str, Any]] = []
        self._frames_done = 0
        self._total_frames = 0
        self._metrics: list[dict[str, Any]] = []
        self._metrics_summary: dict[str, Any] | None = None
        self._trace: list[dict[str, Any]] = []
        self._snapshot: dict[str, Any] = self._blank_snapshot()

    @property
    def is_active(self) -> bool:
        with self._lock:
            return self._snapshot.get("status") in (RUNNING, PAUSED, "cancelling")

    @property
    def last_store(self) -> FrameStore | None:
        return self._last_store

    def _blank_snapshot(self) -> dict[str, Any]:
        return {
            "status": IDLE, "phase": IDLE, "phase_label": "等待任务", "job_id": "",
            "kind": "", "asset_kind": "", "content_name": "", "frames_done": 0, "total_frames": 0,
            "progress": 0.0, "slots": [], "concurrency": 0,
            "title": "", "subtitle": "", "style": "deterministic", "style_label": "", "palette": [], "interpretation": "",
            "compute_mode": "tool", "native_core": "",
            "cache_mode": "", "cache_location": "", "cache_bytes": 0, "cache_written": 0,
            "cache_limit_bytes": 0, "usage": AIUsage().to_dict(), "tokens_per_sec": 0.0,
            "elapsed": 0.0, "eta": None, "error": "", "current_note": "",
            "metrics_current": None, "metrics_summary": None, "logs": [],
        }

    def get_snapshot(self) -> dict[str, Any]:
        with self._lock:
            snap = copy.deepcopy(self._snapshot)
            now = time.perf_counter()
            terminal = snap.get("status") in (COMPLETED, FAILED, CANCELLED)
            elapsed = (self._final_elapsed if self._final_elapsed is not None else float(snap.get("elapsed") or 0.0)) if terminal else self._active_elapsed(now)
            snap["elapsed"] = elapsed
            snap["tokens_per_sec"] = self._throughput(now, elapsed)
            snap["usage"] = self._usage.to_dict()
            if self._store is not None:
                snap["cache_bytes"] = self._store.used_bytes
                snap["cache_written"] = self._store.written
            if snap["status"] == RUNNING and self._frames_done > 0 and self._total_frames > 0:
                snap["eta"] = elapsed / self._frames_done * max(0, self._total_frames - self._frames_done)
            elif snap["status"] == COMPLETED:
                snap["eta"] = 0.0
            return snap

    def start(self, asset: RenderAsset, settings: AppSettings) -> bool:
        with self._lock:
            if self._snapshot.get("status") in (RUNNING, PAUSED, "cancelling"):
                return False
            if asset.task_count <= 0:
                raise ValueError("没有可渲染的帧")
            mode = settings.compute_mode if settings.compute_mode in COMPUTE_MODES else "tool"
            if mode == "pure_math" and (asset.kind != "draw" or not pure_math_allowed(asset.program)):
                raise ValueError("AI 纯数学推理仅支持内置 8×6 单三角形验证图元；请加载该图元或切换为「AI 解析 + C11 内核执行」")
            if self._last_store is not None and self._last_store.mode == "ram":
                self._last_store.close()
            self._last_store = None
            self._last_manifest = None
            self._asset = asset
            self._settings = settings.copy(compute_mode=mode)
            self._usage = AIUsage()
            self._token_events.clear()
            self._metrics = []
            self._metrics_summary = None
            self._trace = []
            self._start_perf = time.perf_counter()
            self._paused_total = 0.0
            self._pause_started = None
            self._final_elapsed = None
            self._pause_event.clear()
            self._cancel_event.clear()
            self._shutdown_event.clear()
            self._store = None
            self._loop = None
            self._main_task = None
            self._worker_tasks = []
            self._frames_done = 0
            self._total_frames = asset.task_count
            count = max(1, min(100, int(settings.concurrency)))
            self._slots = [{"id": i + 1, "state": "idle", "frame": None, "note": "待命"} for i in range(count)]
            job_id = new_job_id()
            summary = COMPUTE_MODES[mode][0]
            self._snapshot = self._blank_snapshot()
            self._snapshot.update({
                "status": RUNNING, "phase": "preparing", "phase_label": "准备确定性渲染指令",
                "job_id": job_id, "kind": asset.kind, "asset_kind": asset.kind, "content_name": asset.name,
                "title": asset.name, "subtitle": asset.prompt or asset.display_meta(),
                "style": "deterministic", "style_label": summary, "compute_mode": mode,
                "native_core": core_version_string(), "total_frames": self._total_frames,
                "slots": copy.deepcopy(self._slots), "concurrency": count, "cache_mode": settings.cache_mode,
                "cache_location": settings.cache_dir if settings.cache_mode == "disk" else "RAM · 进程内 numpy 帧缓冲",
                "cache_limit_bytes": int(settings.ram_limit_mb) * 1024 * 1024,
            })
            self._worker = threading.Thread(target=self._thread_main, name="AetherRenderEngine", daemon=True)
            self._worker.start()
        self._emit_snapshot()
        return True

    def pause(self) -> None:
        with self._lock:
            if self._snapshot.get("status") != RUNNING:
                return
            self._pause_event.set()
            self._pause_started = time.perf_counter()
            self._snapshot["status"] = PAUSED
            self._snapshot["phase_label"] = "已暂停 · 在途请求将安全收尾"
        self._emit_snapshot()

    def resume(self) -> None:
        with self._lock:
            if self._snapshot.get("status") != PAUSED:
                return
            self._pause_event.clear()
            if self._pause_started is not None:
                self._paused_total += time.perf_counter() - self._pause_started
                self._pause_started = None
            self._snapshot["status"] = RUNNING
            self._snapshot["phase_label"] = "AI 指令解析与 C11 内核并行执行"
        self._emit_snapshot()

    def toggle_pause(self) -> None:
        if self.get_snapshot().get("status") == PAUSED:
            self.resume()
        else:
            self.pause()

    def cancel(self) -> None:
        with self._lock:
            if self._snapshot.get("status") not in (RUNNING, PAUSED):
                return
            self._cancel_event.set()
            self._pause_event.clear()
            self._snapshot["status"] = "cancelling"
            self._snapshot["phase_label"] = "正在取消并回收资源…"
            loop, main_task = self._loop, self._main_task
        self._emit_snapshot()
        if loop is not None and main_task is not None:
            try:
                loop.call_soon_threadsafe(self._abort_async_tasks)
            except RuntimeError:
                pass

    def shutdown(self) -> None:
        self._shutdown_event.set()
        self.cancel()
        worker = self._worker
        if worker is not None and worker.is_alive():
            worker.join(timeout=3.5)

    def _abort_async_tasks(self) -> None:
        for task in list(self._worker_tasks):
            if not task.done():
                task.cancel()
        if self._main_task is not None and not self._main_task.done():
            self._main_task.cancel()

    def _active_elapsed(self, now: float | None = None) -> float:
        if not self._start_perf:
            return 0.0
        now = now or time.perf_counter()
        end = self._pause_started if self._pause_started is not None and self._snapshot.get("status") == PAUSED else now
        return max(0.0, end - self._start_perf - self._paused_total)

    def _throughput(self, now: float, elapsed: float) -> float:
        cutoff = now - 4.0
        while self._token_events and self._token_events[0][0] < cutoff:
            self._token_events.popleft()
        if self._snapshot.get("status") == PAUSED:
            return 0.0
        total = sum(tok for _, tok in self._token_events)
        return total / min(4.0, max(0.45, elapsed)) if total else 0.0

    def _log(self, message: str, level: str = "info") -> None:
        log.info("%s", message)
        now = time.perf_counter()
        with self._lock:
            logs = self._snapshot.setdefault("logs", [])
            logs.append({"message": message, "level": level, "timestamp": now})
            del logs[:-140]
        self.logged.emit(message, level, now)

    def _emit_snapshot(self) -> None:
        self.snapshotChanged.emit(self.get_snapshot())

    def _record_usage(self, usage: AIUsage) -> None:
        with self._lock:
            self._usage.add(usage)
            self._token_events.append((time.perf_counter(), usage.completion_tokens))
        self._emit_snapshot()

    def _set_slot(self, slot_idx: int, state: str, frame: int | None = None, note: str = "") -> None:
        with self._lock:
            self._slots[slot_idx].update({"state": state, "frame": frame, "note": note})
            self._snapshot["slots"] = copy.deepcopy(self._slots)
        self._emit_snapshot()

    def _thread_main(self) -> None:
        try:
            asyncio.run(self._guarded_run())
        except BaseException as exc:  # noqa: BLE001
            log.error("worker crashed: %s\n%s", type(exc).__name__, traceback.format_exc())
            self._fail(exc)
        finally:
            with self._lock:
                self._loop = None
                self._main_task = None
                self._worker_tasks = []

    async def _guarded_run(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._main_task = asyncio.current_task()
        if self._cancel_event.is_set():
            self._mark_cancelled()
            return
        try:
            await self._orchestrate()
        except asyncio.CancelledError:
            self._mark_cancelled()
        except BaseException as exc:  # noqa: BLE001
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                raise
            root = _unwrap(exc)
            if isinstance(root, asyncio.CancelledError) or self._cancel_event.is_set():
                self._mark_cancelled()
            else:
                log.error("render job failed: %s\n%s", root, traceback.format_exc())
                self._fail(root)

    def _fail(self, exc: BaseException) -> None:
        message = friendly_error(_unwrap(exc))
        with self._lock:
            store = self._store
            if self._final_elapsed is None:
                self._final_elapsed = self._active_elapsed()
            self._snapshot.update({"status": FAILED, "phase": FAILED, "phase_label": "任务未完成", "error": message, "elapsed": self._final_elapsed or 0.0})
            self._pause_started = None
            for slot in self._slots:
                if slot["state"] in ("thinking", "rendering"):
                    slot.update({"state": "error", "note": "已中止"})
            self._snapshot["slots"] = copy.deepcopy(self._slots)
        if store is not None:
            store.discard()
        self._log(message, "error")
        self._emit_snapshot()

    def _mark_cancelled(self) -> None:
        with self._lock:
            store = self._store
            if self._snapshot.get("status") in (COMPLETED, FAILED):
                return
            if self._final_elapsed is None:
                self._final_elapsed = self._active_elapsed()
            self._snapshot.update({"status": CANCELLED, "phase": CANCELLED, "phase_label": "已取消 · 已回收本次缓存",
                                   "error": "", "elapsed": self._final_elapsed or 0.0})
            self._pause_started = None
            for slot in self._slots:
                slot.update({"state": "idle", "frame": None, "note": "待命"})
            self._snapshot["slots"] = copy.deepcopy(self._slots)
        if store is not None and not store.finalized:
            store.discard()
        self._log("任务已取消，所有在途 AI 请求已中止，半成品缓存已清理", "warn")
        self._emit_snapshot()

    async def _wait_if_paused(self) -> None:
        while self._pause_event.is_set():
            if self._cancel_event.is_set():
                raise asyncio.CancelledError()
            await asyncio.sleep(0.06)
        if self._cancel_event.is_set():
            raise asyncio.CancelledError()

    def _check_cancel(self) -> None:
        if self._cancel_event.is_set() or self._shutdown_event.is_set():
            raise asyncio.CancelledError()

    async def _orchestrate(self) -> None:
        asset, settings = self._asset, self._settings
        if asset is None or settings is None:
            raise ProtocolError("渲染任务上下文丢失")
        with self._lock:
            job_id = self._snapshot["job_id"]
        predicted = asset.width * asset.height * 3 * asset.task_count * 2
        if settings.cache_mode == "disk":
            _, free = directory_usage(settings.cache_dir)
            if free and free < predicted + 32 * 1024 * 1024:
                raise CacheError(f"硬盘可用空间不足：需要约 {(predicted + 32 * 1024 * 1024) / 1048576:.0f} MB，当前仅 {free / 1048576:.0f} MB。请清理或改用内存缓存。")
        store = FrameStore(mode=settings.cache_mode, job_id=job_id, cache_root=settings.cache_dir, width=asset.width, height=asset.height,
                           total_frames=asset.task_count, ram_limit_bytes=int(settings.ram_limit_mb) * 1024 * 1024, with_reference=True)
        with self._lock:
            self._store = store
            self._snapshot["phase"] = "rendering"
            self._snapshot["phase_label"] = "AI 纯数学推理中" if settings.compute_mode == "pure_math" else "AI 指令解析 + C11 内核并行计算"
        self._log(f"确定性渲染开始 · 模式={COMPUTE_MODES[settings.compute_mode][0]} · 缓存={'RAM' if store.mode == 'ram' else 'DISK(含参考真值)'}", "info")
        self._log(f"原生核心：{core_version_string()}", "info")
        self._emit_snapshot()
        async with AetherModelClient(settings, on_event=lambda level, message: self._log(message, level)) as client:
            if settings.compute_mode == "pure_math":
                await self._run_pure_math(client, store, asset)
            elif asset.kind == "draw":
                await self._run_tool_pool(client, store, asset, kind="draw")
            else:
                await self._run_tool_pool(client, store, asset, kind="media")
            self._check_cancel()
            with self._lock:
                self._snapshot.update({"phase": "finalizing", "phase_label": "读取校验帧缓冲与参考真值"})
            self._emit_snapshot()
            await asyncio.to_thread(self._finalize_job, store)

    async def _run_tool_pool(self, client: AetherModelClient, store: FrameStore, asset: RenderAsset, *, kind: str) -> None:
        with self._lock:
            concurrency = len(self._slots)
        queues: asyncio.Queue[int] = asyncio.Queue()
        for idx in range(asset.task_count):
            queues.put_nowait(idx)
        worker_count = min(concurrency, asset.task_count)
        self._log(f"{'3D Draw Call' if kind == 'draw' else 'YUV444P 媒体帧'}任务 {asset.task_count} 帧 · {worker_count} 路异步 AI 解析", "info")

        async def worker(slot_idx: int) -> None:
            while True:
                await self._wait_if_paused()
                self._check_cancel()
                try:
                    index = queues.get_nowait()
                except asyncio.QueueEmpty:
                    return
                self._set_slot(slot_idx, "thinking", index, f"AI 解析第 {index + 1:02d} 帧渲染指令")
                try:
                    yuv = None
                    if kind == "draw":
                        frame_spec = asset.program.frames[index]
                        user_text = draw_packet_text(frame_spec, index, asset.task_count)
                        expected = {"vertex_count": len(frame_spec["mesh"]["positions"]) // 3, "triangle_count": len(frame_spec["mesh"]["indices"]) // 3,
                                    "light_count": len(frame_spec.get("lights") or []), "gamma_mode": int(frame_spec["gamma_mode"]),
                                    "cull_mode": int(frame_spec["cull_mode"]), "width": int(frame_spec["width"]), "height": int(frame_spec["height"])}
                        task_type = "Draw tool call"
                    else:
                        frame_spec = None
                        yuv = await asyncio.to_thread(rgb_to_yuv444_bt709_limited, asset.frames[index])
                        yy, uu, vv = yuv
                        meta = {"frame_index": index, "total_frames": asset.task_count, "name": asset.name, "width": asset.width, "height": asset.height,
                                "sample_y": " ".join(f"{int(v):02x}" for v in yy[0, :12].tolist()),
                                "sample_u": " ".join(f"{int(v):02x}" for v in uu[0, :12].tolist()),
                                "sample_v": " ".join(f"{int(v):02x}" for v in vv[0, :12].tolist())}
                        user_text = media_packet_text(meta)
                        expected = {"width": asset.width, "height": asset.height}
                        task_type = "YUV tool call"
                    call = None
                    last_protocol_error: Exception | None = None
                    for attempt in range(2):
                        reply = await client.compile_deterministic_tool(user_text=user_text, task_type=task_type)
                        self._check_cancel()
                        await asyncio.to_thread(self._record_usage, reply.usage)
                        try:
                            call = normalize_tool_call(reply.data, kind=kind, frame_index=index, expected=expected)
                            break
                        except ProtocolError as exc:
                            last_protocol_error = exc
                            if attempt == 0:
                                self._log(f"第 {index + 1:02d} 帧工具调用校验失败，重新请求：{exc}", "warn")
                    if call is None:
                        raise ProtocolError(str(last_protocol_error))
                    note = str(reply.data.get("note") or "").strip()[:48]
                    call["note"] = note
                    call["model"] = reply.model
                    self._set_slot(slot_idx, "rendering", index, "C11 内核算像素 · NumPy 参考真值同步校验")
                    if kind == "draw":
                        frame = await asyncio.to_thread(render_3d, frame_spec)
                        ref = await asyncio.to_thread(render_3d_reference, frame_spec)
                        tool_name = "aether_gpu_core!aether_render_3d"
                    else:
                        yy, uu, vv = yuv
                        frame = await asyncio.to_thread(yuv444_tile_to_rgb, yy, uu, vv, asset.width, asset.height)
                        ref = await asyncio.to_thread(yuv444_to_rgb_reference, yy, uu, vv, asset.width, asset.height)
                        tool_name = "aether_gpu_core!aether_yuv444_to_rgb_tile"
                    self._check_cancel()
                    metrics = compare_rgb(frame, ref)
                    call["executed_kernel"] = tool_name
                    await asyncio.to_thread(store.put_frame, index, frame, call)
                    await asyncio.to_thread(store.put_reference, index, ref)
                    message = f"第 {index + 1:02d}/{asset.task_count:02d} 帧 · {note or 'C11 确定性内核已执行'}"
                    self._finish_frame(index, frame, ref, metrics, message, slot_idx, call)
                except asyncio.CancelledError:
                    raise
                except BaseException as exc:
                    if self._cancel_event.is_set():
                        raise asyncio.CancelledError()
                    with self._lock:
                        self._slots[slot_idx].update({"state": "error", "note": "错误 · 已停止"})
                        self._snapshot["slots"] = copy.deepcopy(self._slots)
                    raise exc

        try:
            async with asyncio.TaskGroup() as group:
                for slot_idx in range(worker_count):
                    task = group.create_task(worker(slot_idx), name=f"aether-det-worker-{slot_idx + 1}")
                    with self._lock:
                        self._worker_tasks.append(task)
        finally:
            with self._lock:
                self._worker_tasks = [t for t in self._worker_tasks if not t.done()]

    async def _run_pure_math(self, client: AetherModelClient, store: FrameStore, asset: RenderAsset) -> None:
        frame_spec = asset.program.frames[0]
        width, height = frame_spec["width"], frame_spec["height"]
        self._set_slot(0, "thinking", 0, "AI 纯数学推理：顶点 / 覆盖 / RGB")
        text = pure_math_text(frame_spec, 0)
        last_error: Exception | None = None
        grid = None
        vertices = []
        note = ""
        for attempt in range(2):
            self._check_cancel()
            reply = await client.solve_pure_math(user_text=text, task_type="Pure math raster")
            self._check_cancel()
            await asyncio.to_thread(self._record_usage, reply.usage)
            try:
                call = normalize_tool_call(reply.data, kind="pure_math", frame_index=0, expected={})
                vertices, grid = parse_pure_math_pixels(reply.data, width, height)
                note = str(reply.data.get("note") or "").strip()[:48]
                break
            except ProtocolError as exc:
                last_error = exc
                if attempt == 0:
                    self._log(f"AI 纯数学输出格式不符，重新请求：{exc}", "warn")
        if grid is None:
            raise ProtocolError(str(last_error or "AI 纯数学推理失败"))
        frame = np.asarray(grid, dtype=np.uint8)
        self._set_slot(0, "rendering", 0, "C11 内核计算参考真值并逐像素评分")
        ref = await asyncio.to_thread(render_3d, frame_spec)
        await asyncio.to_thread(store.put_frame, 0, frame, {"tool": "aether.pure_math.triangle", "note": note, "screen_vertices": vertices, "ai_rendered": True})
        await asyncio.to_thread(store.put_reference, 0, ref)
        metrics = compare_rgb(frame, ref)
        psnr = "∞" if metrics["psnr_db"] is None else f"{metrics['psnr_db']:.2f} dB"
        message = f"第 01/01 帧 · AI 纯数学推理完成 · 与参考真值一致率 {metrics['pixel_match_percent']:.1f}% · PSNR {psnr}"
        self._finish_frame(0, frame, ref, metrics, message, 0, {"tool": "aether.pure_math.triangle", "screen_vertices": vertices, "note": note, "ai_rendered": True})

    def _finish_frame(self, index: int, frame: np.ndarray, ref: np.ndarray, metrics: dict[str, Any], message: str, slot_idx: int, trace: dict[str, Any]) -> None:
        with self._lock:
            self._frames_done += 1
            self._metrics.append({"frame_index": index, **metrics})
            self._trace.append({"frame_index": index, **trace})
            summary = aggregate_metrics(self._metrics)
            self._metrics_summary = summary
            done, total = self._frames_done, self._total_frames
            self._snapshot.update({"frames_done": done, "progress": done / max(1, total), "current_note": message,
                                   "metrics_current": dict(metrics), "metrics_summary": summary})
            self._slots[slot_idx].update({"state": "done", "frame": index, "note": "缓存 + 参考对照已写入"})
            self._snapshot["slots"] = copy.deepcopy(self._slots)
        self._log(message, "success")
        self.frameReady.emit(index, frame)
        self.referenceReady.emit(index, ref, dict(metrics))
        self._emit_snapshot()

    def _finalize_job(self, store: FrameStore) -> None:
        asset, settings = self._asset, self._settings
        if asset is None or settings is None:
            raise ProtocolError("渲染任务上下文丢失")
        now = time.perf_counter()
        elapsed = self._active_elapsed(now)
        self._final_elapsed = elapsed
        with self._lock:
            usage = self._usage.to_dict()
            workers = min(len(self._slots), asset.task_count) if asset.kind != "draw" or settings.compute_mode != "pure_math" else 1
            summary = aggregate_metrics(self._metrics)
            stats = {
                "elapsed_seconds": round(elapsed, 3),
                "throughput_tokens_per_second": round(self._usage.completion_tokens / max(0.001, elapsed), 2),
                "worker_limit": len(self._slots), "workers_executed": workers, "ai_requests": self._usage.requests,
                "native_kernel_calls": self._frames_done, "reference_render_calls": self._frames_done,
                "metrics_summary": summary, "native_core": core_version_string(),
            }
            recipe = {"protocol": PROTOCOL, "title": asset.name, "subtitle": asset.prompt or asset.display_meta(),
                      "compute_mode": settings.compute_mode, "compute_mode_label": COMPUTE_MODES[settings.compute_mode][0],
                      "style": "deterministic", "style_label": COMPUTE_MODES[settings.compute_mode][0],
                      "palette": [], "native_core": core_version_string(), "metrics_summary": summary,
                      "frame_metrics": [dict(m) for m in self._metrics], "tool_trace": [dict(t) for t in self._trace]}
        manifest = store.finalize(asset=asset, recipe=recipe, usage=usage, stats=stats)
        with self._lock:
            self._last_store = store
            self._last_manifest = manifest
            self._snapshot.update({"status": COMPLETED, "phase": COMPLETED, "phase_label": "缓存与参考校验已封存 · 可零 AI 回放",
                                   "frames_done": store.total_frames, "progress": 1.0, "eta": 0.0, "elapsed": elapsed,
                                   "usage": usage, "metrics_summary": summary, "cache_bytes": store.used_bytes, "cache_written": store.written})
            self._pause_started = None
        ms = summary
        psnr = "∞" if ms.get("psnr_db") is None else f"{ms['psnr_db']:.2f} dB"
        self._log(f"缓存封存并校验通过 · {store.total_frames} 帧 · {store.used_bytes / 1048576:.2f} MB · 耗时 {elapsed:.1f}s · 平均 PSNR {psnr} · MAE {ms.get('mae', 0):.6f}", "success")
        self._emit_snapshot()
        self.completed.emit({"store": store, "manifest": manifest})
