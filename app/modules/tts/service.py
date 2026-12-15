"""Reading chat aloud: what is read (settings), a queue with priorities, a delay so
moderators can delete a message first, and the player that also moves the
avatar's mouth (sound sources of kind "tts" follow the voice).

Message texts never go to the log."""
import base64
import itertools
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Set

import numpy

from app.modules import audio_manager as am, logging_manager as logm, storage_manager as sm
from app.modules.events.actions import actions
from app.modules.events.bus import bus
from app.modules.tts import engines, filters

_LOGGER = logm.get_logger(__name__)

BLOCK_SECONDS = 0.02
PRIORITY = {"manual": 3, "donation": 2, "cheer": 1, "reward": 1, "resub": 1, "chat": 0}
DEFAULTS: Dict[str, Any] = {
    "tts-enabled": False, "tts-read-chat": False, "tts-command": "!tts", "tts-reward": "", "tts-bits": 0,
    "tts-subs": True, "tts-donations": True, "tts-who": "all", "tts-cooldown": 0, "tts-user-cooldown": 10,
    "tts-read-names": True, "tts-name-template": "{name}: {text}", "tts-voice": "", "tts-rate": 1.0,
    "tts-pitch": 1.0, "tts-volume": 80, "tts-output": "", "tts-max-length": 200, "tts-too-long": "cut",
    "tts-link-word": "", "tts-skip-emotes": True, "tts-banned": "", "tts-banned-mode": "skip",
    "tts-skip-hidden": True, "tts-delay": 3, "tts-queue": 20, "tts-gap": 0.3, "tts-mod-skip": True,
}
BROWSER = "browser"


def settings() -> Dict[str, Any]:
    stored = sm.load_settings()["settings"]
    return {key: stored.get(key, default) for key, default in DEFAULTS.items()} | {
        "chat-hidden-users": stored.get("chat-hidden-users", "")}


class Item:
    _ids = itertools.count(1)

    def __init__(self, text: str, voice: str, kind: str, login: str = "", message_id: str = "", delay: float = 0) -> None:
        self.id = next(self._ids)
        self.text = text
        self.voice = voice
        self.kind = kind
        self.priority = PRIORITY.get(kind, 0)
        self.login = login
        self.message_id = message_id
        self.ready_at = time.monotonic() + max(0.0, delay)


