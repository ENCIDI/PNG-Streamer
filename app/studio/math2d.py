"""2D affine transforms as (a, b, c, d, e, f): x' = a*x + c*y + e, y' = b*x + d*y + f
(the canvas / SVG convention, so matrices go to the browser unchanged)."""
import math
from typing import Iterable, List, Sequence, Tuple

Matrix = Tuple[float, float, float, float, float, float]
IDENTITY: Matrix = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def multiply(m1: Matrix, m2: Matrix) -> Matrix:
    """m1 * m2: apply m2 first, then m1."""
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (
        a1 * a2 + c1 * b2,
        b1 * a2 + d1 * b2,
        a1 * c2 + c1 * d2,
        b1 * c2 + d1 * d2,
        a1 * e2 + c1 * f2 + e1,
        b1 * e2 + d1 * f2 + f1,
    )


def chain(*matrices: Matrix) -> Matrix:
    result = IDENTITY
    for matrix in matrices:
        result = multiply(result, matrix)
    return result


def translate(x: float, y: float) -> Matrix:
    return (1.0, 0.0, 0.0, 1.0, x, y)


def rotate(degrees: float) -> Matrix:
    r = math.radians(degrees)
    c, s = math.cos(r), math.sin(r)
    return (c, s, -s, c, 0.0, 0.0)


def scale(sx: float, sy: float) -> Matrix:
    return (sx, 0.0, 0.0, sy, 0.0, 0.0)


def skew_x(degrees: float) -> Matrix:
    return (1.0, 0.0, math.tan(math.radians(max(min(degrees, 89.0), -89.0))), 1.0, 0.0, 0.0)


def local_matrix(x: float, y: float, rotation: float, sx: float, sy: float, skew: float, px: float, py: float) -> Matrix:
    """Node transform: the pivot (px, py in image pixels) lands on (x, y) in parent space."""
    return chain(translate(x, y), rotate(rotation), skew_x(skew), scale(sx, sy), translate(-px, -py))


def apply(m: Matrix, x: float, y: float) -> Tuple[float, float]:
    a, b, c, d, e, f = m
    return a * x + c * y + e, b * x + d * y + f


def invert(m: Matrix) -> Matrix:
    a, b, c, d, e, f = m
    det = a * d - b * c
    if abs(det) < 1e-12:
        return IDENTITY
    ia, ib, ic, id_ = d / det, -b / det, -c / det, a / det
    return (ia, ib, ic, id_, -(ia * e + ic * f), -(ib * e + id_ * f))


def rotation_of(m: Matrix) -> float:
    return math.degrees(math.atan2(m[1], m[0]))


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def lerp_points(a: Sequence[float], b: Sequence[float], t: float) -> List[float]:
    return [lerp(x, y, t) for x, y in zip(a, b)]


def rounded(m: Iterable[float], digits: int = 4) -> List[float]:
    return [round(v, digits) for v in m]
