"""DPAPI-encrypted storage for a ServiceNow browser session (Windows, current user).

Nothing is ever written unencrypted, and there is no plaintext fallback.
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import urlsplit

FORMAT_VERSION = 1
DEFAULT_MAX_AGE_HOURS = 8.0
_CRYPTPROTECT_UI_FORBIDDEN = 0x1
_CLOCK_SKEW_SECONDS = 300


class SessionCacheError(Exception):
    """Raised when the saved session cannot be read or written."""


class InvalidSessionFile(SessionCacheError):
    """The saved session is corrupt, too old or belongs to another host."""


def enabled_by_environment() -> bool:
    value = os.getenv("SERVICENOW_PLAYWRIGHT_SESSION_CACHE", "").strip().lower()
    return value in {"true", "1", "yes", "on"} and not os.getenv("CI")


def max_age_seconds() -> float:
    raw = os.getenv("SERVICENOW_PLAYWRIGHT_SESSION_MAX_AGE_HOURS", "").strip()
    try:
        hours = float(raw) if raw else DEFAULT_MAX_AGE_HOURS
    except ValueError:
        hours = 0.0
    if not hours > 0:
        raise SessionCacheError(
            "SERVICENOW_PLAYWRIGHT_SESSION_MAX_AGE_HOURS must be a positive number"
        )
    return hours * 3600


def session_path(host: str) -> Path:
    base = os.getenv("LOCALAPPDATA", "").strip()
    if sys.platform != "win32" or not base:
        raise SessionCacheError("Saved sessions require Windows DPAPI")
    name = re.sub(r"[^a-z0-9.-]", "_", urlsplit(host).netloc.lower())
    return Path(base) / "ai.SRE" / "servicenow" / f"{name}.session"


def _dpapi(function_name: str, data: bytes) -> bytes:
    if sys.platform != "win32":
        raise SessionCacheError("Saved sessions require Windows DPAPI")
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]

    buffer = ctypes.create_string_buffer(data, len(data))
    source = Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    target = Blob()
    function = getattr(ctypes.windll.crypt32, function_name)
    # No CRYPTPROTECT_LOCAL_MACHINE flag, so only this Windows user can decrypt.
    if not function(
        ctypes.byref(source), None, None, None, None,
        _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(target),
    ):
        raise SessionCacheError("Windows DPAPI operation failed")
    try:
        return ctypes.string_at(target.data, target.size)
    finally:
        ctypes.windll.kernel32.LocalFree(target.data)


def protect(data: bytes) -> bytes:
    return _dpapi("CryptProtectData", data)


def unprotect(data: bytes) -> bytes:
    return _dpapi("CryptUnprotectData", data)


def save(host: str, record: Dict[str, Any]) -> None:
    path = session_path(host)
    payload = {**record, "version": FORMAT_VERSION, "host": host}
    encrypted = protect(json.dumps(payload).encode("utf-8"))
    temporary = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handle, temporary = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
        with os.fdopen(handle, "wb") as stream:
            stream.write(encrypted)
        os.replace(temporary, path)
    except OSError as exc:
        if temporary and os.path.exists(temporary):
            os.remove(temporary)
        raise SessionCacheError(f"Could not write the session file ({type(exc).__name__})") from None


def load(host: str) -> Optional[Dict[str, Any]]:
    """Return the saved session, or None if there is no file. Never deletes."""
    path = session_path(host)
    try:
        encrypted = path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise SessionCacheError(f"Could not read the session file ({type(exc).__name__})") from None
    try:
        record = json.loads(unprotect(encrypted).decode("utf-8"))
        valid = (
            record["version"] == FORMAT_VERSION
            and isinstance(record["token"], str)
            and isinstance(record["cookies"], list)
        )
        saved_host = record["host"]
        age = time.time() - float(record["login_time"])
    except (SessionCacheError, ValueError, KeyError, TypeError):
        raise InvalidSessionFile("Saved session is corrupt or unreadable") from None
    if not valid:
        raise InvalidSessionFile("Saved session has an unsupported format")
    if saved_host != host:
        raise InvalidSessionFile("Saved session belongs to another host")
    if not -_CLOCK_SKEW_SECONDS <= age <= max_age_seconds():
        raise InvalidSessionFile("Saved session is older than the maximum age")
    return record


def delete(host: str) -> bool:
    try:
        session_path(host).unlink()
    except FileNotFoundError:
        return False
    except OSError as exc:
        raise SessionCacheError(f"Could not delete the session file ({type(exc).__name__})") from None
    return True
