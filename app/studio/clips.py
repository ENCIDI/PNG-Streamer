"""Sampling keyframed clips."""
from typing import Any, Dict, List, Optional, Tuple

from app.studio import easing
from app.studio.project import SHAPE_PREFIX, STEP_PROPS

Pose = Dict[str, Dict[str, Any]]  # node id -> prop -> value


def is_step(prop: str) -> bool:
    return prop in STEP_PROPS


def sample_keys(keys: List[Dict[str, Any]], t: float, step: bool) -> Any:
    if not keys:
        return None
    if t <= keys[0]["t"]:
        return keys[0].get("v")
    for left, right in zip(keys, keys[1:]):
        if t < right["t"]:
            if step or left.get("ease") == "hold":
                return left.get("v")
            span = right["t"] - left["t"]
            progress = easing.ease(left.get("ease", "linear"), (t - left["t"]) / span if span > 0 else 1.0)
            try:
                return float(left.get("v", 0)) + (float(right.get("v", 0)) - float(left.get("v", 0))) * progress
            except (TypeError, ValueError):
                return left.get("v")
    return keys[-1].get("v")


def local_time(clip: Dict[str, Any], elapsed: float) -> float:
    """Clip time (ms) after `elapsed` ms of playback, respecting the loop mode."""
    duration = max(float(clip["duration"]), 1.0)
    if elapsed <= 0:
        return 0.0
    mode = clip.get("loop", "loop")
    if mode == "once":
        return min(elapsed, duration)
    if mode == "pingpong":
        cycle = elapsed % (2 * duration)
        return cycle if cycle <= duration else 2 * duration - cycle
    return elapsed % duration


def finished(clip: Dict[str, Any], elapsed: float) -> bool:
    return clip.get("loop") == "once" and elapsed >= float(clip["duration"])


def cycles(clip: Dict[str, Any], elapsed: float) -> int:
    """Completed passes through the clip (a ping-pong pass is there and back)."""
    duration = max(float(clip["duration"]), 1.0)
    if clip.get("loop") == "pingpong":
        duration *= 2
    return int(max(elapsed, 0.0) // duration)


def sample(clip: Optional[Dict[str, Any]], t: float) -> Pose:
    pose: Pose = {}
    if not clip:
        return pose
    for track in clip["tracks"]:
        value = sample_keys(track["keys"], t, is_step(track["prop"]))
        if value is not None:
            pose.setdefault(track["node"], {})[track["prop"]] = value
    return pose


def markers_crossed(clip: Dict[str, Any], before: float, after: float) -> List[Dict[str, Any]]:
    """Markers passed while playback moved from `before` to `after` elapsed ms."""
    if not clip or not clip.get("markers") or after <= before:
        return []
    duration = max(float(clip["duration"]), 1.0)
    mode = clip.get("loop", "loop")
    if mode == "once":
        return [m for m in clip["markers"] if before < float(m.get("t", 0)) <= after or (before == 0 and float(m.get("t", 0)) == 0)]
    period = duration * (2 if mode == "pingpong" else 1)
    crossed = []
    start_cycle = int(before // period)
    end_cycle = int(after // period)
    for cycle in range(start_cycle, end_cycle + 1):
        base = cycle * period
        for marker in clip["markers"]:
            t = float(marker.get("t", 0))
            times = [base + t] if mode != "pingpong" else [base + t, base + 2 * duration - t]
            for absolute in times:
                if before < absolute <= after:
                    crossed.append(marker)
    return crossed


def blend(a: Pose, b: Pose, w: float, rest: Optional[Pose] = None) -> Pose:
    """Mix two poses; properties missing on one side fall back to `rest`."""
    if w <= 0:
        return {n: dict(p) for n, p in a.items()}
    if w >= 1 and not rest:
        return {n: dict(p) for n, p in b.items()}
    rest = rest or {}
    result: Pose = {}
    for node in set(a) | set(b):
        pa, pb = a.get(node, {}), b.get(node, {})
        base = rest.get(node, {})
        out: Dict[str, Any] = {}
        for prop in set(pa) | set(pb):
            va = pa.get(prop, base.get(prop))
            vb = pb.get(prop, base.get(prop))
            if va is None:
                out[prop] = vb
            elif vb is None:
                out[prop] = va
            elif is_step(prop):
                out[prop] = vb if w >= 0.5 else va
                if prop == "sprite" and va != vb and 0 < w < 1:
                    out["_sprite_from"] = va
                    out["_sprite_w"] = w
            else:
                try:
                    out[prop] = float(va) + (float(vb) - float(va)) * w
                except (TypeError, ValueError):
                    out[prop] = vb if w >= 0.5 else va
        result[node] = out
    return result


def driven_time(clip: Dict[str, Any], normalized: float) -> float:
    return min(max(normalized, 0.0), 1.0) * float(clip["duration"])


def animated_targets(clip: Dict[str, Any]) -> List[Tuple[str, str]]:
    return [(t["node"], t["prop"]) for t in clip.get("tracks", [])]


def shape_name(prop: str) -> Optional[str]:
    return prop[len(SHAPE_PREFIX):] if prop.startswith(SHAPE_PREFIX) else None
