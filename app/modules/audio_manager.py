import math
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app import paths
from app.modules import audio_capture, logging_manager as logm

_LOGGER = logm.get_logger(__name__)


def _use_bundled_portaudio() -> None:
    bundled = Path(getattr(sys, "_MEIPASS", "")) / "libportaudio.so.2"
    if not (sys.platform.startswith("linux") and paths.is_frozen() and bundled.exists()):
        return
    import ctypes.util

    original = ctypes.util.find_library

    def _find_library(name: str) -> Optional[str]:
        found = original(name)
        if found is None and name == "portaudio":
            return str(bundled)
        return found

    ctypes.util.find_library = _find_library


_use_bundled_portaudio()

try:
    import numpy
except ImportError:
    numpy = None

try:
    import sounddevice
except (ImportError, OSError):
    _LOGGER.exception("sounddevice is unavailable, microphone input disabled")
    sounddevice = None


@dataclass
class AudioDevice:
    device_id: Optional[int]
    name: str
    hostapi: Optional[int] = None
    is_output: bool = False


@dataclass
class HostAPI:
    index: int
    name: str


NOISE_ALGORITHMS = ("adaptive", "fixed")
_LINUX_PREFERRED = ("pipewire", "pulse", "default", "sysdefault")


def log_environment() -> None:
    """Write the audio setup to the log; essential for remote microphone issues."""
    if sounddevice is None:
        _LOGGER.warning("Audio: sounddevice unavailable")
        return
    try:
        _LOGGER.info("Audio: %s", sounddevice.get_portaudio_version()[1])
        for api in list_host_apis():
            names = [d.name for d in list_audio_devices(api.index) if d.device_id is not None and not d.is_output]
            _LOGGER.info("Audio: host API %s: %s inputs %s", api.name, len(names), names)
    except Exception:
        _LOGGER.exception("Audio: failed to describe devices")


def list_host_apis() -> List[HostAPI]:
    apis = []
    if sounddevice is None:
        return apis
    try:
        for idx, info in enumerate(sounddevice.query_hostapis()):
            apis.append(HostAPI(index=idx, name=info.get("name", f"API {idx}")))
    except Exception:
        pass
    return apis


def list_audio_devices(host_api_index: Optional[int] = None) -> List[AudioDevice]:
    devices = [AudioDevice(device_id=None, name="Default")]
    if sounddevice is None:
        return devices
    try:
        all_devices = list(sounddevice.query_devices())

        for idx, info in enumerate(all_devices):
            if info.get("max_input_channels", 0) > 0:
                api_idx = info.get("hostapi")
                if host_api_index is not None and api_idx != host_api_index:
                    continue
                devices.append(
                    AudioDevice(
                        device_id=idx,
                        name=info.get("name", f"Input {idx}"),
                        hostapi=api_idx,
                    )
                )

        if sys.platform.startswith("linux"):
            inputs = devices[1:]
            inputs.sort(key=lambda d: _LINUX_PREFERRED.index(d.name) if d.name in _LINUX_PREFERRED else len(_LINUX_PREFERRED))
            devices[1:] = inputs

        for idx, info in enumerate(all_devices):
            if info.get("max_output_channels", 0) > 0:
                api_idx = info.get("hostapi")
                if host_api_index is not None and api_idx != host_api_index:
                    continue
                devices.append(
                    AudioDevice(
                        device_id=idx,
                        name=info.get("name", f"Output {idx}"),
                        hostapi=api_idx,
                        is_output=True,
                    )
                )
    except Exception:
        return devices
    return devices


SOURCE_KINDS = ("mic", "system", "app", "tts")
SILENCE_AFTER = 0.35


def _apply_fixed_gate(level: float, threshold: float) -> float:
    if level <= threshold:
        return 0.0
    adjusted = (level - threshold) * 100.0 / max(100.0 - threshold, 1.0)
    return max(min(adjusted, 100.0), 0.0)


def _apply_compressor(level: float, threshold: float, ratio: float) -> float:
    if level <= threshold:
        return level
    excess = level - threshold
    compressed = threshold + excess / max(ratio, 1.0)
    return max(min(compressed, 100.0), 0.0)


def _clamp(value: Any, low: float, high: float, default: float) -> float:
    try:
        return max(low, min(float(value), high))
    except (TypeError, ValueError):
        return default


