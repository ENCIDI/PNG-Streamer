"""Easing curves for keyframe segments and transitions.

A segment's ease is "hold", "linear", a preset name or a CSS-style cubic
bezier [x1, y1, x2, y2] (y may leave 0..1 for overshoot)."""
import math
from functools import lru_cache
from typing import Any, Callable, Dict, Tuple

Bezier = Tuple[float, float, float, float]

BEZIER_PRESETS: Dict[str, Bezier] = {
    "ease": (0.25, 0.1, 0.25, 1.0),
    "in": (0.42, 0.0, 1.0, 1.0),
    "out": (0.0, 0.0, 0.58, 1.0),
    "inOut": (0.42, 0.0, 0.58, 1.0),
    "inSine": (0.12, 0.0, 0.39, 0.0),
    "outSine": (0.61, 1.0, 0.88, 1.0),
    "inOutSine": (0.37, 0.0, 0.63, 1.0),
    "inCubic": (0.32, 0.0, 0.67, 0.0),
    "outCubic": (0.33, 1.0, 0.68, 1.0),
    "inOutCubic": (0.65, 0.0, 0.35, 1.0),
    "inQuint": (0.64, 0.0, 0.78, 0.0),
    "outQuint": (0.22, 1.0, 0.36, 1.0),
    "inOutQuint": (0.83, 0.0, 0.17, 1.0),
    "inBack": (0.36, 0.0, 0.66, -0.56),
    "outBack": (0.34, 1.56, 0.64, 1.0),
    "inOutBack": (0.68, -0.6, 0.32, 1.6),
}


def _out_bounce(t: float) -> float:
    n, d = 7.5625, 2.75
    if t < 1 / d:
        return n * t * t
    if t < 2 / d:
        t -= 1.5 / d
        return n * t * t + 0.75
    if t < 2.5 / d:
        t -= 2.25 / d
        return n * t * t + 0.9375
    t -= 2.625 / d
    return n * t * t + 0.984375


def _out_elastic(t: float) -> float:
    if t <= 0 or t >= 1:
        return t
    return 2 ** (-10 * t) * math.sin((t * 10 - 0.75) * (2 * math.pi) / 3) + 1


FUNCTION_PRESETS: Dict[str, Callable[[float], float]] = {
    "linear": lambda t: t,
    "outBounce": _out_bounce,
    "inBounce": lambda t: 1 - _out_bounce(1 - t),
    "outElastic": _out_elastic,
    "inElastic": lambda t: 1 - _out_elastic(1 - t),
}

PRESET_NAMES = ["hold", "linear", *BEZIER_PRESETS, *[k for k in FUNCTION_PRESETS if k != "linear"]]


@lru_cache(maxsize=256)
def cubic_bezier(x1: float, y1: float, x2: float, y2: float) -> Callable[[float], float]:
    """CSS cubic-bezier timing function: x is time, y is progress."""
    x1 = min(max(x1, 0.0), 1.0)
    x2 = min(max(x2, 0.0), 1.0)
    cx = 3 * x1
    bx = 3 * (x2 - x1) - cx
    ax = 1 - cx - bx
    cy = 3 * y1
    by = 3 * (y2 - y1) - cy
    ay = 1 - cy - by

    def sample_x(t: float) -> float:
        return ((ax * t + bx) * t + cx) * t

    def sample_y(t: float) -> float:
        return ((ay * t + by) * t + cy) * t

    def solve(x: float) -> float:
        t = x
        for _ in range(8):  # Newton-Raphson
            error = sample_x(t) - x
            if abs(error) < 1e-6:
                return t
            slope = (3 * ax * t + 2 * bx) * t + cx
            if abs(slope) < 1e-6:
                break
            t -= error / slope
        low, high = 0.0, 1.0  # bisection fallback
        t = x
        for _ in range(40):
            value = sample_x(t)
            if abs(value - x) < 1e-6:
                break
            if value < x:
                low = t
            else:
                high = t
            t = (low + high) / 2
        return t

    return lambda x: sample_y(solve(min(max(x, 0.0), 1.0)))


def ease(spec: Any, t: float) -> float:
    """Progress 0..1 (may overshoot) for time fraction t in 0..1."""
    t = min(max(t, 0.0), 1.0)
    if spec is None or spec == "linear":
        return t
    if spec == "hold":
        return 1.0 if t >= 1.0 else 0.0
    if isinstance(spec, str):
        if spec in BEZIER_PRESETS:
            return cubic_bezier(*BEZIER_PRESETS[spec])(t)
        if spec in FUNCTION_PRESETS:
            return FUNCTION_PRESETS[spec](t)
        return t
    if isinstance(spec, (list, tuple)) and len(spec) == 4:
        try:
            return cubic_bezier(*(float(v) for v in spec))(t)
        except (TypeError, ValueError):
            return t
    return t


def as_bezier(spec: Any) -> Bezier:
    """Control points for the curve editor; function presets map to the closest look."""
    if isinstance(spec, (list, tuple)) and len(spec) == 4:
        return tuple(float(v) for v in spec)  # type: ignore[return-value]
    if isinstance(spec, str) and spec in BEZIER_PRESETS:
        return BEZIER_PRESETS[spec]
    return (0.0, 0.0, 1.0, 1.0)