class Speaker:
    def __init__(self) -> None:
        self._lock = threading.Condition()
        self.queue: List[Item] = []
        self.current: Optional[Item] = None
        self.paused = False
        self._skip = threading.Event()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._listeners: List[Callable[[], None]] = []
        self._last: Dict[str, float] = {}
        self._last_any = -1e9
        self.browsers: Set[Any] = set()
        self.revision = 0
        self._unsubscribe: Optional[Callable[[], None]] = None

    def on_change(self, callback: Callable[[], None]) -> None:
        self._listeners.append(callback)

    def _changed(self) -> None:
        self.revision += 1
        for callback in list(self._listeners):
            try:
                callback()
            except Exception:
                _LOGGER.exception("TTS listener failed")

    def start(self) -> None:
        if self._unsubscribe is None:
            self._unsubscribe = bus.subscribe(self.handle, (
                "chat.message", "chat.command", "reward", "cheer", "resub", "donation", "chat.deleted", "chat.cleared"))
        if self._thread is None or not self._thread.is_alive():
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, name="tts", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None
        self._stop.set()
        self._skip.set()
        with self._lock:
            self._lock.notify_all()
        if self._thread is not None:
            self._thread.join(2.0)
            self._thread = None

    def status(self) -> Dict[str, Any]:
        with self._lock:
            return {"speaking": self.current is not None, "queue": len(self.queue), "paused": self.paused,
                    "text": self.current.text if self.current else ""}

    def say(self, text: str, voice: str = "", kind: str = "manual", login: str = "", message_id: str = "",
            delay: float = 0.0, config: Optional[Dict[str, Any]] = None) -> bool:
        config = config or settings()
        cleaned = filters.clean(text, settings=config)
        if not cleaned:
            return False
        item = Item(cleaned, voice or config["tts-voice"], kind, login, message_id, delay)
        with self._lock:
            limit = max(1, int(config["tts-queue"] or 20))
            while len(self.queue) >= limit:
                dropped = min(self.queue, key=lambda i: (i.priority, i.id))
                if dropped.priority > item.priority:
                    return False
                self.queue.remove(dropped)
            self.queue.append(item)
            self._lock.notify_all()
        self._changed()
        return True

    def skip(self) -> None:
        self._skip.set()
        self._changed()

    def clear(self) -> None:
        with self._lock:
            self.queue.clear()
        self._skip.set()
        self._changed()

    def pause(self, paused: Optional[bool] = None) -> None:
        with self._lock:
            self.paused = (not self.paused) if paused is None else bool(paused)
            self._lock.notify_all()
        self._changed()

    def _remove(self, test) -> None:
        with self._lock:
            before = len(self.queue)
            self.queue = [i for i in self.queue if not test(i)]
            changed = len(self.queue) != before
            if self.current is not None and test(self.current):
                self._skip.set()
                changed = True
        if changed:
            self._changed()

    def handle(self, event: Dict[str, Any]) -> None:
        kind = event.get("type")
        data = event.get("data") or {}
        if kind == "chat.deleted":
            self._remove(lambda i: i.message_id and i.message_id == data.get("message_id"))
            return
        if kind == "chat.cleared":
            login = data.get("login", "")
            self._remove(lambda i: not login or i.login == login)
            return
        config = settings()
        if not config["tts-enabled"]:
            return
        user = event.get("user") or {}
        login = user.get("login", "")
        roles = set(user.get("roles") or ())
        if kind == "chat.command" and config["tts-mod-skip"] and data.get("command") == "!skip" and "mods" in roles:
            self.skip()
            return
        text = self._text_for(event, config)
        if text is None:
            return
        if config["tts-skip-hidden"] and login in {w.strip().lower() for w in config["chat-hidden-users"].split(",")}:
            return
        who = config["tts-who"]
        if kind in ("chat.message", "chat.command") and who != "all" and who not in roles:
            return
        now = time.monotonic()
        if kind in ("chat.message", "chat.command"):
            if now - self._last_any < float(config["tts-cooldown"] or 0):
                return
            if now - self._last.get(login, -1e9) < float(config["tts-user-cooldown"] or 0):
                return
            self._last_any = now
            self._last[login] = now
        emotes = filters.emote_words(event.get("text") or "", data.get("emotes", ""))
        cleaned = filters.clean(text, emotes, config)
        if not cleaned:
            return
        name = user.get("name") or login
        spoken = config["tts-name-template"].replace("{name}", name).replace("{text}", cleaned) \
            if config["tts-read-names"] and name else cleaned
        source = {"chat.message": "chat", "chat.command": "chat"}.get(kind, kind)
        delay = float(config["tts-delay"] or 0) if source == "chat" else 0.0
        self.say(spoken, kind=source, login=login, message_id=data.get("message_id", ""), delay=delay,
                 config={**config, "tts-banned": "", "tts-max-length": 1000})

    def _text_for(self, event: Dict[str, Any], config: Dict[str, Any]) -> Optional[str]:
        kind = event.get("type")
        data = event.get("data") or {}
        text = event.get("text") or ""
        if kind == "chat.message":
            if not config["tts-read-chat"] or text.startswith("!"):
                return None
            return text
        if kind == "chat.command":
            command = str(config["tts-command"] or "").strip().lower()
            if not command or data.get("command") != command or data.get("bits"):
                return None
            return data.get("argument") or None
        if kind == "reward":
            wanted = str(config["tts-reward"] or "").strip().casefold()
            if not wanted or (wanted != "*" and wanted != str(data.get("reward", "")).casefold()):
                return None
            return text or None
        if kind == "cheer":
            minimum = int(config["tts-bits"] or 0)
            if minimum <= 0 or float(event.get("amount") or 0) < minimum:
                return None
            return " ".join(w for w in text.split() if not w.lower().startswith("cheer")) or None
        if kind == "resub":
            return text if config["tts-subs"] else None
        if kind == "donation":
            return text if config["tts-donations"] else None
        return None

    def _next(self) -> Optional[Item]:
        with self._lock:
            while not self._stop.is_set():
                now = time.monotonic()
                ready = [i for i in self.queue if i.ready_at <= now]
                if ready and not self.paused:
                    item = max(ready, key=lambda i: (i.priority, -i.id))
                    self.queue.remove(item)
                    self.current = item
                    return item
                waits = [i.ready_at - now for i in self.queue if i.ready_at > now]
                self._lock.wait(min(waits) if waits and not self.paused else 0.5)
        return None

    def _run(self) -> None:
        while not self._stop.is_set():
            item = self._next()
            if item is None:
                continue
            self._skip.clear()
            self._changed()
            config = settings()
            try:
                for chunk in filters.sentences(item.text):
                    if self._skip.is_set() or self._stop.is_set():
                        break
                    samples, rate = engines.synthesize(chunk, item.voice, float(config["tts-rate"] or 1),
                                                       float(config["tts-pitch"] or 1))
                    self._play(samples, rate, config)
            except Exception as error:
                _LOGGER.warning("Reading aloud failed: %s", error)
            with self._lock:
                self.current = None
            am.feed_tts(numpy.zeros(256, dtype=numpy.float32))
            self._changed()
            self._stop.wait(max(0.0, float(config["tts-gap"] or 0)))

    def _play(self, samples: numpy.ndarray, rate: int, config: Dict[str, Any]) -> None:
        gain = max(0.0, min(1.0, float(config["tts-volume"] or 0) / 100.0))
        block = max(1, int(rate * BLOCK_SECONDS))
        output = config["tts-output"]
        if output == BROWSER:
            self._to_browsers(samples * gain, rate)
            stream = None
        else:
            stream = self._open(output, rate)
        started = time.monotonic()
        try:
            for index, offset in enumerate(range(0, len(samples), block)):
                if self._skip.is_set() or self._stop.is_set():
                    break
                part = samples[offset:offset + block]
                am.feed_tts(part)
                if stream is not None:
                    stream.write((part * gain).reshape(-1, 1).astype(numpy.float32))
                else:
                    wait = started + (index + 1) * BLOCK_SECONDS - time.monotonic()
                    if wait > 0:
                        time.sleep(wait)
        finally:
            if stream is not None:
                try:
                    stream.stop()
                    stream.close()
                except Exception:
                    pass

    def _open(self, output: str, rate: int):
        sd = am.sounddevice
        if sd is None:
            return None
        device = None
        if output:
            try:
                device = next((i for i, d in enumerate(sd.query_devices())
                               if d.get("name") == output and d.get("max_output_channels", 0) > 0), None)
            except Exception:
                device = None
        try:
            stream = sd.OutputStream(samplerate=rate, channels=1, dtype="float32", device=device)
            stream.start()
            return stream
        except Exception as error:
            _LOGGER.warning("Voice output device failed, using the default one: %s", error)
            try:
                stream = sd.OutputStream(samplerate=rate, channels=1, dtype="float32")
                stream.start()
                return stream
            except Exception:
                return None

    def _to_browsers(self, samples: numpy.ndarray, rate: int) -> None:
        if not self.browsers:
            return
        pcm = (numpy.clip(samples, -1, 1) * 32767).astype("<i2").tobytes()
        message = {"type": "audio", "rate": rate, "pcm": base64.b64encode(pcm).decode("ascii"),
                   "text": self.current.text if self.current else ""}
        for feed in list(self.browsers):
            try:
                feed(message)
            except Exception:
                self.browsers.discard(feed)


speaker = Speaker()


def output_devices() -> List[str]:
    sd = am.sounddevice
    if sd is None:
        return []
    try:
        try:
            default_api = sd.query_devices(kind="output").get("hostapi")
        except Exception:
            default_api = None
        names = []
        for device in sd.query_devices():
            if device.get("max_output_channels", 0) > 0 and (default_api is None or device.get("hostapi") == default_api):
                if device["name"] not in names:
                    names.append(device["name"])
        return names
    except Exception:
        return []


actions.register("tts.say", lambda props, event: speaker.say(str(props.get("text", "")), str(props.get("voice") or "")))
actions.register("tts.control", lambda props, event: actions.run(f"tts.{props.get('do') or 'skip'}", props, event))
actions.register("tts.skip", lambda props, event: speaker.skip() or True)
actions.register("tts.clear", lambda props, event: speaker.clear() or True)
actions.register("tts.pause", lambda props, event: speaker.pause() or True)
