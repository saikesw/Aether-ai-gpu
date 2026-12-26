"""Async OpenAI-compatible client for the real AETHER model gateway."""

from __future__ import annotations

import asyncio
import base64
import io
import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

import httpx
from PIL import Image

from ..config import AppSettings, DEFAULT_BASE_URL, DEFAULT_MODEL
from .prompts import PURE_MATH_SYSTEM, TOOL_SYSTEM


class AIClientError(RuntimeError):
    """A human-readable API failure with the API key always scrubbed."""

    def __init__(self, message: str, *, status: int | None = None, retryable: bool = False):
        super().__init__(message)
        self.status = status
        self.retryable = retryable


@dataclass
class AIUsage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    reasoning_tokens: int = 0
    total_tokens: int = 0
    cost_cny: float = 0.0
    requests: int = 0

    def add(self, other: "AIUsage") -> None:
        self.prompt_tokens += other.prompt_tokens
        self.completion_tokens += other.completion_tokens
        self.reasoning_tokens += other.reasoning_tokens
        self.total_tokens += other.total_tokens
        self.cost_cny += other.cost_cny
        self.requests += other.requests

    def to_dict(self) -> dict[str, Any]:
        return {
            "prompt_tokens": self.prompt_tokens, "completion_tokens": self.completion_tokens,
            "reasoning_tokens": self.reasoning_tokens, "total_tokens": self.total_tokens,
            "cost_cny": round(self.cost_cny, 6), "requests": self.requests,
        }


@dataclass
class ModelReply:
    data: dict[str, Any]
    usage: AIUsage = field(default_factory=AIUsage)
    latency: float = 0.0
    model: str = ""


ImageEncoder = Callable[[Any], str]


def encode_frame_data_url(frame: Any, max_side: int = 512, quality: int = 82) -> str:
    """Encode an RGB numpy frame as a compact JPEG data URL for vision input."""
    image = Image.fromarray(frame)
    image.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=quality, optimize=True)
    return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def _extract_json(text: str) -> dict[str, Any]:
    if not isinstance(text, str) or not text.strip():
        raise AIClientError("模型返回了空内容", retryable=True)
    cleaned = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", cleaned, flags=re.DOTALL | re.IGNORECASE)
    if fence:
        cleaned = fence.group(1).strip()
    try:
        value = json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start < 0 or end <= start:
            raise AIClientError("模型没有返回可解析的 JSON 渲染程序", retryable=True)
        fragment = cleaned[start:end + 1]
        try:
            value = json.loads(fragment)
        except json.JSONDecodeError as exc:
            raise AIClientError("模型输出的 JSON 渲染程序格式无效", retryable=True) from exc
    if not isinstance(value, dict):
        raise AIClientError("模型返回的渲染程序不是 JSON 对象", retryable=True)
    return value


