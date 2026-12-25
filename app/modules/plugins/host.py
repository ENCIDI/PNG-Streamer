"""Plugins: small programs the app starts as its own child processes. They add events
(triggers on the event canvas), actions (canvas actions) and voices. A plugin that
crashes or hangs is restarted after a pause and never takes the app down.

Where they come from: app/plugins/ (shipped with the app), data/plugins/ (installed
from .pgx files) and folders loaded by hand for development."""
import base64
import itertools
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional

from app import paths
from app.modules import logging_manager as logm, safe_zip, secrets_store, storage_manager as sm
from app.modules.events import nodes
from app.modules.events.actions import actions
from app.modules.events.bus import bus
from app.modules.events.event import make_event, make_user
from app.modules.numbers import finite

_LOGGER = logm.get_logger(__name__)

API = 1
EXTENSION = ".pgx"
CALL_TIMEOUT = 5.0
PING_EVERY = 5.0
PING_TIMEOUT = 15.0
MAX_CRASHES = 5
MAX_LINE = 64 << 20
MAX_PACK_FILES = 2000
MAX_PACK_MEMBER = 100 << 20
MAX_PACK_BYTES = 300 << 20
MAX_MANIFEST = 1 << 20
STANDARD_EVENTS = {"donation", "follow", "sub", "resub", "gift", "cheer", "raid", "reward", "chat.message",
                   "chat.command", "stream.online", "stream.offline"}
_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{1,40}$")
SETTING_TYPES = ("text", "secret", "number", "bool", "choice")


def builtin_dir() -> Path:
    return paths.RESOURCES_DIR / "plugins"


def installed_dir() -> Path:
    return paths.DATA_DIR / "plugins"


