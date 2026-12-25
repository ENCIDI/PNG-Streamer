"""What a Python plugin imports: `from pngstreamer import Plugin`.

    plugin = Plugin()

    @plugin.action("hello", title={"en": "Say hello"}, props=[{"id": "text", "type": "text", "default": "hi"}])
    def hello(props, event):
        plugin.log("info", props["text"])
        return True

    plugin.event_type("donation", standard="donation")

    @plugin.on_start
    def start(settings):
        plugin.emit("donation", user={"name": "Ann"}, amount=5, currency="USD", text="hi")

    plugin.run()

The app talks to the plugin over stdin/stdout, one JSON object per line."""
import json
import os
import sys
from pathlib import Path
import threading
import traceback
from typing import Any, Callable, Dict, List, Optional

API = 1


class Plugin:
    def __init__(self) -> None:
        self.settings: Dict[str, Any] = {}
        self.plugin_id = ""
        self._actions: Dict[str, Dict[str, Any]] = {}
        self._events: Dict[str, Dict[str, Any]] = {}
        self._voices: Optional[Callable[[], List[Dict[str, str]]]] = None
        self._speak: Optional[Callable[[str, str, float, float], bytes]] = None
        self._start: List[Callable[[Dict[str, Any]], None]] = []
        self._stop: List[Callable[[], None]] = []
        self._out = sys.stdout
        self._lock = threading.Lock()
        self.stopping = threading.Event()
        self.data_dir = Path(os.environ.get("PNGS_PLUGIN_DATA") or "data")

    def action(self, action_id: str, title: Optional[Dict[str, str]] = None, props: Optional[List[Dict[str, Any]]] = None):
        def wrap(function):
            self._actions[action_id] = {"id": action_id, "title": title or {}, "props": props or [], "run": function}
            return function
        return wrap

    def event_type(self, event_id: str, title: Optional[Dict[str, str]] = None, standard: str = "",
                   fields: Optional[Dict[str, str]] = None) -> None:
        """standard: publish as one of the app's own event types ("donation", "follow"…) instead of
        plugin.<id>.<event>, so every trigger that knows that type reacts to it."""
        self._events[event_id] = {"id": event_id, "title": title or {}, "standard": standard, "fields": fields or {}}

    def voices(self, function: Callable[[], List[Dict[str, str]]]):
        self._voices = function
        return function

    def speak(self, function: Callable[[str, str, float, float], bytes]):
        """function(text, voice, rate, pitch) -> WAV file bytes."""
        self._speak = function
        return function

    def on_start(self, function: Callable[[Dict[str, Any]], None]):
        self._start.append(function)
        return function

    def on_stop(self, function: Callable[[], None]):
        self._stop.append(function)
        return function

    def send(self, message: Dict[str, Any]) -> None:
        with self._lock:
            self._out.write(json.dumps(message, ensure_ascii=False) + "\n")
            self._out.flush()

    def emit(self, event_id: str, user: Optional[Dict[str, Any]] = None, text: Optional[str] = None,
             amount: Optional[float] = None, currency: Optional[str] = None, **data: Any) -> None:
        self.send({"type": "event", "id": event_id, "user": user, "text": text, "amount": amount,
                   "currency": currency, "data": data})

    def status(self, state: str, detail: str = "") -> None:
        self.send({"type": "status", "state": state, "detail": detail})

    def log(self, level: str, text: str) -> None:
        self.send({"type": "log", "level": level, "text": str(text)[:2000]})

    def _register(self) -> None:
        self.send({"type": "register",
                   "events": [{k: v for k, v in e.items()} for e in self._events.values()],
                   "actions": [{k: v for k, v in a.items() if k != "run"} for a in self._actions.values()],
                   "tts": self._speak is not None})

    def _handle(self, message: Dict[str, Any]) -> None:
        kind = message.get("type")
        if kind == "ping":
            self.send({"type": "pong"})
        elif kind == "start":
            settings = message.get("settings")
            self.settings = settings if isinstance(settings, dict) else {}
            self.plugin_id = str(message.get("plugin") or "")
            self._register()
            for function in self._start:
                threading.Thread(target=self._safe, args=(function, self.settings), daemon=True).start()
        elif kind == "action":
            threading.Thread(target=self._call, args=(message,), daemon=True).start()
        elif kind == "voices":
            threading.Thread(target=self._reply, args=(message, lambda: self._voices() if self._voices else []),
                             daemon=True).start()
        elif kind == "speak":
            import base64

            threading.Thread(target=self._reply, args=(message, lambda: base64.b64encode(self._speak(
                message.get("text", ""), message.get("voice", ""), float(message.get("rate", 1)),
                float(message.get("pitch", 1)))).decode("ascii")), daemon=True).start()
        elif kind == "stop":
            self.stopping.set()

    def _safe(self, function, *args) -> None:
        try:
            function(*args)
        except Exception:
            self.log("error", traceback.format_exc())

    def _call(self, message: Dict[str, Any]) -> None:
        action_id = message.get("id")
        action = self._actions.get(action_id) if isinstance(action_id, str) else None
        props = message.get("props")
        try:
            ok = bool(action["run"](props if isinstance(props, dict) else {}, message.get("event"))) if action else False
            self.send({"type": "result", "call": message.get("call"), "ok": ok})
        except Exception as error:
            self.log("error", traceback.format_exc())
            self.send({"type": "result", "call": message.get("call"), "ok": False, "error": str(error)})

    def _reply(self, message: Dict[str, Any], produce) -> None:
        try:
            self.send({"type": "result", "call": message.get("call"), "ok": True, "value": produce()})
        except Exception as error:
            self.log("error", traceback.format_exc())
            self.send({"type": "result", "call": message.get("call"), "ok": False, "error": str(error)})

    def run(self) -> None:
        """Reads the app's messages until it says stop or closes the pipe."""
        self.send({"type": "hello", "api": API})
        for line in sys.stdin:
            try:
                message = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if not isinstance(message, dict):
                continue
            try:
                self._handle(message)
            except Exception:
                self.log("error", traceback.format_exc())
            if self.stopping.is_set():
                break
        for function in self._stop:
            self._safe(function)
