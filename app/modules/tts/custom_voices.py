"""Voices the user brings: a Piper model (.onnx with its .onnx.json), a ready sherpa-onnx folder, or a .pgvoice file.

Everything is unpacked with size limits into a temporary folder and only the files that belong to a voice are kept.
A raw Piper model is made readable by the speech engine here: the phoneme table becomes tokens.txt and the model
information the engine expects is appended to the .onnx file. The new voice is test-spoken before it is kept."""
import json
import os
import re
import shutil
import tarfile
import tempfile
import time
import unicodedata
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.modules.tts import neural
from app.modules.tts.voices_store import VoiceError

FORMAT = 1
MANIFEST = "voice.json"
EXTENSION = ".pgvoice"
MARK = "custom.json"
MODEL = "model.onnx"
MAX_MODEL = 400 << 20
MAX_TEXT = 4 << 20
MAX_FILES = 400
TEXT_LIMIT = 200
CARD_FILES = ("MODEL_CARD", "LICENSE", "LICENSE.txt", "LICENSE.md", "README", "README.md", "README.txt")
TEST_PHRASE = "Test."
LANGUAGE_NAMES = {"ar": "Arabic", "bg": "Bulgarian", "ca": "Catalan", "cs": "Czech", "da": "Danish", "de": "German",
                  "el": "Greek", "en": "English", "es": "Spanish", "fa": "Persian", "fi": "Finnish", "fr": "French",
                  "hi": "Hindi", "hu": "Hungarian", "id": "Indonesian", "is": "Icelandic", "it": "Italian",
                  "ka": "Georgian", "kk": "Kazakh", "ko": "Korean", "lt": "Lithuanian", "lv": "Latvian",
                  "nl": "Dutch", "no": "Norwegian", "pl": "Polish", "pt": "Portuguese", "ro": "Romanian",
                  "ru": "Russian", "sk": "Slovak", "sl": "Slovenian", "sr": "Serbian", "sv": "Swedish",
                  "sw": "Swahili", "tr": "Turkish", "uk": "Ukrainian", "vi": "Vietnamese", "zh": "Chinese"}


def _varint(value: int) -> bytes:
    out = bytearray()
    while True:
        piece = value & 0x7F
        value >>= 7
        out.append(piece | (0x80 if value else 0))
        if not value:
            return bytes(out)


def _entry(key: str, value: str) -> bytes:
    k, v = key.encode("utf-8"), value.encode("utf-8")
    body = b"\x0a" + _varint(len(k)) + k + b"\x12" + _varint(len(v)) + v
    return b"\x72" + _varint(len(body)) + body


def has_engine_info(model: Path) -> bool:
    with open(model, "rb") as source:
        source.seek(0, os.SEEK_END)
        source.seek(max(0, source.tell() - 16384))
        tail = source.read()
    return b"model_type" in tail and b"vits" in tail


def append_engine_info(model: Path, info: Dict[str, Any]) -> None:
    with open(model, "ab") as target:
        for key, value in info.items():
            target.write(_entry(key, str(value)))


def tokens_from(config: Dict[str, Any]) -> str:
    table = config.get("phoneme_id_map")
    if not isinstance(table, dict) or not table:
        raise VoiceError("unsupported", "no phoneme table")
    lines = []
    for symbol, ids in table.items():
        if not isinstance(symbol, str) or not isinstance(ids, list) or not ids or not isinstance(ids[0], int) \
                or not symbol or "\n" in symbol:
            raise VoiceError("unsupported", "bad phoneme table")
        if len(symbol) == 1:
            lines.append(f"{symbol} {ids[0]}")
    return "\n".join(lines) + "\n"


def _clean(text: Any, limit: int = TEXT_LIMIT) -> str:
    return " ".join(str(text or "").split())[:limit]


def _slug(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "_", plain.lower()).strip("_")[:40]


def _language(config: Dict[str, Any], manifest: Dict[str, Any], stem: str) -> str:
    for candidate in (manifest.get("language"), (config.get("language") or {}).get("code") if isinstance(
            config.get("language"), dict) else "", stem.split("-")[0]):
        text = str(candidate or "").replace("-", "_")
        if re.fullmatch(r"[a-z]{2,3}(_[A-Z]{2})?", text):
            return text
    voice = str((config.get("espeak") or {}).get("voice") or "").replace("-", "_").split("_")
    if voice and re.fullmatch(r"[a-z]{2,3}", voice[0]):
        return voice[0] + (f"_{voice[1].upper()}" if len(voice) > 1 and len(voice[1]) == 2 else "")
    return "und"


def _title_of(stem: str) -> str:
    parts = stem.replace("_", " ").split("-")
    if len(parts) > 1 and re.fullmatch(r"[a-z]{2,3}( [A-Z]{2})?", parts[0]):
        parts = parts[1:]
    if len(parts) > 1 and parts[-1].replace(" ", "_") in ("x_low", "low", "medium", "high"):
        parts = parts[:-1]
    return " ".join(parts)


