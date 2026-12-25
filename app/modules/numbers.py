"""Safe numbers from outside input: files, plugin messages, API queries."""
import math
from typing import Any


def finite(value: Any, default: Any = 0.0) -> Any:
    """The value as a float; the default for NaN, infinity, booleans and anything that is not a number."""
    if isinstance(value, bool):
        return default
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return number if math.isfinite(number) else default


def clamp(value: Any, low: float, high: float, default: Any, integer: bool = False) -> Any:
    """The value held between low and high; the default (as given) when it is not a finite number."""
    number = finite(value, None)
    if number is None:
        return default
    number = max(low, min(high, number))
    return int(round(number)) if integer else number