def read_manifest(folder: Path) -> Optional[Dict[str, Any]]:
    try:
        raw = json.loads((folder / "plugin.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(raw, dict) or not _ID.match(str(raw.get("id", ""))):
        return None
    run = raw.get("run") if isinstance(raw.get("run"), dict) else {}
    if not (isinstance(run.get("python"), str) or isinstance(run.get("command"), list)):
        return None
    settings = []
    for item in raw.get("settings") or []:
        if isinstance(item, dict) and re.match(r"^[a-z_][a-z0-9_]{0,40}$", str(item.get("id", ""))) \
                and item.get("type") in SETTING_TYPES:
            settings.append({"id": item["id"], "type": item["type"], "label": item.get("label") or {},
                             "hint": item.get("hint") or {}, "default": item.get("default"),
                             "choices": list(item.get("choices") or [])})
    return {"id": raw["id"], "name": raw.get("name") or {}, "description": raw.get("description") or {},
            "version": str(raw.get("version") or "0"), "api": int(raw.get("api") or 1),
            "buttons": [b for b in raw.get("buttons") or [] if isinstance(b, dict) and b.get("action")],
            "author": str(raw.get("author") or ""), "homepage": str(raw.get("homepage") or ""),
            "permissions": [str(p) for p in raw.get("permissions") or []], "run": run, "settings": settings,
            "folder": str(folder)}


def _dicts(value: Any) -> List[Dict[str, Any]]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _standard(declared: Dict[str, Any]) -> str:
    value = declared.get("standard")
    return value if isinstance(value, str) and value in STANDARD_EVENTS else ""


def localized(value: Any, language: str = "") -> str:
    if isinstance(value, str):
        return value
    if not isinstance(value, dict):
        return ""
    if not language:
        from app.ui import i18n

        language = i18n.get_language()
    return str(value.get(language) or value.get("en") or next(iter(value.values()), ""))


class PluginProcess:
    """One running plugin: its process, its calls in flight, what it registered."""

    def __init__(self, manager: "Plugins", manifest: Dict[str, Any]) -> None:
        self.manager = manager
        self.manifest = manifest
        self.id = manifest["id"]
        self.status = "stopped"
        self.detail = ""
        self.log: List[str] = []
        self.registered: Dict[str, Any] = {"events": [], "actions": [], "tts": False}
        self._process: Optional[subprocess.Popen] = None
        self._lock = threading.Lock()
        self._calls: Dict[int, Dict[str, Any]] = {}
        self._ids = itertools.count(1)
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._crashes: List[float] = []
        self._last_pong = 0.0

    def start(self) -> None:
        self._stop.clear()
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._supervise, name=f"plugin-{self.id}", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        process = self._process
        if process is not None and process.poll() is None:
            try:
                self._write({"type": "stop"})
                process.wait(3)
            except Exception:
                pass
            if process.poll() is None:
                process.kill()
        if self._thread is not None:
            self._thread.join(5)
        self._thread = None
        self.manager.unregister(self)
        self._set("stopped")

    def _set(self, status: str, detail: str = "") -> None:
        self.status, self.detail = status, detail
        self.manager.changed()

    def note(self, line: str) -> None:
        self.log.append(time.strftime("%H:%M:%S ") + line.rstrip()[:500])
        del self.log[:-300]

    def _command(self) -> List[str]:
        run = self.manifest["run"]
        folder = Path(self.manifest["folder"])
        if "python" in run:
            if getattr(sys, "frozen", False):
                return [sys.executable, "--plugin-host", str(folder)]
            main = Path(__file__).resolve().parents[3] / "main.py"
            return [sys.executable, str(main), "--plugin-host", str(folder)]
        command = [str(part) for part in run["command"]]
        if command and (folder / command[0]).exists():
            command[0] = str(folder / command[0])
        return command

    def _supervise(self) -> None:
        delay = 1.0
        while not self._stop.is_set():
            started = time.monotonic()
            try:
                self._run_once()
            except Exception as error:
                self.note(f"host error: {error}")
                _LOGGER.exception("Plugin %s failed to run", self.id)
            self.manager.unregister(self)
            self._fail_calls()
            if self._stop.is_set():
                break
            now = time.monotonic()
            self._crashes = [t for t in self._crashes if now - t < 600] + [now]
            if len(self._crashes) >= MAX_CRASHES:
                self._set("crashed", self.detail)
                _LOGGER.warning("Plugin %s keeps crashing; it stays off until it is started again", self.id)
                return
            if now - started > 60:
                delay = 1.0
            self._set("restarting", self.detail)
            if self._stop.wait(delay):
                break
            delay = min(delay * 2, 60.0)

    def _run_once(self) -> None:
        env = dict(os.environ)
        env["PNGS_PLUGIN_ENTRY"] = self.manifest["run"].get("python", "main.py") if isinstance(
            self.manifest["run"].get("python"), str) else "main.py"
        env["PYTHONIOENCODING"] = "utf-8"
        data_dir = paths.DATA_DIR / "plugin_data" / self.id
        data_dir.mkdir(parents=True, exist_ok=True)
        env["PNGS_PLUGIN_DATA"] = str(data_dir)
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        self._set("starting")
        self._process = subprocess.Popen(self._command(), cwd=self.manifest["folder"], stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
                                         creationflags=flags)
        threading.Thread(target=self._read_errors, args=(self._process,), daemon=True).start()
        self._last_pong = time.monotonic()
        watchdog = threading.Thread(target=self._watch, args=(self._process,), daemon=True)
        watchdog.start()
        self._write({"type": "start", "plugin": self.id, "api": API, "settings": self.manager.settings_of(self.id)})
        for raw in self._lines(self._process.stdout):
            try:
                message = json.loads(raw.decode("utf-8", "replace"))
            except (ValueError, RecursionError):
                self.note(raw.decode("utf-8", "replace"))
                continue
            if not isinstance(message, dict):
                continue
            try:
                self._handle(message)
            except Exception:
                _LOGGER.warning("Plugin %s sent a message that could not be handled", self.id, exc_info=True)
        code = self._process.wait()
        if not self._stop.is_set():
            self.note(f"stopped with code {code}")
            self.detail = f"code {code}"

    def _lines(self, stream) -> Iterator[bytes]:
        while True:
            raw = stream.readline(MAX_LINE + 1)
            if not raw:
                return
            if len(raw) > MAX_LINE and not raw.endswith(b"\n"):
                self.note("a message was too long and was dropped")
                while raw and not raw.endswith(b"\n"):
                    raw = stream.readline(MAX_LINE + 1)
                continue
            yield raw

    def _read_errors(self, process: subprocess.Popen) -> None:
        for raw in process.stderr:
            self.note(raw.decode("utf-8", "replace"))

    def _watch(self, process: subprocess.Popen) -> None:
        while process.poll() is None and not self._stop.wait(PING_EVERY):
            if time.monotonic() - self._last_pong > PING_TIMEOUT:
                self.note("no answer to ping: restarting")
                process.kill()
                return
            try:
                self._write({"type": "ping"})
            except Exception:
                return

    def _write(self, message: Dict[str, Any]) -> None:
        process = self._process
        if process is None or process.poll() is not None:
            raise OSError("plugin is not running")
        with self._lock:
            process.stdin.write((json.dumps(message, ensure_ascii=False) + "\n").encode("utf-8"))
            process.stdin.flush()

    def _handle(self, message: Dict[str, Any]) -> None:
        kind = message.get("type")
        if not isinstance(kind, str):
            return
        if kind == "pong":
            self._last_pong = time.monotonic()
        elif kind == "hello":
            self._last_pong = time.monotonic()
        elif kind == "register":
            self.registered = {"events": _dicts(message.get("events")), "actions": _dicts(message.get("actions")),
                               "tts": bool(message.get("tts"))}
            self.manager.register(self)
            self._set("running", self.detail)
        elif kind == "event":
            self.manager.publish(self, message)
        elif kind == "status":
            self._set("running" if message.get("state") != "error" else "error", str(message.get("detail") or ""))
        elif kind == "log":
            self.note(f"[{message.get('level', 'info')}] {message.get('text', '')}")
        elif kind == "result":
            call_id = message.get("call")
            call = self._calls.get(call_id) if isinstance(call_id, int) and not isinstance(call_id, bool) else None
            if call is not None:
                call["result"] = message
                call["done"].set()

    def call(self, message: Dict[str, Any], timeout: float = CALL_TIMEOUT) -> Optional[Dict[str, Any]]:
        call_id = next(self._ids)
        waiter = {"done": threading.Event(), "result": None}
        self._calls[call_id] = waiter
        try:
            self._write({**message, "call": call_id})
            if not waiter["done"].wait(timeout):
                self.note(f"{message.get('type')} {message.get('id', '')} timed out")
                return None
            return waiter["result"]
        except OSError:
            return None
        finally:
            self._calls.pop(call_id, None)

    def _fail_calls(self) -> None:
        for waiter in list(self._calls.values()):
            waiter["done"].set()


class _PluginVoices:
    """A plugin's voices as a speech engine."""

    def __init__(self, process: PluginProcess) -> None:
        self.process = process
        self.id = f"plugin-{process.id}"
        self.name = localized(process.manifest["name"]) or process.id

    def available(self) -> bool:
        return self.process.status == "running"

    def voices(self) -> List[Dict[str, str]]:
        result = self.process.call({"type": "voices"}, timeout=10) or {}
        voices = result.get("value") if result.get("ok") else []
        return [{"id": f"{self.id}:{v.get('id')}", "name": str(v.get("name") or v.get("id")),
                 "language": str(v.get("language") or "")} for v in _dicts(voices)]

    def synthesize(self, text: str, voice: str, rate: float, pitch: float):
        from app.modules.tts.engines import from_wav

        result = self.process.call({"type": "speak", "text": text, "voice": voice.split(":", 1)[-1], "rate": rate,
                                    "pitch": pitch}, timeout=60) or {}
        if not result.get("ok") or not isinstance(result.get("value"), str):
            raise RuntimeError(str(result.get("error") or "the plugin did not speak"))
        return from_wav(base64.b64decode(result["value"]))


class Plugins:
    def __init__(self) -> None:
        self.running: Dict[str, PluginProcess] = {}
        self._listeners: List[Callable[[], None]] = []
        self.revision = 0
        self._lock = threading.Lock()

    def on_change(self, callback: Callable[[], None]) -> None:
        self._listeners.append(callback)

    def off_change(self, callback: Callable[[], None]) -> None:
        if callback in self._listeners:
            self._listeners.remove(callback)

    def changed(self) -> None:
        self.revision += 1
        for callback in list(self._listeners):
            try:
                callback()
            except Exception:
                _LOGGER.exception("Plugin listener failed")

    def _config(self) -> Dict[str, Any]:
        stored = sm.load_settings()["settings"].get("plugins")
        return stored if isinstance(stored, dict) else {}

    def _save_config(self, config: Dict[str, Any]) -> None:
        sm.update_settings({"plugins": config})

    def available(self) -> List[Dict[str, Any]]:
        found: Dict[str, Dict[str, Any]] = {}
        config = self._config()
        sources = [(builtin_dir(), "builtin"), (installed_dir(), "installed")]
        for folder in config.get("_dev", []) if isinstance(config.get("_dev"), list) else []:
            sources.append((Path(folder), "dev"))
        for base, origin in sources:
            candidates = [base] if origin == "dev" else (sorted(p for p in base.iterdir() if p.is_dir())
                                                         if base.exists() else [])
            for folder in candidates:
                manifest = read_manifest(folder)
                if manifest is not None:
                    manifest["origin"] = origin
                    found[manifest["id"]] = manifest
        return sorted(found.values(), key=lambda m: localized(m["name"]).casefold() or m["id"])

    def manifest(self, plugin_id: str) -> Optional[Dict[str, Any]]:
        return next((m for m in self.available() if m["id"] == plugin_id), None)

    def enabled(self, plugin_id: str) -> bool:
        return bool((self._config().get(plugin_id) or {}).get("enabled"))

    def settings_of(self, plugin_id: str) -> Dict[str, Any]:
        manifest = self.manifest(plugin_id) or {"settings": []}
        stored = (self._config().get(plugin_id) or {}).get("settings") or {}
        values = {}
        for item in manifest["settings"]:
            if item["type"] == "secret":
                values[item["id"]] = secrets_store.load(f"plugin:{plugin_id}:{item['id']}") or ""
            else:
                values[item["id"]] = stored.get(item["id"], item["default"])
        return values

    def save_settings(self, plugin_id: str, values: Dict[str, Any]) -> None:
        manifest = self.manifest(plugin_id)
        if manifest is None:
            return
        config = self._config()
        entry = dict(config.get(plugin_id) or {})
        plain = dict(entry.get("settings") or {})
        for item in manifest["settings"]:
            if item["id"] not in values:
                continue
            if item["type"] == "secret":
                if values[item["id"]]:
                    secrets_store.save(f"plugin:{plugin_id}:{item['id']}", str(values[item["id"]]))
                else:
                    secrets_store.delete(f"plugin:{plugin_id}:{item['id']}")
            else:
                plain[item["id"]] = values[item["id"]]
        entry["settings"] = plain
        config[plugin_id] = entry
        self._save_config(config)
        if plugin_id in self.running:
            self.restart(plugin_id)

    def set_enabled(self, plugin_id: str, enabled: bool) -> None:
        config = self._config()
        entry = dict(config.get(plugin_id) or {})
        entry["enabled"] = bool(enabled)
        config[plugin_id] = entry
        self._save_config(config)
        if enabled:
            self._start(plugin_id)
        else:
            self._in_background(self._stop, plugin_id)
        self.changed()

    def _in_background(self, function, *args) -> None:
        """Stopping waits for the plugin to exit, which can take seconds; the window must not wait for it."""
        threading.Thread(target=function, args=args, name="plugin-stop", daemon=True).start()

    def _start(self, plugin_id: str) -> None:
        manifest = self.manifest(plugin_id)
        if manifest is None or manifest["api"] > API:
            return
        with self._lock:
            process = self.running.get(plugin_id)
            if process is None:
                process = self.running[plugin_id] = PluginProcess(self, manifest)
        process.start()

    def _stop(self, plugin_id: str) -> None:
        with self._lock:
            process = self.running.pop(plugin_id, None)
        if process is not None:
            process.stop()

    def run_action(self, plugin_id: str, action_id: str) -> bool:
        process = self.running.get(plugin_id)
        if process is None:
            return False
        result = process.call({"type": "action", "id": action_id, "props": {}, "event": None})
        return bool(result and result.get("ok"))

    def restart(self, plugin_id: str) -> None:
        def again():
            self._stop(plugin_id)
            if self.enabled(plugin_id):
                self._start(plugin_id)
        self._in_background(again)

    def start_all(self) -> None:
        for manifest in self.available():
            if self.enabled(manifest["id"]):
                self._start(manifest["id"])

    def stop_all(self) -> None:
        for plugin_id in list(self.running):
            self._stop(plugin_id)

    def status(self, plugin_id: str) -> str:
        process = self.running.get(plugin_id)
        return process.status if process else "stopped"

    def register(self, process: PluginProcess) -> None:
        self.unregister(process)
        plugin_id = process.id
        for event in process.registered["events"]:
            event_id = str(event.get("id") or "")
            if not event_id or _standard(event):
                continue
            kind = f"plugin.{plugin_id}.{event_id}"
            nodes.register(nodes.NodeType(f"trigger.{kind}", "trigger", outputs=[
                ("exec", "exec"), ("user", "user"), ("name", "text"), ("text", "text"), ("amount", "number"),
                ("data", "any")], event=(kind,), match=lambda p, e, s: True,
                title=localized(event.get("title")) or event_id, plugin=plugin_id))
        for action in process.registered["actions"]:
            action_id = str(action.get("id") or "")
            if not action_id:
                continue
            name = f"plugin.{plugin_id}.{action_id}"
            props = [{"id": str(p.get("id")), "type": p.get("type") if p.get("type") in ("text", "number", "bool", "choice")
                      else "text", "default": p.get("default"),
                      "choices": tuple(p["choices"]) if isinstance(p.get("choices"), list) else (),
                      "label": p.get("label")}
                     for p in _dicts(action.get("props")) if p.get("id")]
            nodes.action(f"action.{name}", name, [("text", "text")], props, plugin=plugin_id)
            nodes.TYPES[f"action.{name}"].title = localized(action.get("title")) or action_id
            actions.register(name, lambda values, event, a=action_id, p=process: self._run_action(p, a, values, event))
        if process.registered["tts"]:
            from app.modules.tts import engines

            engines.register(_PluginVoices(process))
        self.changed()

    def unregister(self, process: PluginProcess) -> None:
        nodes.unregister_plugin(process.id)
        for name in [n for n in actions.names() if n.startswith(f"plugin.{process.id}.")]:
            actions.unregister(name)
        from app.modules.tts import engines

        engines.unregister(f"plugin-{process.id}")

    def _run_action(self, process: PluginProcess, action_id: str, props: Dict[str, Any],
                    event: Optional[Dict[str, Any]]) -> bool:
        safe_event = json.loads(json.dumps(event, default=str)) if event else None
        result = process.call({"type": "action", "id": action_id, "props": props, "event": safe_event})
        return bool(result and result.get("ok"))

    def publish(self, process: PluginProcess, message: Dict[str, Any]) -> None:
        event_id = str(message.get("id") or "")
        declared = next((e for e in process.registered["events"] if e.get("id") == event_id), {})
        kind = _standard(declared) or f"plugin.{process.id}.{event_id}"
        raw_user = message.get("user") if isinstance(message.get("user"), dict) else None
        user = make_user(str(raw_user.get("id", "")), str(raw_user.get("login", "")), str(raw_user.get("name", "")),
                         roles=raw_user.get("roles") or ()) if raw_user else None
        amount = message.get("amount")
        amount = finite(amount, None)
        data = message.get("data") if isinstance(message.get("data"), dict) else {}
        bus.publish(make_event(f"plugin:{process.id}", kind, user, message.get("text"), amount,
                               message.get("currency"), {**data, "plugin": process.id}))

    def install(self, source: Path) -> Optional[Dict[str, Any]]:
        """A .pgx (zip) -> data/plugins/<id>/; stays off until enabled. Paths cannot leave its folder."""
        try:
            with zipfile.ZipFile(source) as pack:
                names = [i.filename for i in safe_zip.validate(pack, MAX_PACK_FILES, MAX_PACK_BYTES, MAX_PACK_MEMBER)]
                prefix = ""
                if "plugin.json" not in names:
                    roots = {n.split("/", 1)[0] for n in names if "/" in n}
                    if len(roots) == 1 and f"{next(iter(roots))}/plugin.json" in names:
                        prefix = next(iter(roots)) + "/"
                raw = json.loads(safe_zip.read_member(pack, prefix + "plugin.json", MAX_MANIFEST).decode("utf-8"))
                plugin_id = str(raw.get("id", "")) if isinstance(raw, dict) else ""
                if not _ID.match(plugin_id):
                    return None
                target = installed_dir() / plugin_id
                with safe_zip.temp_folder(installed_dir(), plugin_id) as temp:
                    safe_zip.extract(pack, temp, MAX_PACK_FILES, MAX_PACK_MEMBER, MAX_PACK_BYTES, prefix)
                    if read_manifest(temp) is None:
                        return None
                    self._stop(plugin_id)
                    shutil.rmtree(target, ignore_errors=True)
                    temp.rename(target)
        except (OSError, KeyError, ValueError, zipfile.BadZipFile):
            _LOGGER.warning("Plugin %s could not be installed", source)
            return None
        self.changed()
        return self.manifest(plugin_id)

    def uninstall(self, plugin_id: str) -> bool:
        manifest = self.manifest(plugin_id)
        if manifest is None or manifest["origin"] == "builtin":
            return False
        self._stop(plugin_id)
        if manifest["origin"] == "installed":
            shutil.rmtree(manifest["folder"], ignore_errors=True)
        config = self._config()
        config.pop(plugin_id, None)
        if manifest["origin"] == "dev":
            config["_dev"] = [f for f in config.get("_dev", []) if Path(f) != Path(manifest["folder"])]
        self._save_config(config)
        for item in manifest["settings"]:
            if item["type"] == "secret":
                secrets_store.delete(f"plugin:{plugin_id}:{item['id']}")
        self.changed()
        return True

    def add_dev_folder(self, folder: Path) -> Optional[Dict[str, Any]]:
        manifest = read_manifest(Path(folder))
        if manifest is None:
            return None
        config = self._config()
        folders = [f for f in config.get("_dev", []) if Path(f) != Path(folder)]
        config["_dev"] = folders + [str(folder)]
        self._save_config(config)
        self.changed()
        return self.manifest(manifest["id"])


plugins = Plugins()
