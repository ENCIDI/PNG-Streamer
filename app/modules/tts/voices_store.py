"""The list of downloadable neural voices, read from the sherpa-onnx voice release, and putting them on disk.

The list, sizes and SHA-256 sums come from the release itself and are kept on disk for offline use.
A download comes only from that release, is checked against its size and SHA-256, and is unpacked
with the safe tar filter into a temporary folder before it replaces anything."""
import hashlib
import json
import os
import re
import shutil
import ssl
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from app import paths
from app.modules import logging_manager as logm
from app.modules.tts import neural
from app.version import __version__

_LOGGER = logm.get_logger(__name__)
_CACHE_LOCK = threading.Lock()

USAGES = ("free", "unknown", "research", "noncommercial")
KEPT = ("MODEL_CARD", "tokens.txt")
CHUNK = 1 << 16
TTL = 24 * 3600
MAX_LISTING = 16 << 20
DOWNLOAD_BASE = "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/"
RELEASE_API = "https://api.github.com/repos/k2-fsa/sherpa-onnx/releases/tags/tts-models"
CHECKSUMS = DOWNLOAD_BASE + "checksum.txt"
CARDS = "https://huggingface.co/rhasspy/piper-voices/raw/main/"
ASSET_PREFIX = "vits-piper-"
ASSET_SUFFIX = "-int8.tar.bz2"
QUALITIES = ("x_low", "low", "medium", "high")
LOCALE = re.compile(r"^[a-z]{2,3}_[A-Z]{2}$")
NAME_PART = re.compile(r"^[A-Za-z0-9_]+$")
HEX = re.compile(r"^[0-9a-fA-F]{64}$")


class VoiceError(Exception):
    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason


def _cache_file() -> Path:
    return paths.DATA_DIR / "voices-catalog.json"


def parse_asset(name: str, size: int) -> Optional[Dict[str, Any]]:
    if not (name.startswith(ASSET_PREFIX) and name.endswith(ASSET_SUFFIX)):
        return None
    voice_id = name[len(ASSET_PREFIX):-len(ASSET_SUFFIX)]
    parts = voice_id.split("-")
    if len(parts) < 2 or not LOCALE.match(parts[0]) or not all(NAME_PART.match(p) for p in parts):
        return None
    quality = parts[-1] if len(parts) > 2 and parts[-1] in QUALITIES else ""
    voice = "-".join(parts[1:-1] if quality else parts[1:])
    return {"id": voice_id, "language": parts[0].replace("_", "-"), "name": voice.replace("_", " ").replace("-", " ").title(),
            "quality": quality, "size": size, "url": DOWNLOAD_BASE + name}


def build_catalog(assets: List[Dict[str, Any]], checksums: str) -> List[Dict[str, Any]]:
    hashes = {}
    for line in checksums.splitlines():
        pieces = line.split()
        if len(pieces) == 2 and HEX.match(pieces[1]):
            hashes[pieces[0]] = pieces[1].lower()
    found: Dict[str, Dict[str, Any]] = {}
    for asset in assets:
        name = str(asset.get("name") or "")
        voice = parse_asset(name, int(asset.get("size") or 0))
        if voice is None or voice["size"] < 1_000_000:
            continue
        if str(asset.get("browser_download_url") or "") != voice["url"]:
            continue
        digest = hashes.get(name) or str(asset.get("digest") or "").removeprefix("sha256:").lower()
        if not HEX.match(digest):
            continue
        found[voice["id"]] = {**voice, "sha256": digest, "license": "", "usage": "unknown"}
    return sorted(found.values(), key=lambda v: (v["language"], v["name"], v["quality"]))


def _get(url: str, timeout: int = 30) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": f"PNGStreamer/{__version__}",
                                                   "Accept": "application/vnd.github+json, text/plain, */*"})
    try:
        with urllib.request.urlopen(request, timeout=timeout, context=_context()) as response:
            return response.read(MAX_LISTING)
    except urllib.error.HTTPError as error:
        raise VoiceError("missing" if error.code == 404 else "network", str(error.code))
    except (urllib.error.URLError, OSError, TimeoutError) as error:
        raise VoiceError("network", str(error))


