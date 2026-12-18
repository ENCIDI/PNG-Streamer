"""Showing widgets: every alert waits its turn in its widget's queue; overlays
(goals, counters) just follow their fields. Every open copy of a widget in OBS
gets the same messages at the same time."""
import itertools
import random
import threading
from typing import Any, Callable, Dict, List, Optional

from app.modules import logging_manager as logm
from app.modules.events.actions import actions
from app.modules.events.bus import bus
from app.modules.events.event import make_event, make_user
from app.modules.events.nodes import fill_template
from app.modules.widgets import animate, store

_LOGGER = logm.get_logger(__name__)

Push = Callable[[Dict[str, Any]], None]


def _compare(left: Any, op: str, right: Any) -> bool:
    try:
        a, b = float(left), float(right)
    except (TypeError, ValueError):
        a, b = str(left).casefold(), str(right).casefold()
        if op == "contains":
            return b in a
        return {"=": a == b, "!=": a != b}.get(op, False)
    return {"=": a == b, "!=": a != b, ">": a > b, "<": a < b, ">=": a >= b, "<=": a <= b}.get(op, False)


def values_for(widget: Dict[str, Any], data: Dict[str, Any]) -> Dict[str, Any]:
    values = dict(data or {})
    values.setdefault("fields", {})
    values["fields"] = {**widget["fields"], **values["fields"]}
    return values


