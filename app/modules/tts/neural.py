"""Neural voices (Piper models run by sherpa-onnx inside this process, no helper programs).

A voice is a folder in the voices directory: the model, tokens.txt and optionally its own
espeak-ng-data (otherwise the shared espeak-ng-data folder next to the voices is used).
Models load on first use and unload after a quiet period."""
import ctypes
import os
import shutil
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy

from app import paths
from app.modules import logging_manager as logm, storage_manager as sm
from app.modules.numbers import clamp
from app.modules.tts.base import Audio, Engine

_LOGGER = logm.get_logger(__name__)

IDLE_SECONDS = 300.0
DEFAULT_THREADS = 2
SHARED_DATA = "espeak-ng-data"
PREFIXES = ("vits-piper-",)
SUFFIXES = ("-int8", "-fp16")


def voices_dir() -> Path:
    return paths.DATA_DIR / "voices"


def voice_name(folder: str) -> str:
    name = folder
    for prefix in PREFIXES:
        if name.startswith(prefix):
            name = name[len(prefix):]
    for suffix in SUFFIXES:
        if name.endswith(suffix):
            name = name[:-len(suffix)]
    return name


def language_of(name: str) -> str:
    return name.split("-")[0].replace("_", "-")


def _is_ascii(text: str) -> bool:
    try:
        text.encode("ascii")
    except UnicodeEncodeError:
        return False
    return True


def _short_path(path: str) -> str:
    buffer = ctypes.create_unicode_buffer(1024)
    size = ctypes.windll.kernel32.GetShortPathNameW(path, buffer, 1024)
    return buffer.value if 0 < size < 1024 else path


def native_path(path: Path, cache_name: str = "") -> str:
    """The native libraries read paths in the system code page, so a path with other letters
    (a Cyrillic user name) needs its short 8.3 form, or a copy in a plain ASCII place."""
    text = str(path)
    if sys.platform != "win32" or _is_ascii(text):
        return text
    short = _short_path(text)
    if _is_ascii(short):
        return short
    public = os.environ.get("PUBLIC") or os.environ.get("ProgramData") or "C:\\"
    target = Path(public) / "PNGStreamer" / "voice-cache" / (cache_name or path.name)
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        if path.is_dir():
            shutil.copytree(path, target)
        else:
            shutil.copy2(path, target)
    return str(target)


class Neural(Engine):
    id = "neural"
    name = "Neural"

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._models: Dict[str, Any] = {}
        self._used: Dict[str, float] = {}

    def available(self) -> bool:
        try:
            import sherpa_onnx  # noqa: F401
            return True
        except Exception:
            return False

    def _folders(self) -> Dict[str, Path]:
        found: Dict[str, Path] = {}
        root = voices_dir()
        if root.is_dir():
            for folder in sorted(root.iterdir()):
                if folder.is_dir() and folder.name != SHARED_DATA and self._model_file(folder) is not None:
                    found[voice_name(folder.name)] = folder
        return found

    @staticmethod
    def _model_file(folder: Path) -> Optional[Path]:
        models = sorted(folder.glob("*.onnx"))
        return models[0] if models and (folder / "tokens.txt").is_file() else None

    def voices(self) -> List[Dict[str, str]]:
        return [{"id": f"neural:{name}", "name": self._title(name), "language": language_of(name)}
                for name in self._folders()]

    @staticmethod
    def _title(name: str) -> str:
        parts = name.split("-")
        if len(parts) < 2:
            return name
        return parts[1].title() + (f" ({parts[2]})" if len(parts) > 2 else "")

    def _data_dir(self, folder: Path) -> Optional[Path]:
        own = folder / SHARED_DATA
        if own.is_dir():
            return own
        shared = voices_dir() / SHARED_DATA
        return shared if shared.is_dir() else None

    def _load(self, name: str) -> Any:
        import sherpa_onnx

        folder = self._folders().get(name)
        if folder is None:
            raise RuntimeError(f"voice {name} is not installed")
        model = self._model_file(folder)
        data = self._data_dir(folder)
        if data is None:
            raise RuntimeError(f"voice {name} has no espeak-ng-data")
        threads = int(sm.load_settings()["settings"].get("tts-threads") or DEFAULT_THREADS)
        config = sherpa_onnx.OfflineTtsConfig(
            model=sherpa_onnx.OfflineTtsModelConfig(
                vits=sherpa_onnx.OfflineTtsVitsModelConfig(
                    model=native_path(model, f"{name}.onnx"),
                    tokens=native_path(folder / "tokens.txt", f"{name}.tokens.txt"),
                    data_dir=native_path(data, SHARED_DATA)),
                num_threads=max(1, min(8, threads))),
            max_num_sentences=1)
        return sherpa_onnx.OfflineTts(config)

    def _unload_idle(self, now: float) -> None:
        for name in [n for n, at in self._used.items() if now - at > IDLE_SECONDS]:
            self._models.pop(name, None)
            self._used.pop(name, None)

    def unload(self) -> None:
        with self._lock:
            self._models.clear()
            self._used.clear()

    def loaded(self) -> List[str]:
        with self._lock:
            return sorted(self._models)

    def warm_up(self, voice: str) -> None:
        name = voice.split(":", 1)[-1]
        with self._lock:
            if name not in self._models:
                self._models[name] = self._load(name)
            self._used[name] = time.monotonic()

    def synthesize(self, text: str, voice: str, rate: float, pitch: float) -> Audio:
        name = voice.split(":", 1)[-1]
        with self._lock:
            now = time.monotonic()
            self._unload_idle(now)
            if name not in self._models:
                self._models[name] = self._load(name)
            self._used[name] = now
            audio = self._models[name].generate(text, sid=0, speed=clamp(rate or 1.0, 0.3, 3.0, 1.0))
        samples = numpy.asarray(audio.samples, dtype=numpy.float32)
        return samples, int(audio.sample_rate)