def _load_cache() -> Dict[str, Any]:
    try:
        data = json.loads(_cache_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _save_cache(data: Dict[str, Any]) -> None:
    try:
        _cache_file().parent.mkdir(parents=True, exist_ok=True)
        _cache_file().write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    except OSError as error:
        _LOGGER.warning("Voice catalog cache not saved: %s", error)


def catalog() -> List[Dict[str, Any]]:
    cached = _load_cache()
    voices = []
    licenses = cached.get("licenses") if isinstance(cached.get("licenses"), dict) else {}
    for item in cached.get("voices") or []:
        if (isinstance(item, dict) and str(item.get("id") or "") and str(item.get("url") or "").startswith(DOWNLOAD_BASE)
                and HEX.match(str(item.get("sha256") or "")) and int(item.get("size") or 0) > 0):
            voice = {**item, "license": "", "usage": "unknown"}
            known = licenses.get(voice["id"])
            if isinstance(known, dict):
                voice["license"] = str(known.get("license") or "")
                voice["usage"] = known.get("usage") if known.get("usage") in USAGES else "unknown"
            voices.append(voice)
    return voices


def fetched_at() -> float:
    try:
        return float(_load_cache().get("fetched") or 0)
    except (TypeError, ValueError):
        return 0.0


def is_stale() -> bool:
    return time.time() - fetched_at() > TTL


def refresh() -> List[Dict[str, Any]]:
    try:
        release = json.loads(_get(RELEASE_API).decode("utf-8"))
        checksums = _get(CHECKSUMS).decode("utf-8", "replace")
    except ValueError as error:
        raise VoiceError("network", str(error))
    voices = build_catalog(release.get("assets") or [], checksums)
    if not voices:
        raise VoiceError("network", "empty list")
    with _CACHE_LOCK:
        cached = _load_cache()
        _save_cache({"fetched": time.time(), "voices": voices, "licenses": cached.get("licenses") or {}})
    return catalog()


def classify(text: str) -> str:
    lowered = text.lower()
    if re.search(r"non[- ]?commercial|\bnc\b|cc[- ]by[- ]nc", lowered):
        return "noncommercial"
    if "research" in lowered or "academic" in lowered:
        return "research"
    if re.search(r"\bcc0\b|public domain|\bmit\b|apache|\bcc[- ]by\b|\bbsd\b|\bunlicense\b"
                 r"|creativecommons\.org/(licenses/by(-sa)?/|publicdomain/)", lowered):
        return "free"
    return "unknown"


def parse_card(card: str) -> str:
    for line in card.splitlines():
        match = re.match(r"\s*[*-]\s*License:\s*(.+)", line, re.IGNORECASE)
        if match:
            return match.group(1).strip()
    return ""


def card_url(voice: Dict[str, Any]) -> str:
    quality = voice.get("quality") or ""
    if not quality:
        return ""
    parts = str(voice["id"]).split("-")
    return f"{CARDS}{parts[0].split('_')[0]}/{parts[0]}/{'-'.join(parts[1:-1])}/{quality}/MODEL_CARD"


def license_of(voice: Dict[str, Any], allow_network: bool = True) -> Dict[str, str]:
    text = ""
    missing = False
    try:
        text = (neural.voices_dir() / str(voice["id"]) / "MODEL_CARD").read_text(encoding="utf-8", errors="replace")
    except OSError:
        if allow_network and card_url(voice):
            try:
                text = _get(card_url(voice), 20).decode("utf-8", "replace")
            except VoiceError as failure:
                if failure.reason != "missing":
                    raise
                missing = True
    line = parse_card(text)
    result = {"license": line or "Unknown", "usage": classify(line) if line else "unknown"}
    if text or missing:
        with _CACHE_LOCK:
            cached = _load_cache()
            if cached.get("voices"):
                licenses = cached.get("licenses") if isinstance(cached.get("licenses"), dict) else {}
                licenses[str(voice["id"])] = result
                cached["licenses"] = licenses
                _save_cache(cached)
    return result


def entry(voice_id: str) -> Optional[Dict[str, Any]]:
    return next((v for v in catalog() if v["id"] == voice_id), None)


def installed() -> List[str]:
    return sorted(neural.Neural()._folders())


def is_installed(voice_id: str) -> bool:
    return voice_id in installed()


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