def _copy_limited(source, target: Path, limit: int) -> None:
    written = 0
    with open(target, "wb") as out:
        while True:
            chunk = source.read(1 << 16)
            if not chunk:
                return
            written += len(chunk)
            if written > limit:
                raise VoiceError("unsafe", "file too large")
            out.write(chunk)


def _wanted(name: str) -> Optional[Tuple[str, int]]:
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    low = base.lower()
    if low.endswith(".onnx.json"):
        return "config", MAX_TEXT
    if low.endswith(".onnx"):
        return "model", MAX_MODEL
    if low == "tokens.txt":
        return "tokens", MAX_TEXT
    if low == MANIFEST:
        return "manifest", MAX_TEXT
    if base in CARD_FILES:
        return "card", 1 << 18
    return None


def _unpack_zip(path: Path, into: Path) -> None:
    try:
        with zipfile.ZipFile(path) as archive:
            members = archive.infolist()
            if len(members) > MAX_FILES:
                raise VoiceError("unsafe", "too many files")
            for member in members:
                if member.is_dir():
                    continue
                name = member.filename.replace("\\", "/")
                if name.startswith("/") or ".." in name.split("/") or ((member.external_attr >> 16) & 0o170000) == 0o120000:
                    raise VoiceError("unsafe", "bad path")
                kind = _wanted(name)
                if kind is None or member.file_size > kind[1]:
                    continue
                with archive.open(member) as source:
                    _copy_limited(source, into / (kind[0] + "__" + name.rsplit("/", 1)[-1]), kind[1])
    except (zipfile.BadZipFile, OSError) as error:
        raise VoiceError("unsupported", str(error))


def _unpack_tar(path: Path, into: Path) -> None:
    try:
        with tarfile.open(path, "r:*") as archive:
            count = 0
            for member in archive:
                count += 1
                if count > MAX_FILES:
                    raise VoiceError("unsafe", "too many files")
                name = member.name.replace("\\", "/")
                if name.startswith("/") or ".." in name.split("/"):
                    raise VoiceError("unsafe", "bad path")
                if not member.isfile():
                    if member.issym() or member.islnk() or member.isdev():
                        raise VoiceError("unsafe", "link or device")
                    continue
                kind = _wanted(name)
                if kind is None or member.size > kind[1]:
                    continue
                source = archive.extractfile(member)
                if source is not None:
                    _copy_limited(source, into / (kind[0] + "__" + name.rsplit("/", 1)[-1]), kind[1])
    except (tarfile.TarError, OSError, EOFError) as error:
        raise VoiceError("unsupported", str(error))


def _collect_folder(path: Path, into: Path, depth: int = 0) -> None:
    for item in sorted(path.iterdir()):
        if item.is_dir() and depth < 2 and item.name != neural.SHARED_DATA:
            _collect_folder(item, into, depth + 1)
        elif item.is_file() and not item.is_symlink():
            kind = _wanted(item.name)
            if kind is not None and item.stat().st_size <= kind[1]:
                shutil.copyfile(item, into / (kind[0] + "__" + item.name))


def gather(source: Path, into: Path) -> None:
    low = source.name.lower()
    if source.is_dir():
        _collect_folder(source, into)
    elif low.endswith((".zip", EXTENSION)):
        _unpack_zip(source, into)
    elif low.endswith((".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz2", ".tar.xz")):
        _unpack_tar(source, into)
    elif low.endswith(".onnx"):
        for sibling in (source, source.with_name(source.name + ".json"), source.with_name("tokens.txt"),
                        source.with_name(MANIFEST), source.with_name("MODEL_CARD")):
            kind = _wanted(sibling.name)
            if sibling.is_file() and kind is not None and sibling.stat().st_size <= kind[1]:
                shutil.copyfile(sibling, into / (kind[0] + "__" + sibling.name))
    else:
        raise VoiceError("unsupported", "unknown file type")


def _find(folder: Path, kind: str) -> List[Path]:
    return sorted(p for p in folder.iterdir() if p.name.startswith(kind + "__"))


def _json(path: Optional[Path]) -> Dict[str, Any]:
    if path is None:
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise VoiceError("unsupported", f"unreadable {path.name}")
    return data if isinstance(data, dict) else {}


def import_voice(source: Path, name: str = "") -> str:
    source = Path(source)
    if not source.exists():
        raise VoiceError("unsupported", "no such file")
    root = neural.voices_dir()
    try:
        root.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise VoiceError("disk", str(error))
    scratch = Path(tempfile.mkdtemp(prefix=".custom-", dir=root))
    try:
        gather(source, scratch)
        voice_id = _build(scratch, source, name)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    return voice_id