def level_of(block) -> float:
    """Loudness of a block of samples on the app's 0..100 scale (-60 dB .. 0 dB)."""
    rms = float(numpy.sqrt(numpy.mean(numpy.square(block)))) if block is not None and len(block) else 0.0
    if not math.isfinite(rms):
        return 0.0
    db = 20 * math.log10(max(rms, 1e-7))
    return max(min((db + 60) / 60 * 100, 100), 0)


def _open_input_stream(device: Optional[int], callback):
    error: Optional[Exception] = None
    for channels in (1, 2):
        try:
            stream = sounddevice.InputStream(device=device, channels=channels, callback=callback)
            stream.start()
            return stream
        except sounddevice.PortAudioError as exc:
            error = exc
    raise error


def _output_only(device_id: Optional[int]) -> Optional[str]:
    """Name of an output device picked as a microphone in older versions, else None."""
    if device_id is None or sounddevice is None:
        return None
    try:
        info = sounddevice.query_devices(device_id)
    except Exception:
        return None
    if info.get("max_input_channels", 0) == 0 and info.get("max_output_channels", 0) > 0:
        return info.get("name")
    return None


class AudioSource:
    """One sound input: a microphone, the system output, one program, or the TTS voice.
    Captures push blocks of samples into feed(); volume() is the processed level."""

    def __init__(self, name: str) -> None:
        self.name = name
        self._lock = threading.Lock()
        self._volume = 0.0
        self._noise_floor = 0.0
        self._smoothed = 0.0
        self._last_block = 0.0
        self.noise_suppression = False
        self.noise_algorithm = "adaptive"
        self.noise_threshold = 15.0
        self.compressor_enabled = False
        self.compressor_threshold = 60.0
        self.compressor_ratio = 4.0
        self.kind = "mic"
        self.device: Optional[int] = None
        self.target = ""
        self.error: Optional[str] = None
        self._capture = None

    def configure(self, profile: Dict[str, Any]) -> None:
        with self._lock:
            self.noise_suppression = bool(profile.get("unnoised", False))
            algorithm = profile.get("noise-algorithm", "adaptive")
            self.noise_algorithm = algorithm if algorithm in NOISE_ALGORITHMS else "adaptive"
            self.noise_threshold = _clamp(profile.get("noise-threshold", 15.0), 0.0, 100.0, 15.0)
            self.compressor_enabled = bool(profile.get("compressor-enabled", False))
            self.compressor_threshold = _clamp(profile.get("compressor-threshold", 60.0), 0.0, 100.0, 60.0)
            self.compressor_ratio = _clamp(profile.get("compressor-ratio", 4.0), 1.0, 20.0, 4.0)

    def feed(self, block) -> None:
        level = level_of(block)
        with self._lock:
            if self.noise_suppression:
                if self.noise_algorithm == "fixed":
                    level = _apply_fixed_gate(level, self.noise_threshold)
                else:
                    self._update_noise_floor(level)
                    level = _apply_fixed_gate(level, self._noise_floor + 6.0)
            if self.compressor_enabled:
                level = _apply_compressor(level, self.compressor_threshold, self.compressor_ratio)
            alpha = 0.6 if level > self._smoothed else 0.85
            self._smoothed = alpha * self._smoothed + (1 - alpha) * level
            self._volume = self._smoothed
            self._last_block = time.monotonic()

    def _update_noise_floor(self, level: float) -> None:
        if self._noise_floor == 0.0:
            self._noise_floor = level
            return
        capped = min(level, self._noise_floor + 8.0)
        alpha = 0.7 if capped < self._noise_floor else (0.97 if capped > self._noise_floor else 0.9)
        self._noise_floor = max(min(alpha * self._noise_floor + (1 - alpha) * capped, 80.0), 0.0)

    def volume(self) -> float:
        with self._lock:
            if self.kind != "mic" and self._last_block and time.monotonic() - self._last_block > SILENCE_AFTER:
                self._smoothed = 0.0
                self._volume = 0.0
            if not math.isfinite(self._volume):
                self._volume = self._smoothed = 0.0
            return self._volume

    def set_volume(self, level: float) -> None:
        if not math.isfinite(level):
            level = 0.0
        with self._lock:
            self._volume = level
            self._smoothed = level
            self._last_block = time.monotonic()

    def start(self, kind: str = "mic", device: Optional[int] = None, target: str = "") -> None:
        self.stop()
        with self._lock:
            self.kind = kind if kind in SOURCE_KINDS else "mic"
            self.device = device
            self.target = target or ""
            self.error = None
            self._noise_floor = 0.0
            self._smoothed = 0.0
            self._volume = 0.0
            self._last_block = 0.0
        if self.kind == "tts":
            _TTS_SOURCES.add(self)
            return
        if self.kind == "mic":
            legacy_output = _output_only(device)
            if legacy_output is None or not audio_capture.supported()["system"]:
                self._start_mic(device)
                return
            self.kind, self.target = "system", legacy_output
        if numpy is None:
            self.error = "unavailable"
            return
        try:
            if self.kind == "system":
                self._capture = audio_capture.open_system(self.target, self.feed)
            else:
                self._capture = audio_capture.open_app(self.target, self.feed)
        except Exception as error:
            _LOGGER.warning("Audio source %s (%s %s) failed: %s", self.name, self.kind, self.target, error)
            self._capture = None
            self.error = "failed"

    def _start_mic(self, device_id: Optional[int]) -> None:
        if sounddevice is None or numpy is None:
            self.error = "unavailable"
            return

        def callback(indata, frames, time_info, status):
            if not status:
                self.feed(indata)

        try:
            self._capture = _open_input_stream(device_id, callback)
        except Exception:
            _LOGGER.exception("Failed to open input device %s", device_id)
            self._capture = None
            if device_id is not None:
                try:
                    self._capture = _open_input_stream(None, callback)
                    self.error = "fallback"
                except Exception:
                    _LOGGER.exception("Failed to open default input device")
                    self._capture = None
            if self._capture is None:
                self.error = "failed"

    def status(self) -> Optional[str]:
        capture = self._capture
        if self.error is None and capture is not None and getattr(capture, "waiting", False):
            return "waiting"
        return self.error

    def stop(self) -> None:
        _TTS_SOURCES.discard(self)
        capture, self._capture = self._capture, None
        if capture is not None:
            try:
                capture.stop()
                if hasattr(capture, "close"):
                    capture.close()
            except Exception:
                _LOGGER.exception("Failed to close audio source %s", self.name)
        with self._lock:
            self._volume = 0.0
            self._smoothed = 0.0


