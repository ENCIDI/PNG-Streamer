"""The catalog of downloadable neural voices and putting them on disk.

A download comes only from the catalog's own address, is checked against its size and SHA-256,
and is unpacked with the safe tar filter into a temporary folder before it replaces anything."""
import hashlib
import json
import os
import shutil
import ssl
import tarfile
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from app import paths
from app.modules import logging_manager as logm
from app.modules.tts import neural
from app.version import __version__

_LOGGER = logm.get_logger(__name__)

USAGES = ("free", "unknown", "research", "noncommercial")
KEPT = ("MODEL_CARD", "tokens.txt")
CHUNK = 1 << 16


class VoiceError(Exception):
    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason


def catalog() -> List[Dict[str, Any]]:
    try:
        raw = json.loads((paths.DEFAULTS_DIR / "voices.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    found = []
    for item in raw.get("voices") or []:
        if (isinstance(item, dict) and str(item.get("id") or "") and str(item.get("url") or "").startswith("https://")
                and str(item.get("sha256") or "") and int(item.get("size") or 0) > 0):
            found.append({**item, "usage": item.get("usage") if item.get("usage") in USAGES else "unknown"})
    return found


def entry(voice_id: str) -> Optional[Dict[str, Any]]:
    return next((v for v in catalog() if v["id"] == voice_id), None)


def installed() -> List[str]:
    return sorted(neural.Neural()._folders())


def is_installed(voice_id: str) -> bool:
    return voice_id in installed()


def default_for(language: str) -> Optional[Dict[str, Any]]:
    prefix = (language or "en").split("-")[0].lower()
    same = [v for v in catalog() if v["language"].lower().startswith(prefix)]
    return next((v for v in same if v.get("default")), same[0] if same else None)


def _context() -> Optional[ssl.SSLContext]:
    try:
        import certifi

        context = ssl.create_default_context()
        context.load_verify_locations(cafile=certifi.where())
        return context
    except Exception:
        return None


def _download(url: str, target: Path, size: int, progress: Optional[Callable[[int, int], None]],
              cancel: Optional[Callable[[], bool]]) -> None:
    done = target.stat().st_size if target.exists() else 0
    if done > size:
        target.unlink()
        done = 0
    headers = {"User-Agent": f"PNGStreamer/{__version__}"}
    if done:
        headers["Range"] = f"bytes={done}-"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30,
                                    context=_context()) as response:
            if done and response.status != 206:
                done = 0
            with open(target, "ab" if done else "wb") as out:
                while True:
                    if cancel is not None and cancel():
                        raise VoiceError("cancelled")
                    chunk = response.read(CHUNK)
                    if not chunk:
                        break
                    out.write(chunk)
                    done += len(chunk)
                    if progress is not None:
                        progress(done, size)
    except urllib.error.HTTPError as error:
        if error.code == 416 and done == size:
            return
        raise VoiceError("network", str(error.code))
    except (urllib.error.URLError, OSError, TimeoutError) as error:
        raise VoiceError("network", str(error))


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as source:
        for chunk in iter(lambda: source.read(CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _place(extracted: Path, voice_id: str, root: Path) -> None:
    folders = [p for p in extracted.iterdir() if p.is_dir()]
    source = folders[0] if len(folders) == 1 and not (extracted / "tokens.txt").exists() else extracted
    models = sorted(source.glob("*.onnx"))
    if not models or not (source / "tokens.txt").is_file():
        raise VoiceError("archive", "no model")
    shared = root / neural.SHARED_DATA
    data = source / neural.SHARED_DATA
    if data.is_dir() and not (shared / "phontab").exists():
        shutil.rmtree(shared, ignore_errors=True)
        os.replace(data, shared)
    target = root / voice_id
    staging = root / f".{voice_id}.new"
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir()
    for item in source.iterdir():
        if item.is_file():
            shutil.copy2(item, staging / item.name)
    if target.exists():
        shutil.rmtree(target)
    os.replace(staging, target)


def install(voice: Dict[str, Any], progress: Optional[Callable[[int, int], None]] = None,
            cancel: Optional[Callable[[], bool]] = None) -> None:
    voice_id = str(voice["id"])
    if not voice_id.replace("-", "").replace("_", "").isalnum():
        raise VoiceError("archive", "bad id")
    root = neural.voices_dir()
    try:
        root.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise VoiceError("disk", str(error))
    part = root / f".{voice_id}.part"
    _download(str(voice["url"]), part, int(voice["size"]), progress, cancel)
    if part.stat().st_size != int(voice["size"]) or _sha256(part) != str(voice["sha256"]).lower():
        part.unlink(missing_ok=True)
        raise VoiceError("hash")
    scratch = Path(tempfile.mkdtemp(prefix=".unpack-", dir=root))
    try:
        with tarfile.open(part, "r:bz2") as archive:
            archive.extractall(scratch, filter="data")
        _place(scratch, voice_id, root)
    except VoiceError:
        raise
    except (tarfile.TarError, OSError, EOFError) as error:
        raise VoiceError("archive", str(error))
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
        part.unlink(missing_ok=True)
    from app.modules.tts import engines

    engines.refresh("neural")


def remove(voice_id: str) -> bool:
    from app.modules.tts import engines

    folder = neural.voices_dir() / voice_id
    if not folder.is_dir() or folder.name == neural.SHARED_DATA:
        return False
    engine = engines.ENGINES.get("neural")
    if engine is not None:
        engine.unload()
    shutil.rmtree(folder, ignore_errors=True)
    engines.refresh("neural")
    if not installed():
        shutil.rmtree(neural.voices_dir() / neural.SHARED_DATA, ignore_errors=True)
    return not folder.exists()


def disk_size(voice_id: str) -> int:
    folder = neural.voices_dir() / voice_id
    return sum(p.stat().st_size for p in folder.rglob("*") if p.is_file()) if folder.is_dir() else 0