class AetherModelClient:
    """One instance per render job; opening it creates the async connection pool."""

    def __init__(self, settings: AppSettings, on_event: Callable[[str, str], None] | None = None):
        self.settings = settings
        self._client: httpx.AsyncClient | None = None
        self._on_event = on_event

    def _scrub(self, value: str) -> str:
        key = self.settings.api_key
        if key:
            value = value.replace(key, "[REDACTED]")
        return value[:420]

    async def __aenter__(self) -> "AetherModelClient":
        timeout = httpx.Timeout(
            connect=15.0, read=float(self.settings.request_timeout), write=30.0, pool=float(self.settings.request_timeout)
        )
        concurrency = max(1, min(100, int(self.settings.concurrency)))
        limits = httpx.Limits(max_connections=max(10, concurrency + 2), max_keepalive_connections=min(24, concurrency))
        self._client = httpx.AsyncClient(timeout=timeout, limits=limits, trust_env=bool(self.settings.trust_env), follow_redirects=True)
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        client, self._client = self._client, None
        if client is not None:
            await client.aclose()

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            raise AIClientError("AI 连接池尚未启动")
        return self._client

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.settings.api_key}", "Content-Type": "application/json", "Accept": "application/json"}

    def _endpoint(self, path: str) -> str:
        base = (self.settings.base_url or DEFAULT_BASE_URL).rstrip("/")
        return base + "/" + path.lstrip("/")

    def _friendly_error(self, status: int, detail: str) -> AIClientError:
        clean = self._scrub(detail).strip()
        if status in (401, 403):
            message = "API 鉴权失败：请打开设置检查密钥与访问权限"
        elif status == 404:
            message = "接口或模型不存在：请检查 Base URL 与模型名称"
        elif status == 429:
            message = "AI 网关限流或额度不足，已自动退避重试"
        elif status == 400:
            message = f"AI 请求被拒绝（400）：{clean[:150]}"
        elif status >= 500:
            message = f"AI 网关暂时不可用（{status}），正在恢复"
        else:
            message = f"AI 网关返回异常（{status}）：{clean[:140]}"
        return AIClientError(message, status=status, retryable=status in (408, 425, 429) or status >= 500)

    async def _post(self, payload: dict[str, Any]) -> tuple[dict[str, Any], float]:
        if not self.settings.api_key:
            raise AIClientError("尚未配置 API Key，请打开右上角设置")
        attempts = max(0, int(self.settings.max_retries)) + 1
        last_error: AIClientError | None = None
        for attempt in range(attempts):
            started = time.perf_counter()
            try:
                response = await self.client.post(self._endpoint("chat/completions"), headers=self._headers(), json=payload)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = AIClientError(f"AI 网络连接超时或中断（{type(exc).__name__}）", retryable=True)
                if attempt + 1 < attempts:
                    await asyncio.sleep(min(8.0, 1.2 * (2 ** attempt)))
                    continue
                raise last_error from exc
            except httpx.HTTPError as exc:
                raise AIClientError(f"AI 网络请求失败（{type(exc).__name__}）") from exc
            latency = time.perf_counter() - started
            if response.status_code >= 400:
                try:
                    body = response.json()
                    detail = str(body.get("error", body.get("message", body)))
                except Exception:
                    detail = response.text
                error = self._friendly_error(response.status_code, detail)
                if error.retryable and attempt + 1 < attempts:
                    last_error = error
                    retry_after = response.headers.get("retry-after", "")
                    delay = min(10.0, float(retry_after)) if retry_after.replace(".", "", 1).isdigit() else min(8.0, 1.2 * (2 ** attempt))
                    await asyncio.sleep(max(0.6, delay))
                    continue
                raise error
            try:
                body = response.json()
                if not isinstance(body, dict) or not body.get("choices"):
                    raise ValueError("missing choices")
                return body, latency
            except (ValueError, json.JSONDecodeError) as exc:
                last_error = AIClientError("AI 网关返回了无法解析的响应", retryable=True)
                if attempt + 1 < attempts:
                    await asyncio.sleep(min(6.0, 1.0 * (2 ** attempt)))
                    continue
                raise last_error from exc
        raise last_error or AIClientError("AI 请求失败")

    @staticmethod
    def _usage_from(body: dict[str, Any]) -> AIUsage:
        raw = body.get("usage") or {}
        prompt = int(raw.get("prompt_tokens") or 0)
        completion = int(raw.get("completion_tokens") or 0)
        total = int(raw.get("total_tokens") or (prompt + completion))
        details = raw.get("completion_tokens_details") or {}
        reasoning = int(details.get("reasoning_tokens") or 0)
        try:
            cost = float(body.get("cost_cny") or 0.0)
        except (TypeError, ValueError):
            cost = 0.0
        return AIUsage(prompt_tokens=prompt, completion_tokens=completion, reasoning_tokens=reasoning, total_tokens=total, cost_cny=cost, requests=1)

    async def chat_json(self, *, messages: list[dict[str, Any]], temperature: float, max_tokens: int,
                        task_type: str, reasoning_effort: str | None = None) -> ModelReply:
        """Call the model with JSON-object mode and parse its reply, retrying protocol errors."""
        payload: dict[str, Any] = {
            "model": self.settings.model or DEFAULT_MODEL,
            "messages": messages,
            "temperature": float(temperature),
            "max_tokens": int(max_tokens),
            "response_format": {"type": "json_object"},
            "stream": False,
        }
        if reasoning_effort:
            payload["reasoning_effort"] = reasoning_effort
        attempts = max(0, int(self.settings.max_retries)) + 1
        total_latency = 0.0
        aggregate = AIUsage()
        last_error: Exception | None = None
        for attempt in range(attempts):
            body, latency = await self._post(payload)
            total_latency += latency
            usage = self._usage_from(body)
            aggregate.add(usage)
            choice = (body.get("choices") or [{}])[0]
            message = choice.get("message") or {}
            content = message.get("content") or ""
            finish = choice.get("finish_reason")
            try:
                data = _extract_json(content)
                return ModelReply(data=data, usage=aggregate, latency=total_latency, model=str(body.get("model") or payload["model"]))
            except AIClientError as exc:
                last_error = exc
                detail = f"（finish_reason={finish}）" if finish else ""
                if attempt + 1 < attempts:
                    if self._on_event:
                        self._on_event("warn", f"{task_type} 返回格式异常，正在重新编译{detail}")
                    await asyncio.sleep(0.6)
                    continue
                raise AIClientError(f"{exc} {detail}") from exc
        raise last_error or AIClientError("AI 渲染协议错误")

    async def compile_deterministic_tool(self, *, user_text: str, task_type: str = "GPU tool call") -> ModelReply:
        """Ask the model to parse/validate one deterministic instruction packet as a tool call."""
        messages = [{"role": "system", "content": TOOL_SYSTEM}, {"role": "user", "content": user_text}]
        return await self.chat_json(messages=messages, temperature=0.0, max_tokens=900, task_type=task_type,
                                    reasoning_effort="low")

    async def solve_pure_math(self, *, user_text: str, task_type: str = "Pure math raster") -> ModelReply:
        """Low-resolution pure reasoning mode: the model must compute the pixels itself."""
        messages = [{"role": "system", "content": PURE_MATH_SYSTEM}, {"role": "user", "content": user_text}]
        return await self.chat_json(messages=messages, temperature=0.0, max_tokens=12000, task_type=task_type,
                                    reasoning_effort="high")


