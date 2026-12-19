"""Speech engines without neural networks: Windows OneCore and SAPI 5 voices (RHVoice
installs as SAPI voices too), and eSpeak NG as a separate program where it is
installed. Plugins can add engines with register().

Every engine returns mono float32 samples and their rate; playing is done by the
app, so the output device, the volume and the avatar's mouth all work the same."""
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from typing import Dict, List, Optional

import numpy

from app.modules import logging_manager as logm
from app.modules.tts import base

_LOGGER = logm.get_logger(__name__)

Audio = base.Audio
from_wav = base.from_wav
Engine = base.Engine


class OneCore(Engine):
    """Windows 10/11 voices through Windows.Media.SpeechSynthesis (Microsoft-signed voices only)."""

    id = "onecore"
    name = "Windows"

    def available(self) -> bool:
        if sys.platform != "win32":
            return False
        try:
            from winrt.windows.media.speechsynthesis import SpeechSynthesizer  # noqa: F401
            return True
        except Exception:
            return False

    def voices(self) -> List[Dict[str, str]]:
        from winrt.windows.media.speechsynthesis import SpeechSynthesizer

        return [{"id": f"onecore:{v.id}", "name": v.display_name, "language": v.language}
                for v in SpeechSynthesizer.all_voices]

    def synthesize(self, text: str, voice: str, rate: float, pitch: float) -> Audio:
        import asyncio

        from winrt.windows.media.speechsynthesis import SpeechSynthesizer
        from winrt.windows.storage.streams import DataReader

        async def run() -> bytes:
            synth = SpeechSynthesizer()
            wanted = voice.split(":", 1)[-1]
            for item in SpeechSynthesizer.all_voices:
                if item.id == wanted:
                    synth.voice = item
                    break
            synth.options.speaking_rate = max(0.5, min(6.0, rate))
            synth.options.audio_pitch = max(0.0, min(2.0, pitch))
            stream = await synth.synthesize_text_to_stream_async(text)
            reader = DataReader(stream.get_input_stream_at(0))
            await reader.load_async(stream.size)
            buffer = bytearray(stream.size)
            reader.read_bytes(buffer)
            return bytes(buffer)

        loop = asyncio.new_event_loop()
        try:
            return from_wav(loop.run_until_complete(run()))
        finally:
            loop.close()


class Sapi(Engine):
    """SAPI 5: the classic Windows voices and anything installed for it (RHVoice, Balabolka voices)."""

    id = "sapi"
    name = "SAPI 5"
    _lock = threading.Lock()

    def available(self) -> bool:
        if sys.platform != "win32":
            return False
        try:
            import comtypes.client  # noqa: F401
            return True
        except Exception:
            return False

    def _voice(self):
        import comtypes
        import comtypes.client

        try:
            comtypes.CoInitialize()
        except OSError:
            pass
        return comtypes.client.CreateObject("SAPI.SpVoice")

    def voices(self) -> List[Dict[str, str]]:
        with self._lock:
            tokens = self._voice().GetVoices()
            found = []
            for index in range(tokens.Count):
                token = tokens.Item(index)
                try:
                    language = _lcid(token.GetAttribute("Language"))
                except Exception:
                    language = ""
                found.append({"id": f"sapi:{token.Id}", "name": token.GetDescription(), "language": language})
            return found

    def synthesize(self, text: str, voice: str, rate: float, pitch: float) -> Audio:
        import comtypes.client
        from xml.sax.saxutils import escape

        with self._lock:
            speaker = self._voice()
            wanted = voice.split(":", 1)[-1]
            tokens = speaker.GetVoices()
            for index in range(tokens.Count):
                if tokens.Item(index).Id == wanted:
                    speaker.Voice = tokens.Item(index)
                    break
            stream = comtypes.client.CreateObject("SAPI.SpMemoryStream")
            fmt = comtypes.client.CreateObject("SAPI.SpAudioFormat")
            fmt.Type = 22
            stream.Format = fmt
            speaker.AudioOutputStream = stream
            speaker.Rate = int(max(-10, min(10, round((rate - 1.0) * 10))))
            middle = int(max(-10, min(10, round((pitch - 1.0) * 10))))
            speaker.Speak(f'<pitch absmiddle="{middle}">{escape(text)}</pitch>', 8)
            raw = bytes(stream.GetData())
        samples = numpy.frombuffer(raw, dtype="<i2").astype(numpy.float32) / 32768.0
        return samples, 22050


def _lcid(value: str) -> str:
    """SAPI gives languages as hex LCIDs ("419;409"): the first one as "ru-RU"."""
    import locale

    try:
        name = locale.windows_locale.get(int(str(value).split(";")[0], 16), "")
    except ValueError:
        return ""
    return name.replace("_", "-")


def script_language(text: str) -> str:
    """A language to fall back to for text a voice could not read (Cyrillic, CJK, Latin)."""
    for char in text:
        code = ord(char)
        if 0x400 <= code <= 0x4FF:
            return "ru"
        if 0x3040 <= code <= 0x30FF:
            return "ja"
        if 0xAC00 <= code <= 0xD7AF:
            return "ko"
        if 0x4E00 <= code <= 0x9FFF:
            return "zh"
    return "en"


