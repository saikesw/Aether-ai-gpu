"""Application paths, persisted preferences and credential protection."""

from __future__ import annotations

import base64
import ctypes
import json
import os
import sys
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
DEFAULT_CACHE_DIR = DATA_DIR / "cache"
SETTINGS_FILE = DATA_DIR / "settings.json"
ENV_FILE = ROOT / ".env"

DEFAULT_BASE_URL = "https://tokenrhythm.studio/v1"
DEFAULT_MODEL = "deepseek-v4.1-flash-1214"


@dataclass
class AppSettings:
    api_key: str = ""
    base_url: str = DEFAULT_BASE_URL
    model: str = DEFAULT_MODEL
    concurrency: int = 5
    cache_mode: str = "disk"
    cache_dir: str = str(DEFAULT_CACHE_DIR)
    compute_mode: str = "tool"
    max_render_side: int = 960
    ram_limit_mb: int = 512
    max_video_frames: int = 36
    request_timeout: float = 90.0
    max_retries: int = 2
    trust_env: bool = False

    def copy(self, **changes: Any) -> "AppSettings":
        value = asdict(self)
        value.update(changes)
        return AppSettings(**value)

    def public_dict(self, include_key: bool = False) -> dict[str, Any]:
        value = asdict(self)
        value["concurrency"] = max(1, min(100, int(value["concurrency"])))
        value["base_url"] = value["base_url"].rstrip("/")
        if not include_key:
            value.pop("api_key", None)
        return value


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", ctypes.c_uint32),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def _dpapi(data: bytes, encrypt: bool) -> bytes:
    """Protect a secret for the current Windows user; fail closed elsewhere."""
    if sys.platform != "win32":
        raise OSError("DPAPI 仅支持 Windows")
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    blob_in = _DataBlob(len(data), ctypes.cast(ctypes.c_char_p(data), ctypes.POINTER(ctypes.c_char)))
    blob_out = _DataBlob()
    func = crypt32.CryptProtectData if encrypt else crypt32.CryptUnprotectData
    extra = ctypes.c_wchar_p("AETHER AI GPU") if encrypt else None
    flags = 0x01  # CRYPTPROTECT_UI_FORBIDDEN
    if encrypt:
        ok = func(ctypes.byref(blob_in), extra, None, None, None, flags, ctypes.byref(blob_out))
    else:
        ok = func(ctypes.byref(blob_in), None, None, None, None, flags, ctypes.byref(blob_out))
    if not ok:
        raise OSError("Windows DPAPI 操作失败")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


def _read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def load_settings() -> AppSettings:
    """Load preferences with precedence: process env > .env > encrypted settings."""
    base = AppSettings(cache_dir=str(DEFAULT_CACHE_DIR))
    saved_fields: set[str] = set()
    if SETTINGS_FILE.is_file():
        try:
            raw = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            allowed = {f.name for f in fields(AppSettings)}
            for name in allowed:
                if name in raw and name not in ("api_key",):
                    saved_fields.add(name)
                    value = getattr(base, name)
                    incoming = raw[name]
                    if isinstance(value, bool):
                        incoming = bool(incoming)
                    elif isinstance(value, int):
                        incoming = int(incoming)
                    elif isinstance(value, float):
                        incoming = float(incoming)
                    else:
                        incoming = str(incoming)
                    setattr(base, name, incoming)
            enc = raw.get("api_key_dpapi")
            if enc:
                base.api_key = _dpapi(base64.b64decode(enc), encrypt=False).decode("utf-8")
                saved_fields.add("api_key")
        except Exception:
            # Corrupt optional settings must not prevent the studio from starting.
            pass

    env_file = _read_env_file(ENV_FILE)
    for name in ("api_key", "base_url", "model", "cache_dir"):
        env_name = "AETHER_" + name.upper()
        if os.environ.get(env_name):
            setattr(base, name, os.environ[env_name])
        elif env_file.get(env_name) and name not in saved_fields:
            setattr(base, name, env_file[env_name])
    for name, env_name in (
        ("concurrency", "AETHER_CONCURRENCY"),
        ("max_video_frames", "AETHER_MAX_VIDEO_FRAMES"),
        ("max_render_side", "AETHER_MAX_RENDER_SIDE"),
        ("ram_limit_mb", "AETHER_RAM_LIMIT_MB"),
        ("request_timeout", "AETHER_REQUEST_TIMEOUT"),
    ):
        if os.environ.get(env_name):
            try:
                setattr(base, name, type(getattr(base, name))(os.environ[env_name]))
            except ValueError:
                pass
    base.base_url = base.base_url.rstrip("/")
    base.concurrency = max(1, min(100, int(base.concurrency)))
    base.max_video_frames = max(1, min(120, int(base.max_video_frames)))
    base.max_render_side = max(128, min(1920, int(base.max_render_side)))
    if base.compute_mode not in ("tool", "pure_math"):
        base.compute_mode = "tool"
    base.ram_limit_mb = max(64, min(8192, int(base.ram_limit_mb)))
    base.cache_dir = str(Path(base.cache_dir).expanduser())
    return base


def save_settings(settings: AppSettings) -> None:
    """Persist non-secret preferences and a DPAPI-protected API key."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    payload = settings.public_dict()
    if settings.api_key:
        try:
            payload["api_key_dpapi"] = base64.b64encode(
                _dpapi(settings.api_key.encode("utf-8"), encrypt=True)
            ).decode("ascii")
        except Exception:
            # Never silently write a credential in clear text.
            pass
    tmp = SETTINGS_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, SETTINGS_FILE)