def _build(scratch: Path, source: Path, wanted_name: str) -> str:
    models = _find(scratch, "model")
    if not models:
        raise VoiceError("unsupported", "no model file")
    model = max(models, key=lambda p: p.stat().st_size)
    configs = _find(scratch, "config")
    config_path = next((c for c in configs if c.name.endswith(model.name.split("__", 1)[1] + ".json")), configs[0] if configs else None)
    config = _json(config_path)
    manifest = _json(next(iter(_find(scratch, "manifest")), None))
    tokens_path = next(iter(_find(scratch, "tokens")), None)
    converted = False

    if tokens_path is None:
        if not config:
            raise VoiceError("unsupported", "no .onnx.json next to the model")
        if str(config.get("phoneme_type") or "espeak") != "espeak":
            raise VoiceError("phonemizer", str(config.get("phoneme_type")))
        tokens_path = scratch / "tokens__tokens.txt"
        tokens_path.write_text(tokens_from(config), encoding="utf-8")
        converted = True
    if not has_engine_info(model):
        if not config:
            raise VoiceError("unsupported", "the model has no engine information and no .onnx.json")
        espeak = str((config.get("espeak") or {}).get("voice") or "")
        if not espeak:
            raise VoiceError("unsupported", "no espeak voice in .onnx.json")
        stem = model.name.split("__", 1)[1][:-5]
        language = _language(config, manifest, stem)
        append_engine_info(model, {
            "model_type": "vits", "comment": "piper", "language": LANGUAGE_NAMES.get(language.split("_")[0], language),
            "voice": espeak, "has_espeak": 1, "n_speakers": int(config.get("num_speakers") or 1),
            "sample_rate": int((config.get("audio") or {}).get("sample_rate") or 22050)})
        converted = True

    stem = model.name.split("__", 1)[1][:-5]
    title = _clean(wanted_name or manifest.get("name") or _title_of(stem))
    language = _language(config, manifest, stem)
    slug = _slug(title) or "voice"
    root = neural.voices_dir()
    voice_id = f"{language}-{slug}-custom"
    suffix = 1
    while (root / voice_id).exists():
        suffix += 1
        voice_id = f"{language}-{slug}_{suffix}-custom"

    license_text = _clean(manifest.get("license")) or "Unknown (added by the user)"
    folder = root / f".{voice_id}.new"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir()
    try:
        shutil.copyfile(model, folder / MODEL)
        shutil.copyfile(tokens_path, folder / "tokens.txt")
        card = next((c for c in _find(scratch, "card") if c.name.endswith("MODEL_CARD")), None)
        if card is not None:
            shutil.copyfile(card, folder / "MODEL_CARD")
        else:
            (folder / "MODEL_CARD").write_text(
                f"# Model card for {title}\n\n* Language: {language}\n* License: {license_text}\n"
                f"* Author: {_clean(manifest.get('author'))}\n", encoding="utf-8")
        for extra in _find(scratch, "card"):
            base = extra.name.split("__", 1)[1]
            if base != "MODEL_CARD":
                shutil.copyfile(extra, folder / base)
        (folder / MARK).write_text(json.dumps({
            "name": title, "language": language, "source": _clean(source.name), "converted": converted,
            "author": _clean(manifest.get("author")), "description": _clean(manifest.get("description"), 600),
            "added": int(time.time())}, ensure_ascii=False), encoding="utf-8")
        os.replace(folder, root / voice_id)
    except OSError as error:
        shutil.rmtree(folder, ignore_errors=True)
        raise VoiceError("disk", str(error))

    from app.modules.tts import engines

    engines.refresh("neural")
    try:
        engines.ENGINES["neural"].synthesize(TEST_PHRASE, f"neural:{voice_id}", 1.0, 1.0)
    except Exception as error:
        engines.ENGINES["neural"].unload()
        shutil.rmtree(root / voice_id, ignore_errors=True)
        engines.refresh("neural")
        raise VoiceError("model", str(error))
    return voice_id


def info(voice_id: str) -> Optional[Dict[str, Any]]:
    mark = neural.voices_dir() / voice_id / MARK
    try:
        data = json.loads(mark.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def is_custom(voice_id: str) -> bool:
    return info(voice_id) is not None


def export_voice(voice_id: str, target: Path) -> Path:
    folder = neural.voices_dir() / voice_id
    if not folder.is_dir():
        raise VoiceError("unsupported", "no such voice")
    mark = info(voice_id) or {}
    from app.modules.tts import voices_store

    license_text = voices_store.license_of({"id": voice_id}, allow_network=False)["license"]
    manifest = {"format": FORMAT, "name": mark.get("name") or neural.Neural._title(voice_id),
                "language": mark.get("language") or neural.language_of(voice_id), "license": license_text,
                "author": mark.get("author") or "", "description": mark.get("description") or ""}
    target = Path(target)
    if target.suffix.lower() != EXTENSION:
        target = target.with_suffix(EXTENSION)
    model = neural.Neural._model_file(folder)
    if model is None:
        raise VoiceError("unsupported", "the voice has no model")
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(MANIFEST, json.dumps(manifest, ensure_ascii=False, indent=1))
        archive.write(model, MODEL)
        archive.write(folder / "tokens.txt", "tokens.txt")
        if (folder / "MODEL_CARD").is_file():
            archive.write(folder / "MODEL_CARD", "MODEL_CARD")
    return target