def fetch_models(settings: AppSettings) -> tuple[list[dict[str, Any]], str]:
    """Synchronous helper for the settings dialog. Returns (models, error)."""
    if not settings.api_key:
        return [], "尚未配置 API Key"
    try:
        with httpx.Client(timeout=httpx.Timeout(15.0), trust_env=bool(settings.trust_env)) as client:
            response = client.get(
                (settings.base_url or DEFAULT_BASE_URL).rstrip("/") + "/models",
                headers={"Authorization": f"Bearer {settings.api_key}"},
            )
        if response.status_code != 200:
            return [], f"连接失败（HTTP {response.status_code}）"
        body = response.json()
        return [m for m in body.get("data", []) if isinstance(m, dict)], ""
    except Exception as exc:
        return [], f"连接失败（{type(exc).__name__}）"


def test_chat(settings: AppSettings) -> tuple[bool, str, str]:
    """Tiny real round-trip used by the 'test connection' button."""
    if not settings.api_key:
        return False, "", "尚未配置 API Key"
    payload = {
        "model": settings.model or DEFAULT_MODEL,
        "messages": [{"role": "user", "content": "Reply with exactly: AETHER_OK"}],
        "temperature": 0.0, "max_tokens": 24, "stream": False,
    }
    try:
        with httpx.Client(timeout=httpx.Timeout(30.0), trust_env=bool(settings.trust_env)) as client:
            response = client.post(
                (settings.base_url or DEFAULT_BASE_URL).rstrip("/") + "/chat/completions",
                headers={"Authorization": f"Bearer {settings.api_key}"},
                json=payload,
            )
        if response.status_code != 200:
            return False, "", f"HTTP {response.status_code}"
        body = response.json()
        content = str(body["choices"][0]["message"].get("content") or "")
        return True, content.strip(), ""
    except Exception as exc:
        return False, "", type(exc).__name__