def source_spec(profile: Dict[str, Any]) -> Tuple[str, Optional[int], str]:
    """(kind, microphone device, target) of a sound profile."""
    kind = profile.get("source", "mic")
    kind = kind if kind in SOURCE_KINDS else "mic"
    if kind == "system":
        return kind, None, str(profile.get("output-device") or "")
    if kind == "app":
        return kind, None, str(profile.get("app") or "")
    return kind, profile.get("microphone"), ""


_TTS_SOURCES: set = set()
main = AudioSource("main")
tts = AudioSource("tts")
tts.kind = "tts"
_TTS_SOURCES.add(tts)


def feed_tts(block) -> None:
    """The voice reading chat aloud: every source of kind "tts" hears it."""
    for source in list(_TTS_SOURCES):
        source.feed(block)


def get_current_volume() -> float:
    return main.volume()


def set_noise_suppression(enabled: bool) -> None:
    main.noise_suppression = bool(enabled)


def set_noise_algorithm(name: str) -> None:
    main.noise_algorithm = name if name in NOISE_ALGORITHMS else "adaptive"


def set_noise_threshold(value: float) -> None:
    main.noise_threshold = _clamp(value, 0.0, 100.0, 15.0)


def set_compressor(enabled: bool) -> None:
    main.compressor_enabled = bool(enabled)


def set_compressor_threshold(value: float) -> None:
    main.compressor_threshold = _clamp(value, 0.0, 100.0, 60.0)


def set_compressor_ratio(value: float) -> None:
    main.compressor_ratio = _clamp(value, 1.0, 20.0, 4.0)


def start_monitor(device_id: Optional[int] = None) -> None:
    main.start("mic", device_id)


def start_source(profile: Dict[str, Any]) -> None:
    kind, device, target = source_spec(profile)
    if kind == "mic":
        start_monitor(device)
    else:
        main.start(kind, device, target)


def stop_monitor() -> None:
    main.stop()


def get_monitor_error() -> Optional[str]:
    """None when the source works, "fallback" when the default microphone is used instead,
    "waiting" while the chosen program is not running, "failed"/"unavailable" when there is
    no input at all."""
    return main.status()


def get_selected_device() -> Optional[int]:
    return main.device
