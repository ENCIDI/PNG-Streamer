"""How a position inside a clip is shown to the user.

A clip normally plays in time, so positions are milliseconds. A clip *driven by
an input* (the volume, a slider…) does not play in time at all: the input's
value picks the position, so 0..duration means 0..100 % of the input. Showing
milliseconds there hides what a key really means ("open the mouth from 30 %
volume"), so every place that prints a clip position goes through here."""
from typing import Any, Dict, Optional

from app.studio import project as pj
from app.ui import i18n


FPS = 30  # frames per second when time is shown in frames (the common animation rate)


_unit: Optional[str] = None  # read from the settings once, kept here (painting asks a lot)


def unit() -> str:
    """"ms" or "frames" (the unit button on the timeline)."""
    global _unit
    if _unit is None:
        from app.modules import storage_manager as sm

        _unit = "frames" if sm.load_settings()["settings"].get("studio-time-unit") == "frames" else "ms"
    return _unit


def set_unit(value: str) -> None:
    global _unit
    from app.modules import storage_manager as sm

    _unit = "frames" if value == "frames" else "ms"
    sm.update_settings({"studio-time-unit": _unit})


def forget_unit() -> None:
    """Read the unit from the settings again (another data folder, tests)."""
    global _unit
    _unit = None


def frame_ms() -> float:
    return 1000.0 / FPS


def to_frame(t: float) -> float:
    """Snap a time to the nearest frame."""
    return round(round(t / frame_ms()) * frame_ms(), 3)


def time_text(t: float) -> str:
    """A time in the chosen unit, with its unit: "450 ms" or "13 fr"."""
    if unit() == "frames":
        return f"{int(round(t / frame_ms()))} {i18n.t('studio.unit_frames')}"
    return f"{t:.0f} {i18n.t('studio.unit_ms')}"


def driver(doc: Dict[str, Any], clip: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The input that drives the clip, or None for a clip that plays in time."""
    if not clip or not clip.get("driver"):
        return None
    return pj.find(doc.get("params", []), clip["driver"]) or {"id": clip["driver"], "name": clip["driver"]}


def percent(clip: Dict[str, Any], t: float) -> float:
    duration = float(clip.get("duration") or 1.0)
    return max(0.0, min(100.0, t / duration * 100.0))


def to_time(clip: Dict[str, Any], value_percent: float) -> float:
    return max(0.0, min(100.0, value_percent)) / 100.0 * float(clip.get("duration") or 0.0)


def position(doc: Dict[str, Any], clip: Optional[Dict[str, Any]], t: float) -> str:
    """A short label for a position: "42 %" or "380 ms"."""
    if clip is not None and driver(doc, clip) is not None:
        return f"{percent(clip, t):.0f} %"
    return time_text(t)


def headline(doc: Dict[str, Any], clip: Optional[Dict[str, Any]], t: float) -> str:
    """Above the track names: where the playhead is, with what it means."""
    if clip is None:
        return ""
    source = driver(doc, clip)
    if source is not None:
        return i18n.t("cliptime.driven", name=source.get("name") or source["id"], value=f"{percent(clip, t):.0f}")
    if unit() == "frames":
        return f"{int(round(t / frame_ms()))} / {int(round(float(clip['duration']) / frame_ms()))} {i18n.t('studio.unit_frames')}"
    return f"{t:.0f} / {float(clip['duration']):.0f} {i18n.t('studio.unit_ms')}"