class Espeak(Engine):
    """eSpeak NG as a separate program (GPL-3, never linked into the app)."""

    id = "espeak"
    name = "eSpeak NG"

    def _binary(self) -> Optional[str]:
        found = shutil.which("espeak-ng")
        if found:
            return found
        for folder in (os.environ.get("ProgramFiles", ""), os.environ.get("ProgramFiles(x86)", "")):
            candidate = os.path.join(folder, "eSpeak NG", "espeak-ng.exe") if folder else ""
            if candidate and os.path.exists(candidate):
                return candidate
        return None

    def available(self) -> bool:
        return self._binary() is not None

    def voices(self) -> List[Dict[str, str]]:
        try:
            out = subprocess.run([self._binary(), "--voices"], capture_output=True, text=True, timeout=10).stdout
        except (OSError, subprocess.SubprocessError, TypeError):
            return []
        found = []
        for line in out.splitlines()[1:]:
            parts = line.split()
            if len(parts) >= 4:
                found.append({"id": f"espeak:{parts[1]}", "name": f"{parts[3]} ({parts[1]})", "language": parts[1]})
        return found

    def synthesize(self, text: str, voice: str, rate: float, pitch: float) -> Audio:
        handle, path = tempfile.mkstemp(suffix=".wav")
        os.close(handle)
        try:
            subprocess.run([self._binary(), "-v", voice.split(":", 1)[-1] or "en", "-s", str(int(175 * rate)),
                            "-p", str(int(max(0, min(99, 50 * pitch)))), "-w", path, "--stdin"],
                           input=text, text=True, capture_output=True, timeout=30, check=True)
            with open(path, "rb") as f:
                return from_wav(f.read())
        finally:
            try:
                os.remove(path)
            except OSError:
                pass


ENGINES: Dict[str, Engine] = {}
_voices_cache: Dict[str, List[Dict[str, str]]] = {}


def register(engine: Engine) -> None:
    ENGINES[engine.id] = engine
    _voices_cache.pop(engine.id, None)


def refresh(engine_id: str) -> None:
    _voices_cache.pop(engine_id, None)


def unregister(engine_id: str) -> None:
    ENGINES.pop(engine_id, None)
    _voices_cache.pop(engine_id, None)


from app.modules.tts import neural  # noqa: E402

for _engine in (neural.Neural(), OneCore(), Sapi(), Espeak()):
    register(_engine)


def voices(refresh: bool = False) -> List[Dict[str, str]]:
    """Every voice of every engine that works here; ids are "<engine>:<voice>"."""
    found: List[Dict[str, str]] = []
    for engine in list(ENGINES.values()):
        if refresh or engine.id not in _voices_cache:
            try:
                _voices_cache[engine.id] = engine.voices() if engine.available() else []
            except Exception:
                _LOGGER.exception("Listing %s voices failed", engine.id)
                _voices_cache[engine.id] = []
        found += [{**v, "engine": engine.name} for v in _voices_cache[engine.id]]
    return found


CYRILLIC = ("ru", "uk", "be", "bg", "sr", "kk", "mk")


def dominant_script(text: str) -> str:
    counts = {"cyrillic": 0, "latin": 0, "ja": 0, "ko": 0, "zh": 0}
    for char in text:
        code = ord(char)
        if 0x400 <= code <= 0x52F:
            counts["cyrillic"] += 1
        elif char.isascii() and char.isalpha() or 0xC0 <= code <= 0x24F:
            counts["latin"] += 1
        elif 0x3040 <= code <= 0x30FF:
            counts["ja"] += 1
        elif 0xAC00 <= code <= 0xD7AF:
            counts["ko"] += 1
        elif 0x4E00 <= code <= 0x9FFF:
            counts["zh"] += 1
    best = max(counts, key=lambda k: counts[k])
    return best if counts[best] else ""


def _script_languages(script: str) -> tuple:
    return CYRILLIC if script == "cyrillic" else (script,) if script in ("ja", "ko", "zh") else ()


def voice_for(text: str, voice: str) -> str:
    """The chosen voice, or one of the same engine that speaks the message's script when the
    chosen one cannot (a Russian voice given English text, an English voice given Cyrillic)."""
    script = dominant_script(text)
    if not script or not voice:
        return voice
    found = voices()
    current = next((v for v in found if v["id"] == voice), None)
    if current is None:
        return voice
    prefix = current["language"].split("-")[0].lower()
    wanted = _script_languages(script)
    fits = (prefix in wanted) if wanted else (prefix not in CYRILLIC + ("ja", "ko", "zh"))
    if fits:
        return voice
    engine = voice.split(":", 1)[0]
    pool = [v for v in found if v["id"].split(":", 1)[0] == engine] or found
    for candidate in pool:
        other = candidate["language"].split("-")[0].lower()
        if (other in wanted) if wanted else (other == "en"):
            return candidate["id"]
    return voice


def default_voice(language: str = "") -> str:
    found = voices()
    if not found:
        return ""
    prefix = (language or "").split("-")[0].lower()
    same = [v for v in found if v["language"].lower().startswith(prefix)] if prefix else []
    return (same or found)[0]["id"]


def synthesize(text: str, voice: str, rate: float = 1.0, pitch: float = 1.0) -> Audio:
    """Falls back to the first voice that works when the chosen one fails."""
    engine = ENGINES.get(voice.split(":", 1)[0]) if voice else None
    if engine is not None and engine.available():
        try:
            audio = engine.synthesize(text, voice, rate, pitch)
            if len(audio[0]):
                return audio
        except Exception as error:
            _LOGGER.warning("Voice %s failed: %s", voice, error)
    fallback = default_voice(script_language(text))
    if fallback and fallback != voice:
        backup = ENGINES.get(fallback.split(":", 1)[0])
        if backup is not None:
            audio = backup.synthesize(text, fallback, rate, pitch)
            if len(audio[0]):
                return audio
    raise RuntimeError("no voice can speak")
