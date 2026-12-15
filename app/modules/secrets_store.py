"""Tokens and keys kept out of the plain settings.

Windows: encrypted with DPAPI for the current Windows user (data/secrets.json holds
only ciphertext). Linux: the desktop keyring through secret-tool when it is there,
otherwise data/secrets.json readable by the user only."""
import base64
import json
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Dict, Optional

from app import paths
from app.modules import logging_manager as logm

_LOGGER = logm.get_logger(__name__)
_LOCK = threading.Lock()
_SERVICE = "pngstreamer"


def _file() -> Path:
    return paths.DATA_DIR / "secrets.json"


def _read() -> Dict[str, str]:
    try:
        data = json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in data.items() if isinstance(v, str)} if isinstance(data, dict) else {}


def _write(data: Dict[str, str]) -> None:
    path = _file()
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    if sys.platform != "win32":
        os.chmod(temp, 0o600)
    os.replace(temp, path)


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    def _blob(data: bytes) -> _Blob:
        buffer = ctypes.create_string_buffer(data, len(data))
        return _Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))

    def _crypt(function, data: bytes) -> bytes:
        source, result = _blob(data), _Blob()
        if not function(ctypes.byref(source), None, None, None, None, 0x1, ctypes.byref(result)):
            raise OSError(ctypes.get_last_error() or "DPAPI failed")
        try:
            return ctypes.string_at(result.pbData, result.cbData)
        finally:
            ctypes.windll.kernel32.LocalFree(result.pbData)

    def _protect(text: str) -> str:
        return base64.b64encode(_crypt(ctypes.windll.crypt32.CryptProtectData, text.encode("utf-8"))).decode("ascii")

    def _unprotect(stored: str) -> str:
        return _crypt(ctypes.windll.crypt32.CryptUnprotectData, base64.b64decode(stored)).decode("utf-8")
else:
    def _protect(text: str) -> str:
        return text

    def _unprotect(stored: str) -> str:
        return stored


def _keyring() -> bool:
    return sys.platform.startswith("linux") and shutil.which("secret-tool") is not None


def _secret_tool(*args: str, value: Optional[str] = None) -> Optional[str]:
    try:
        result = subprocess.run(["secret-tool", *args], input=value, capture_output=True, text=True, timeout=10,
                                check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout if result.returncode == 0 else None


def save(name: str, value: str) -> None:
    with _LOCK:
        if _keyring() and _secret_tool("store", "--label", f"PNG Streamer {name}", "service", _SERVICE, "name", name,
                                       value=value) is not None:
            data = _read()
            data[name] = "keyring"
            _write(data)
            return
        data = _read()
        data[name] = _protect(value)
        _write(data)


def load(name: str) -> Optional[str]:
    with _LOCK:
        stored = _read().get(name)
        if stored is None:
            return None
        if stored == "keyring":
            return _secret_tool("lookup", "service", _SERVICE, "name", name)
        try:
            return _unprotect(stored)
        except Exception:
            _LOGGER.warning("Secret %s cannot be read on this computer", name)
            return None


def delete(name: str) -> None:
    with _LOCK:
        data = _read()
        if data.pop(name, None) == "keyring":
            _secret_tool("clear", "service", _SERVICE, "name", name)
        _write(data)
