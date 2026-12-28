"""Runtime parameter values: sources (microphone, blink timer, input), curves,
smoothing and triggers."""
import random
from typing import Any, Dict, List, Optional, Sequence, Tuple

TRIGGER_TIMEOUT_MS = 1000


def curve_value(points: Sequence[Sequence[float]], x: float) -> float:
    """Piecewise-linear mapping through (in, out) points sorted by input."""
    pts = sorted(((float(p[0]), float(p[1])) for p in points if len(p) >= 2), key=lambda p: p[0])
    if not pts:
        return x
    if x <= pts[0][0]:
        return pts[0][1]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x <= x1:
            return y0 if x1 == x0 else y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return pts[-1][1]


class Inputs:
    """Everything the outside world provides for one frame."""

    def __init__(self, volume: float = 0.0, keyboard: bool = False, key_presses: int = 0,
                 mouse_x: float = 0.0, mouse_y: float = 0.0):
        self.volume = volume
        self.keyboard = keyboard
        self.key_presses = key_presses
        self.mouse_x = mouse_x
        self.mouse_y = mouse_y


class ParamState:
    def __init__(self, params: List[Dict[str, Any]], rng: Optional[random.Random] = None):
        self._rng = rng or random.Random()
        self.defs: Dict[str, Dict[str, Any]] = {}
        self.values: Dict[str, Any] = {}
        self.triggers: Dict[str, float] = {}
        self._manual: Dict[str, Any] = {}
        self._speaking: Dict[str, bool] = {}
        self._blink_next: Dict[str, float] = {}
        self._held: Dict[str, bool] = {}
        self.reconfigure(params)

    def reconfigure(self, params: List[Dict[str, Any]]) -> None:
        """Keep current values for params that still exist (hot reload)."""
        from app.studio.bindings import normalize_binding

        old_values = self.values
        self.defs = {p["id"]: {**p, **normalize_binding(p, p)} for p in params}
        self.values = {}
        for pid, definition in self.defs.items():
            if pid in old_values and definition["type"] != "trigger":
                self.values[pid] = old_values[pid]
            else:
                self.values[pid] = self._default(definition)
        self.triggers = {k: v for k, v in self.triggers.items() if k in self.defs}
        self._manual = {k: v for k, v in self._manual.items() if k in self.defs}

    @staticmethod
    def _default(definition: Dict[str, Any]) -> Any:
        if definition["type"] == "bool":
            return bool(definition.get("default"))
        if definition["type"] == "trigger":
            return False
        try:
            return float(definition.get("default", 0.0))
        except (TypeError, ValueError):
            return 0.0

    def fire(self, pid: str, now: float) -> bool:
        definition = self.defs.get(pid)
        if definition is None:
            return False
        if definition["type"] == "trigger":
            self.triggers[pid] = now
        elif definition["type"] == "bool":
            self._manual[pid] = not bool(self.values.get(pid))
            self.values[pid] = self._manual[pid]
        else:
            return False
        return True

    def set(self, pid: str, value: Any, now: float) -> bool:
        definition = self.defs.get(pid)
        if definition is None:
            return False
        if definition["type"] == "trigger":
            if value:
                self.triggers[pid] = now
            return True
        if definition["type"] == "bool":
            value = value if isinstance(value, bool) else str(value).strip().lower() in ("1", "true", "on", "yes")
        else:
            try:
                value = min(max(float(value), float(definition["min"])), float(definition["max"]))
            except (TypeError, ValueError):
                return False
        self._manual[pid] = value
        self.values[pid] = value
        return True

    def set_held(self, pid: str, held: bool) -> None:
        """Hotkeys in "hold" mode: the bool is on while the key is down."""
        self._held[pid] = held

    def is_set(self, pid: Optional[str]) -> bool:
        return pid is not None and pid in self.triggers

    def consume(self, pid: Optional[str]) -> None:
        if pid is not None:
            self.triggers.pop(pid, None)

    def normalized(self, pid: Optional[str]) -> float:
        """Value mapped to 0..1 by the param's min/max (bools are 0/1)."""
        if pid is None or pid not in self.defs:
            return 0.0
        definition = self.defs[pid]
        value = self.values.get(pid, 0.0)
        if definition["type"] != "number":
            return 1.0 if value else 0.0
        low, high = float(definition["min"]), float(definition["max"])
        return 0.0 if high == low else min(max((float(value) - low) / (high - low), 0.0), 1.0)

    def number(self, pid: Optional[str]) -> float:
        if pid is None or pid not in self.values:
            return 0.0
        value = self.values[pid]
        return float(value) if not isinstance(value, bool) else (1.0 if value else 0.0)

    def update(self, inputs: Inputs, now: float, dt: float) -> None:
        volume = min(max(inputs.volume / 100.0, 0.0), 1.0)
        frame = (inputs, volume, now, dt)
        for pid, definition in self.defs.items():
            handler = self._SOURCES.get(definition["source"])
            if handler is not None:
                handler(self, pid, definition, frame)
            if definition["type"] == "bool" and pid in self._held:
                self.values[pid] = self._held[pid] or bool(self._manual.get(pid, False))
        for pid in [p for p, fired in self.triggers.items() if now - fired > TRIGGER_TIMEOUT_MS]:
            self.triggers.pop(pid, None)

    def _from_volume(self, pid: str, definition: Dict[str, Any], frame: Tuple[Inputs, float, float, float]) -> None:
        if definition["type"] == "number":
            self._smooth(pid, definition, curve_value(definition["curve"], frame[1]), frame[3])

    def _from_speaking(self, pid: str, definition: Dict[str, Any], frame: Tuple[Inputs, float, float, float]) -> None:
        self.values[pid] = frame[1] >= float(definition.get("threshold", 0.1))

    def _from_speech_edge(self, pid: str, definition: Dict[str, Any], frame: Tuple[Inputs, float, float, float]) -> None:
        speaking = frame[1] >= float(definition.get("threshold", 0.1))
        was_speaking = self._speaking.get(pid, False)
        self._speaking[pid] = speaking
        starting = definition["source"] == "mic.start"
        if definition["type"] == "trigger" and speaking != was_speaking and starting == speaking:
            self.triggers[pid] = frame[2]

    def _from_blink(self, pid: str, definition: Dict[str, Any], frame: Tuple[Inputs, float, float, float]) -> None:
        if definition["type"] == "trigger":
            self._blink(pid, definition, frame[2])

    def _from_time(self, pid: str, definition: Dict[str, Any], frame: Tuple[Inputs, float, float, float]) -> None:
        if definition["type"] == "number":
            self.values[pid] = frame[2] / 1000.0

    def _from_keyboard(self, pid: str, definition: Dict[str, Any], frame: Tuple[Inputs, float, float, float]) -> None:
        inputs, kind = frame[0], definition["type"]
        if kind == "trigger":
            if inputs.key_presses:
                self.triggers[pid] = frame[2]
        else:
            self.values[pid] = bool(inputs.keyboard) if kind == "bool" else (1.0 if inputs.keyboard else 0.0)

    def _from_key_press(self, pid: str, definition: Dict[str, Any], frame: Tuple[Inputs, float, float, float]) -> None:
        if frame[0].key_presses and definition["type"] == "trigger":
            self.triggers[pid] = frame[2]

    def _from_mouse(self, pid: str, definition: Dict[str, Any], frame: Tuple[Inputs, float, float, float]) -> None:
        if definition["type"] != "number":
            return
        inputs = frame[0]
        raw = inputs.mouse_x if definition["source"] == "mouse.x" else inputs.mouse_y
        low, high = float(definition["min"]), float(definition["max"])
        self._smooth(pid, definition, low + (raw + 1) / 2 * (high - low), frame[3])

    _SOURCES = {
        "mic.volume": _from_volume,
        "mic.speaking": _from_speaking,
        "mic.start": _from_speech_edge,
        "mic.end": _from_speech_edge,
        "blink": _from_blink,
        "time": _from_time,
        "keyboard": _from_keyboard,
        "keyboard.press": _from_key_press,
        "mouse.x": _from_mouse,
        "mouse.y": _from_mouse,
    }

    def _smooth(self, pid: str, definition: Dict[str, Any], target: float, dt: float) -> None:
        current = float(self.values.get(pid, target))
        smooth = definition.get("smooth") or {}
        time_constant = float(smooth.get("attack_ms" if target > current else "release_ms", 0) or 0)
        if time_constant <= 0 or dt <= 0:
            self.values[pid] = target
            return
        factor = 1.0 - pow(2.718281828, -dt / time_constant)
        self.values[pid] = current + (target - current) * factor

    def _blink(self, pid: str, definition: Dict[str, Any], now: float) -> None:
        blink = definition.get("blink") or {}
        low = max(50.0, float(blink.get("min_ms", 2000)))
        high = max(low, float(blink.get("max_ms", 5000)))
        if pid not in self._blink_next:
            self._blink_next[pid] = now + self._rng.uniform(low, high)
        elif now >= self._blink_next[pid]:
            self.triggers[pid] = now
            self._blink_next[pid] = now + self._rng.uniform(low, high)

    def snapshot(self) -> Dict[str, Any]:
        return {
            pid: (True if pid in self.triggers else False) if d["type"] == "trigger" else self.values.get(pid)
            for pid, d in self.defs.items()
        }
