"""PipeWire / PulseAudio capture through their command line recorders.

System sound: the monitor of a sink (pw-record, or parec on plain PulseAudio).
One program: its output stream node (PipeWire only)."""
import json
import shutil
import subprocess
import threading
from typing import Any, Callable, Dict, List, Optional

import numpy

from app.modules import logging_manager as logm

_LOGGER = logm.get_logger(__name__)

_RATE, _CHANNELS = 48000, 2
_BLOCK = _RATE // 50 * _CHANNELS * 4


def _has(tool: str) -> bool:
    return shutil.which(tool) is not None


def supported() -> Dict[str, bool]:
    pipewire = _has("pw-record") and _has("pw-dump")
    return {"system": pipewire or _has("parec"), "app": pipewire}


def _run(*command: str) -> str:
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=5, check=False).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def _pw_objects() -> List[Dict[str, Any]]:
    try:
        objects = json.loads(_run("pw-dump") or "[]")
    except ValueError:
        return []
    return objects if isinstance(objects, list) else []


def _default_sink() -> str:
    """node.name of the default playback device (pw-record cannot target the default monitor by alias)."""
    objects = _pw_objects()
    for item in objects:
        if item.get("type") != "PipeWire:Interface:Metadata":
            continue
        for entry in item.get("metadata") or []:
            if entry.get("key") == "default.audio.sink":
                value = entry.get("value")
                if isinstance(value, dict) and value.get("name"):
                    return str(value["name"])
    sinks = [n for n in _nodes(objects) if n.get("media.class") == "Audio/Sink"]
    return str(sinks[0].get("node.name", "")) if sinks else ""


def _sink_name(target: str) -> str:
    """A device as the Sound screen stores it (its description) -> its node.name."""
    for node in _pw_nodes():
        if node.get("media.class") == "Audio/Sink" and target in (node.get("node.name"), node.get("node.description")):
            return str(node.get("node.name"))
    return target


def _pw_nodes() -> List[Dict[str, Any]]:
    return _nodes(_pw_objects())


def _nodes(objects: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    nodes = []
    for item in objects:
        if item.get("type") != "PipeWire:Interface:Node":
            continue
        props = (item.get("info") or {}).get("props") or {}
        nodes.append({"id": item.get("id"), **props})
    return nodes


def list_outputs() -> List[Dict[str, str]]:
    if _has("pw-dump"):
        return [{"id": str(n.get("node.name", "")), "name": str(n.get("node.description") or n.get("node.name", ""))}
                for n in _pw_nodes() if n.get("media.class") == "Audio/Sink"]
    found = []
    for line in _run("pactl", "list", "short", "sinks").splitlines():
        parts = line.split("\t")
        if len(parts) > 1:
            found.append({"id": parts[1], "name": parts[1]})
    return found


def _app_key(node: Dict[str, Any]) -> str:
    return str(node.get("application.process.binary") or node.get("application.name") or "")


def list_apps() -> List[Dict[str, Any]]:
    if not _has("pw-dump"):
        return []
    seen: Dict[str, Dict[str, Any]] = {}
    for node in _pw_nodes():
        if node.get("media.class") != "Stream/Output/Audio":
            continue
        key = _app_key(node)
        if key:
            seen.setdefault(key.casefold(), {"app": key, "name": str(node.get("application.name") or key)})
    return sorted(seen.values(), key=lambda a: a["name"].casefold())


class _Recorder:
    """Runs a recorder process that writes raw float32 stereo to stdout and feeds it."""

    def __init__(self, feed: Callable[[Any], None], name: str) -> None:
        self._feed = feed
        self._stop = threading.Event()
        self._process: Optional[subprocess.Popen] = None
        self.waiting = False
        self.error: Optional[str] = None
        self._thread = threading.Thread(target=self._run, name=name, daemon=True)
        self._thread.start()

    def _command(self) -> Optional[List[str]]:
        raise NotImplementedError

    def _still_valid(self) -> bool:
        return True

    def _watch(self, process: subprocess.Popen) -> None:
        """pw-record keeps running when its program goes away (and may get relinked to
        something else): stop it, so the program is looked up again."""
        while process.poll() is None and not self._stop.wait(3.0):
            if not self._still_valid():
                process.terminate()
                return

    def _run(self) -> None:
        while not self._stop.is_set():
            command = self._command()
            if command is None:
                self.waiting = True
                self._stop.wait(2.0)
                continue
            self.waiting = False
            try:
                self._process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                threading.Thread(target=self._watch, args=(self._process,), name="capture-watch", daemon=True).start()
                while not self._stop.is_set():
                    chunk = self._process.stdout.read(_BLOCK)
                    if not chunk:
                        break
                    usable = len(chunk) - len(chunk) % 4
                    self._feed(numpy.frombuffer(chunk[:usable], dtype=numpy.float32))
            except OSError as error:
                self.error = str(error)
                _LOGGER.warning("Sound capture failed: %s", error)
            finally:
                self._kill()
            self._stop.wait(2.0)

    def _kill(self) -> None:
        process, self._process = self._process, None
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(2)
            except subprocess.TimeoutExpired:
                process.kill()

    def stop(self) -> None:
        self._stop.set()
        self._kill()
        self._thread.join(3.0)


def _pw_record(target: str, sink: bool = False) -> List[str]:
    command = ["pw-record", "--target", target, "--format", "f32", "--rate", str(_RATE),
               "--channels", str(_CHANNELS)]
    if sink:
        command += ["-P", "{ stream.capture.sink=true }"]
    return command + ["-"]


class SystemCapture(_Recorder):
    def __init__(self, target: str, feed: Callable[[Any], None]) -> None:
        self.target = target
        super().__init__(feed, "capture-system")

    def _command(self) -> Optional[List[str]]:
        if _has("pw-record"):
            sink = _sink_name(self.target) if self.target else _default_sink()
            return _pw_record(sink, sink=True) if sink else None
        device = (self.target + ".monitor") if self.target else "@DEFAULT_MONITOR@"
        return ["parec", "-d", device, "--format=float32le", f"--rate={_RATE}", f"--channels={_CHANNELS}", "--raw"]


class AppCapture(_Recorder):
    def __init__(self, target: str, feed: Callable[[Any], None]) -> None:
        self.target = target
        super().__init__(feed, "capture-app")

    def _find(self) -> Optional[str]:
        wanted = self.target.casefold()
        for node in _pw_nodes():
            if node.get("media.class") == "Stream/Output/Audio" and _app_key(node).casefold() == wanted:
                return str(node.get("object.serial") or node.get("id"))
        return None

    def _command(self) -> Optional[List[str]]:
        self._serial = self._find()
        return _pw_record(self._serial) if self._serial else None

    def _still_valid(self) -> bool:
        return self._find() == getattr(self, "_serial", None)