def resolve(widget: Dict[str, Any], data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The widget's elements with variants applied and templates filled in."""
    values = values_for(widget, data)
    overrides: Dict[str, Dict[str, Any]] = {}
    for variant in widget["variants"]:
        when = variant["when"]
        path = when["field"].split(".")
        current: Any = values
        for part in path:
            current = current.get(part) if isinstance(current, dict) else None
        if current is not None and _compare(current, when["op"], when["value"]):
            for element_id, props in variant["override"].items():
                overrides.setdefault(element_id, {}).update(props)
    elements = []
    for element in widget["elements"]:
        merged = store.normalize_element({**element, **overrides.get(element["id"], {})})
        if merged is None:
            continue
        if merged["type"] == "text":
            merged["text"] = fill_template(merged["template"], values)
        elif merged["type"] == "progress":
            try:
                value = float(fill_template(merged["value"], values) or 0)
                maximum = float(fill_template(merged["max"], values) or 0)
            except ValueError:
                value, maximum = 0.0, 0.0
            merged["fraction"] = max(0.0, min(1.0, value / maximum)) if maximum > 0 else 0.0
        elements.append(merged)
    return elements


def timeline(widget: Dict[str, Any]) -> float:
    """Seconds one alert takes on screen: the length of its clip."""
    return widget["clip"]["duration"] / 1000.0


class _Channel:
    def __init__(self, widget_id: str) -> None:
        self.widget_id = widget_id
        self.queue: List[Dict[str, Any]] = []
        self.pushes: List[Push] = []
        self.lock = threading.Condition()
        self.thread: Optional[threading.Thread] = None
        self.showing: Optional[Dict[str, Any]] = None
        self.active = 0


class Widgets:
    def __init__(self) -> None:
        self._channels: Dict[str, _Channel] = {}
        self._lock = threading.Lock()
        self._ids = itertools.count(1)
        self._stop = threading.Event()

    def _channel(self, widget_id: str) -> _Channel:
        with self._lock:
            channel = self._channels.get(widget_id)
            if channel is None:
                channel = self._channels[widget_id] = _Channel(widget_id)
            return channel

    def attach(self, widget_id: str, push: Push) -> None:
        channel = self._channel(widget_id)
        with channel.lock:
            channel.pushes.append(push)
        widget = store.load(widget_id)
        if widget is not None:
            push(self.state_message(widget))

    def detach(self, widget_id: str, push: Push) -> None:
        channel = self._channel(widget_id)
        with channel.lock:
            if push in channel.pushes:
                channel.pushes.remove(push)

    def _send(self, channel: _Channel, message: Dict[str, Any]) -> None:
        for push in list(channel.pushes):
            try:
                push(message)
            except Exception:
                self.detach(channel.widget_id, push)

    def state_message(self, widget: Dict[str, Any]) -> Dict[str, Any]:
        return {"type": "widget", "widget": {k: widget[k] for k in ("id", "size", "kind")},
                "elements": resolve(widget, widget["sample"] if widget["kind"] == "overlay" else {}),
                "anim": animate.bake(widget, animate.offsets_for(widget)), "assets": f"/w/{widget['id']}/assets/"}

    def refresh(self, widget_id: str) -> None:
        """After an edit: open copies redraw (overlays) or reload the description (alerts)."""
        widget = store.load(widget_id)
        if widget is not None:
            self._send(self._channel(widget_id), self.state_message(widget))

    def show(self, widget_id: str, data: Optional[Dict[str, Any]] = None) -> bool:
        widget_id = store.find(widget_id) or widget_id
        widget = store.load(widget_id)
        if widget is None:
            return False
        channel = self._channel(widget_id)
        if widget["kind"] == "overlay":
            self._send(channel, {"type": "update", "elements": resolve(widget, data or {})})
            return True
        if widget["parallel"]:
            return self._burst(channel, widget, dict(data or {}))
        with channel.lock:
            if len(channel.queue) >= widget["queue"]:
                return False
            channel.queue.append(dict(data or {}))
            if channel.thread is None or not channel.thread.is_alive():
                channel.thread = threading.Thread(target=self._play, args=(channel,), name=f"widget-{widget_id}",
                                                  daemon=True)
                channel.thread.start()
            channel.lock.notify_all()
        return True

    def _message(self, widget: Dict[str, Any], data: Dict[str, Any]) -> Dict[str, Any]:
        elements = resolve(widget, data)
        for element in elements:
            pool = [name for name in str(element.get("pool") or "").split(",") if name]
            if element["type"] == "image" and pool:
                element["asset"] = random.choice(pool)
        self._markers(widget, data)
        return {"type": "show", "id": next(self._ids), "elements": elements,
                "anim": animate.bake(widget, animate.offsets_for(widget)), "loop": "once"}

    def _markers(self, widget: Dict[str, Any], data: Dict[str, Any]) -> None:
        """Every marker of the clip becomes an event when the playing reaches it."""
        for marker in widget["clip"]["markers"]:
            timer = threading.Timer(marker["t"] / 1000.0, self._marker_event, (widget["id"], marker["name"], dict(data)))
            timer.daemon = True
            timer.start()

    @staticmethod
    def _marker_event(widget_id: str, name: str, data: Dict[str, Any]) -> None:
        try:
            amount = float(data["amount"]) if data.get("amount") not in (None, "") else None
        except (TypeError, ValueError):
            amount = None
        user = make_user(name=str(data["name"])) if data.get("name") else None
        bus.publish(make_event("widgets", "widget.marker", user=user, text=str(data.get("text") or ""), amount=amount,
                               data={"widget": widget_id, "marker": name}))

    def _burst(self, channel: _Channel, widget: Dict[str, Any], data: Dict[str, Any]) -> bool:
        """Parallel widgets play every show at once, up to the queue size at the same time."""
        with channel.lock:
            if channel.active >= widget["queue"]:
                return False
            channel.active += 1
        self._send(channel, self._message(widget, data))

        def done() -> None:
            with channel.lock:
                channel.active = max(0, channel.active - 1)

        timer = threading.Timer(timeline(widget), done)
        timer.daemon = True
        timer.start()
        return True

    def _play(self, channel: _Channel) -> None:
        while not self._stop.is_set():
            with channel.lock:
                if not channel.queue:
                    channel.thread = None
                    return
                data = channel.queue.pop(0)
            widget = store.load(channel.widget_id)
            if widget is None:
                return
            message = self._message(widget, data)
            channel.showing = message
            self._send(channel, message)
            self._stop.wait(timeline(widget))
            channel.showing = None
            self._stop.wait(widget["gap"] / 1000.0)

    def set_field(self, widget_id: str, name: str, value: Any, add: bool = False) -> bool:
        widget = store.load(widget_id)
        if widget is None or not name:
            return False
        if add:
            try:
                total = float(widget["fields"].get(name, 0) or 0) + float(value or 0)
                value = int(total) if total.is_integer() else total
            except (TypeError, ValueError):
                return False
        widget["fields"][name] = value
        store.save(widget)
        if widget["kind"] == "overlay":
            self._send(self._channel(widget_id), {"type": "update", "elements": resolve(widget, widget["sample"])})
        return True

    def queued(self, widget_id: str) -> int:
        return len(self._channel(widget_id).queue)

    def stop(self) -> None:
        self._stop.set()


widgets = Widgets()


def _event_data(event: Optional[Dict[str, Any]], props: Dict[str, Any]) -> Dict[str, Any]:
    from app.modules.events.nodes import _event_values

    data = _event_values(event) if event else {}
    for key in ("name", "text", "amount", "currency"):
        if props.get(key) not in (None, ""):
            data[key] = props[key]
    data.pop("data", None)
    return data


actions.register("widget.show", lambda props, event: widgets.show(str(props.get("widget") or ""),
                                                                   _event_data(event, props)))
actions.register("widget.set", lambda props, event: widgets.set_field(
    str(props.get("widget") or ""), str(props.get("field") or ""), props.get("value"), props.get("mode") == "add"))
