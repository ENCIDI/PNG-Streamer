"""Mesh deformation, like Spine's meshes: vertices placed over the node's image,
triangles between them, and offsets that move the vertices.

    mesh = {
        "points":    [[u, v], ...],      where each vertex sits in the picture, 0..1 of its size
        "hull":      [i, ...],           the outline, in order (a simple polygon of point indices)
        "triangles": [[a, b, c], ...],
        "base":      [[dx, dy], ...],    the rest deformation in image px, always applied
        "shapes":    {name: [[dx, dy], ...]},  blend shapes, applied by weight ("shape:<name>")
    }

The points live in 0..1 so a mesh survives replacing the image; offsets are image
pixels. Older scenes stored a regular grid ({"cols", "rows", "shapes"}); normalize()
turns it into the same points in the same order, so their shapes keep working."""
import math
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

Point = Tuple[float, float]
EPS = 1e-9


# --- building -------------------------------------------------------------------------------
def rest_points(width: float, height: float, cols: int, rows: int) -> List[Point]:
    return [(width * c / cols, height * r / rows) for r in range(rows + 1) for c in range(cols + 1)]


def grid_triangles(cols: int, rows: int) -> List[Tuple[int, int, int]]:
    """Two triangles per cell, indices into the (cols+1)*(rows+1) grid."""
    result = []
    stride = cols + 1
    for r in range(rows):
        for c in range(cols):
            a = r * stride + c
            b, d = a + 1, a + stride
            result.append((a, b, d))
            result.append((b, d + 1, d))
    return result


triangles = grid_triangles  # the old name


def grid_hull(cols: int, rows: int) -> List[int]:
    stride = cols + 1
    top = [c for c in range(cols + 1)]
    right = [r * stride + cols for r in range(1, rows + 1)]
    bottom = [rows * stride + c for c in range(cols - 1, -1, -1)]
    left = [r * stride for r in range(rows - 1, 0, -1)]
    return top + right + bottom + left


def grid(cols: int, rows: int) -> Dict[str, Any]:
    """A regular grid over the whole picture, without deformation."""
    cols, rows = max(1, int(cols)), max(1, int(rows))
    points = [[c / cols, r / rows] for r in range(rows + 1) for c in range(cols + 1)]
    return {
        "points": points,
        "hull": grid_hull(cols, rows),
        "triangles": [list(t) for t in grid_triangles(cols, rows)],
        "base": zeros(len(points)),
        "shapes": {},
    }


def zeros(count: int) -> List[List[float]]:
    return [[0.0, 0.0] for _ in range(count)]


def empty_shape(mesh: Dict[str, Any]) -> List[List[float]]:
    return zeros(len(mesh["points"]))


def _offsets(value: Any, count: int) -> List[List[float]]:
    result = []
    for index in range(count):
        item = value[index] if isinstance(value, list) and index < len(value) else None
        try:
            result.append([float(item[0]), float(item[1])])
        except (TypeError, ValueError, IndexError):
            result.append([0.0, 0.0])
    return result


def normalize(mesh: Any) -> Optional[Dict[str, Any]]:
    """A valid mesh from whatever was saved (None stays None)."""
    if not isinstance(mesh, dict):
        return None
    if not isinstance(mesh.get("points"), list) or len(mesh["points"]) < 3:
        def size(key):
            try:
                return min(max(int(mesh.get(key, 4)), 1), 16)
            except (TypeError, ValueError):
                return 4

        built = grid(size("cols"), size("rows"))
        built["shapes"] = {str(k): _offsets(v, len(built["points"])) for k, v in (mesh.get("shapes") or {}).items()}
        built["base"] = _offsets(mesh.get("base"), len(built["points"]))
        return built
    points = []
    for item in mesh["points"]:
        try:
            points.append([float(item[0]), float(item[1])])
        except (TypeError, ValueError, IndexError):
            points.append([0.0, 0.0])
    count = len(points)
    hull = [int(i) for i in (mesh.get("hull") or []) if isinstance(i, (int, float)) and 0 <= int(i) < count]
    hull = list(dict.fromkeys(hull))
    if len(hull) < 3:
        hull = convex_hull(points)
    tris = []
    for tri in mesh.get("triangles") or []:
        try:
            a, b, c = (int(v) for v in tri)
        except (TypeError, ValueError):
            continue
        if all(0 <= v < count for v in (a, b, c)) and len({a, b, c}) == 3:
            tris.append([a, b, c])
    result = {
        "points": points,
        "hull": hull,
        "triangles": tris or triangulate(points, hull),
        "base": _offsets(mesh.get("base"), count),
        "shapes": {str(k): _offsets(v, count) for k, v in (mesh.get("shapes") or {}).items()},
    }
    return result


# --- evaluating -------------------------------------------------------------------------------
def source_points(mesh: Dict[str, Any], width: float, height: float) -> List[Point]:
    """Where the vertices sit in the picture, in image pixels."""
    return [(u * width, v * height) for u, v in mesh["points"]]


def deformed_points(
    mesh: Dict[str, Any], width: float, height: float, weights: Dict[str, float]
) -> List[Point]:
    result = [[x, y] for x, y in source_points(mesh, width, height)]
    count = len(result)
    layers = [(mesh.get("base"), 1.0)]
    layers += [(offsets, float(weights.get(name, 0.0) or 0.0)) for name, offsets in (mesh.get("shapes") or {}).items()]
    for offsets, weight in layers:
        if not weight or not isinstance(offsets, list):
            continue
        for index in range(min(count, len(offsets))):
            offset = offsets[index]
            if offset and (offset[0] or offset[1]):
                result[index][0] += float(offset[0]) * weight
                result[index][1] += float(offset[1]) * weight
    return [(x, y) for x, y in result]


def edges(mesh: Dict[str, Any]) -> List[Tuple[int, int]]:
    found = set()
    for a, b, c in mesh["triangles"]:
        for i, j in ((a, b), (b, c), (c, a)):
            found.add((min(i, j), max(i, j)))
    hull = mesh["hull"]
    for k in range(len(hull)):
        i, j = hull[k], hull[(k + 1) % len(hull)]
        found.add((min(i, j), max(i, j)))
    return sorted(found)


def hull_edges(mesh: Dict[str, Any]) -> set:
    hull = mesh["hull"]
    return {(min(hull[k], hull[(k + 1) % len(hull)]), max(hull[k], hull[(k + 1) % len(hull)])) for k in range(len(hull))}


# --- geometry ---------------------------------------------------------------------------------
def _cross(o: Sequence[float], a: Sequence[float], b: Sequence[float]) -> float:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def polygon_area(points: Sequence[Sequence[float]]) -> float:
    total = 0.0
    for k in range(len(points)):
        x1, y1 = points[k]
        x2, y2 = points[(k + 1) % len(points)]
        total += x1 * y2 - x2 * y1
    return total / 2.0


def inside_polygon(point: Sequence[float], polygon: Sequence[Sequence[float]]) -> bool:
    x, y = point
    inside = False
    for k in range(len(polygon)):
        x1, y1 = polygon[k]
        x2, y2 = polygon[(k + 1) % len(polygon)]
        if (y1 > y) != (y2 > y):
            if x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
                inside = not inside
    return inside


def segment_distance(p: Sequence[float], a: Sequence[float], b: Sequence[float]) -> Tuple[float, float]:
    """Distance from p to the segment a-b and where along it (0..1) the closest point is."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = dx * dx + dy * dy
    t = 0.0 if length == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length))
    return math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy)), t


def _segments_cross(a, b, c, d) -> bool:
    d1, d2 = _cross(c, d, a), _cross(c, d, b)
    d3, d4 = _cross(a, b, c), _cross(a, b, d)
    return ((d1 > EPS and d2 < -EPS) or (d1 < -EPS and d2 > EPS)) and ((d3 > EPS and d4 < -EPS) or (d3 < -EPS and d4 > EPS))


def is_simple(polygon: Sequence[Sequence[float]]) -> bool:
    n = len(polygon)
    if n < 3:
        return False
    for i in range(n):
        a, b = polygon[i], polygon[(i + 1) % n]
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue
            if _segments_cross(a, b, polygon[j], polygon[(j + 1) % n]):
                return False
    return True


def convex_hull(points: Sequence[Sequence[float]]) -> List[int]:
    order = sorted(range(len(points)), key=lambda i: (points[i][0], points[i][1]))
    if len(order) < 3:
        return order

    def half(indices):
        chain: List[int] = []
        for i in indices:
            while len(chain) >= 2 and _cross(points[chain[-2]], points[chain[-1]], points[i]) <= EPS:
                chain.pop()
            chain.append(i)
        return chain

    lower, upper = half(order), half(list(reversed(order)))
    return lower[:-1] + upper[:-1]


def barycentric(p: Sequence[float], a, b, c) -> Optional[Tuple[float, float, float]]:
    den = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
    if abs(den) < EPS:
        return None
    l1 = ((b[1] - c[1]) * (p[0] - c[0]) + (c[0] - b[0]) * (p[1] - c[1])) / den
    l2 = ((c[1] - a[1]) * (p[0] - c[0]) + (a[0] - c[0]) * (p[1] - c[1])) / den
    return l1, l2, 1.0 - l1 - l2


def find_triangle(p: Sequence[float], points: Sequence[Sequence[float]], tris: Iterable[Sequence[int]],
                  slack: float = 1e-6) -> Optional[Tuple[Sequence[int], Tuple[float, float, float]]]:
    for tri in tris:
        weights = barycentric(p, points[tri[0]], points[tri[1]], points[tri[2]])
        if weights is not None and min(weights) >= -slack:
            return tri, weights
    return None


# --- triangulation (constrained by the outline, Delaunay inside) --------------------------------
def _ear_clip(points: Sequence[Sequence[float]], polygon: List[int]) -> Optional[List[List[int]]]:
    ring = list(polygon)
    if polygon_area([points[i] for i in ring]) < 0:
        ring.reverse()
    result = []
    guard = 0
    while len(ring) > 3 and guard < 10000:
        guard += 1
        clipped = False
        for k in range(len(ring)):
            i0, i1, i2 = ring[k - 1], ring[k], ring[(k + 1) % len(ring)]
            a, b, c = points[i0], points[i1], points[i2]
            if _cross(a, b, c) <= EPS:
                continue
            if any(j not in (i0, i1, i2) and min(barycentric(points[j], a, b, c) or (-1, -1, -1)) > -EPS
                   for j in ring):
                continue
            result.append([i0, i1, i2])
            ring.pop(k)
            clipped = True
            break
        if not clipped:
            return None
    if len(ring) == 3:
        a, b, c = (points[i] for i in ring)
        if abs(_cross(a, b, c)) > EPS:
            result.append(list(ring))
    return result


def _ccw(points, tri) -> List[int]:
    a, b, c = tri
    return [a, b, c] if _cross(points[a], points[b], points[c]) > 0 else [a, c, b]


def _in_circle(a, b, c, d) -> bool:
    """d inside the circumcircle of the counter-clockwise a, b, c."""
    ax, ay = a[0] - d[0], a[1] - d[1]
    bx, by = b[0] - d[0], b[1] - d[1]
    cx, cy = c[0] - d[0], c[1] - d[1]
    det = (ax * ax + ay * ay) * (bx * cy - cx * by) - (bx * bx + by * by) * (ax * cy - cx * ay) \
        + (cx * cx + cy * cy) * (ax * by - bx * ay)
    return det > 1e-9


def _legalize(points, tris: List[List[int]], fixed: set) -> None:
    for _ in range(200):
        owners: Dict[Tuple[int, int], List[int]] = {}
        for index, tri in enumerate(tris):
            for k in range(3):
                i, j = tri[k], tri[(k + 1) % 3]
                owners.setdefault((min(i, j), max(i, j)), []).append(index)
        flipped = False
        touched = set()
        for edge, pair in owners.items():
            if len(pair) != 2 or edge in fixed or pair[0] in touched or pair[1] in touched:
                continue
            t1, t2 = tris[pair[0]], tris[pair[1]]
            i, j = edge
            c = next(v for v in t1 if v not in edge)
            d = next(v for v in t2 if v not in edge)
            a, b, cc = _ccw(points, [i, j, c])
            if not _in_circle(points[a], points[b], points[cc], points[d]):
                continue
            if not _segments_cross(points[c], points[d], points[i], points[j]):
                continue  # the quad is not convex: flipping would fold it
            tris[pair[0]] = _ccw(points, [c, d, i])
            tris[pair[1]] = _ccw(points, [d, c, j])
            touched.update(pair)
            flipped = True
        if not flipped:
            return


def triangulate(points: Sequence[Sequence[float]], hull: Sequence[int],
                size: Tuple[float, float] = (1.0, 1.0)) -> List[List[int]]:
    """Triangles covering the outline; the points inside are vertices too.
    `size` stretches 0..1 points to pixels, so the triangles are judged as seen."""
    w, h = size
    px = [(p[0] * w, p[1] * h) for p in points]
    polygon = list(hull)
    tris = _ear_clip(px, polygon) if len(polygon) >= 3 and is_simple([px[i] for i in polygon]) else None
    if tris is None:  # a crossed outline: fall back to the convex hull of everything
        polygon = convex_hull(px)
        tris = _ear_clip(px, polygon) or []
    tris = [_ccw(px, t) for t in tris]
    outline = [px[i] for i in polygon]
    on_hull = set(polygon)
    for index in range(len(px)):
        if index in on_hull or not inside_polygon(px[index], outline):
            continue
        found = find_triangle(px[index], px, tris, 1e-9)
        if found is None:
            continue
        tri, weights = found
        position = tris.index(list(tri))
        a, b, c = tri
        zero = [k for k, wgt in enumerate(weights) if abs(wgt) < 1e-7]
        if zero:  # on an edge: split both triangles that share it
            k = zero[0]
            opposite = (a, b, c)[k]
            e1, e2 = [v for v in (a, b, c) if v != opposite]
            tris.pop(position)
            tris += [_ccw(px, [opposite, e1, index]), _ccw(px, [opposite, e2, index])]
            other = next((t for t in tris if e1 in t and e2 in t and index not in t), None)
            if other is not None:
                tris.remove(other)
                far = next(v for v in other if v not in (e1, e2))
                tris += [_ccw(px, [far, e1, index]), _ccw(px, [far, e2, index])]
        else:
            tris.pop(position)
            tris += [_ccw(px, [a, b, index]), _ccw(px, [b, c, index]), _ccw(px, [c, a, index])]
    fixed = {(min(polygon[k], polygon[(k + 1) % len(polygon)]), max(polygon[k], polygon[(k + 1) % len(polygon)]))
             for k in range(len(polygon))}
    _legalize(px, tris, fixed)
    return [list(t) for t in tris if abs(_cross(px[t[0]], px[t[1]], px[t[2]])) > EPS]


# --- editing (every function returns a new mesh) ------------------------------------------------
def _copy(mesh: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "points": [list(p) for p in mesh["points"]],
        "hull": list(mesh["hull"]),
        "triangles": [list(t) for t in mesh["triangles"]],
        "base": [list(o) for o in mesh["base"]],
        "shapes": {k: [list(o) for o in v] for k, v in (mesh.get("shapes") or {}).items()},
    }


def _layers(mesh: Dict[str, Any]) -> List[List[List[float]]]:
    return [mesh["base"], *mesh["shapes"].values()]


def interpolate_offsets(mesh: Dict[str, Any], uv: Sequence[float], size: Tuple[float, float]) -> List[List[float]]:
    """The offsets (base, then every shape) a vertex would have at `uv`, so adding it
    does not change the picture."""
    w, h = size
    px = [(p[0] * w, p[1] * h) for p in mesh["points"]]
    target = (uv[0] * w, uv[1] * h)
    found = find_triangle(target, px, mesh["triangles"], 1e-6)
    result = []
    if found is not None:
        tri, weights = found
        for layer in _layers(mesh):
            result.append([sum(layer[v][axis] * wgt for v, wgt in zip(tri, weights)) for axis in (0, 1)])
        return result
    nearest = min(range(len(px)), key=lambda i: math.hypot(px[i][0] - target[0], px[i][1] - target[1]))
    return [list(layer[nearest]) for layer in _layers(mesh)]


def _push(mesh: Dict[str, Any], uv: Sequence[float], offsets: List[List[float]]) -> int:
    mesh["points"].append([round(float(uv[0]), 5), round(float(uv[1]), 5)])
    for layer, offset in zip(_layers(mesh), offsets):
        layer.append([round(offset[0], 2), round(offset[1], 2)])
    return len(mesh["points"]) - 1


def _retriangulate(mesh: Dict[str, Any], size: Tuple[float, float]) -> Dict[str, Any]:
    mesh["triangles"] = triangulate(mesh["points"], mesh["hull"], size)
    return mesh


def add_point(mesh: Dict[str, Any], uv: Sequence[float], size: Tuple[float, float]) -> Tuple[Dict[str, Any], int]:
    """A new vertex at `uv`. Outside the outline it becomes part of the outline
    (between the two outline points it disturbs least)."""
    result = _copy(mesh)
    w, h = size
    index = _push(result, uv, interpolate_offsets(mesh, uv, size))
    outline = [(result["points"][i][0] * w, result["points"][i][1] * h) for i in result["hull"]]
    p = (uv[0] * w, uv[1] * h)
    if not inside_polygon(p, outline):
        best, best_cost = 0, None
        for k in range(len(outline)):
            a, b = outline[k], outline[(k + 1) % len(outline)]
            candidate = outline[:k + 1] + [p] + outline[k + 1:]
            cost = math.hypot(p[0] - a[0], p[1] - a[1]) + math.hypot(p[0] - b[0], p[1] - b[1]) - math.hypot(b[0] - a[0], b[1] - a[1])
            if not is_simple(candidate):
                cost += 1e9
            if best_cost is None or cost < best_cost:
                best, best_cost = k, cost
        result["hull"].insert(best + 1, index)
    return _retriangulate(result, size), index


def split_edge(mesh: Dict[str, Any], i: int, j: int, t: float, size: Tuple[float, float]) -> Tuple[Dict[str, Any], int]:
    """A new vertex on the edge i-j (t = 0..1 along it); on the outline it joins the outline."""
    result = _copy(mesh)
    a, b = mesh["points"][i], mesh["points"][j]
    uv = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
    offsets = [[layer[i][axis] + (layer[j][axis] - layer[i][axis]) * t for axis in (0, 1)] for layer in _layers(mesh)]
    index = _push(result, uv, offsets)
    hull = result["hull"]
    for k in range(len(hull)):
        if {hull[k], hull[(k + 1) % len(hull)]} == {i, j}:
            hull.insert(k + 1, index)
            break
    return _retriangulate(result, size), index


def delete_points(mesh: Dict[str, Any], indices: Iterable[int], size: Tuple[float, float]) -> Optional[Dict[str, Any]]:
    """Without these vertices; None when fewer than three outline points would stay."""
    gone = set(indices)
    if len([i for i in mesh["hull"] if i not in gone]) < 3:
        return None
    keep = [i for i in range(len(mesh["points"])) if i not in gone]
    new_index = {old: new for new, old in enumerate(keep)}
    result = {
        "points": [list(mesh["points"][i]) for i in keep],
        "hull": [new_index[i] for i in mesh["hull"] if i in new_index],
        "triangles": [],
        "base": [list(mesh["base"][i]) for i in keep],
        "shapes": {k: [list(v[i]) for i in keep] for k, v in mesh["shapes"].items()},
    }
    return _retriangulate(result, size)


def move_points(mesh: Dict[str, Any], moves: Dict[int, Sequence[float]], size: Optional[Tuple[float, float]] = None
                ) -> Dict[str, Any]:
    """Vertices to new places in the picture (their deformation stays). Without
    `size` the triangles are kept (while dragging); with it they are rebuilt."""
    result = _copy(mesh)
    for index, uv in moves.items():
        result["points"][index] = [round(float(uv[0]), 5), round(float(uv[1]), 5)]
    return _retriangulate(result, size) if size else result


def resample(mesh: Dict[str, Any], points: List[List[float]], hull: List[int], size: Tuple[float, float]) -> Dict[str, Any]:
    """A new set of vertices that keeps the deformation of the old one."""
    result = {"points": [[round(u, 5), round(v, 5)] for u, v in points], "hull": list(hull), "triangles": [],
              "base": [], "shapes": {k: [] for k in mesh["shapes"]}}
    for uv in points:
        offsets = interpolate_offsets(mesh, uv, size)
        for layer, offset in zip(_layers(result), offsets):
            layer.append([round(offset[0], 2), round(offset[1], 2)])
    return _retriangulate(result, size)


def rebuild_grid(mesh: Dict[str, Any], cols: int, rows: int, size: Tuple[float, float]) -> Dict[str, Any]:
    fresh = grid(cols, rows)
    result = resample(mesh, fresh["points"], fresh["hull"], size)
    result["triangles"] = fresh["triangles"]
    return result


def fill_outline(outline: List[Sequence[float]], spacing: float, size: Tuple[float, float]) -> Tuple[List[List[float]], List[int]]:
    """Points for a mesh along `outline` (image px) with vertices inside every
    `spacing` px. Returns 0..1 points and the outline's indices."""
    w, h = size
    if polygon_area(outline) < 0:
        outline = list(reversed(outline))
    points = [[x / w, y / h] for x, y in outline]
    hull = list(range(len(points)))
    if spacing > 0:
        xs, ys = [p[0] for p in outline], [p[1] for p in outline]
        y = min(ys) + spacing / 2
        row = 0
        while y < max(ys):
            x = min(xs) + spacing / 2 + (spacing / 2 if row % 2 else 0)  # staggered rows: even triangles
            while x < max(xs):
                if inside_polygon((x, y), outline) and all(
                        segment_distance((x, y), outline[k], outline[(k + 1) % len(outline)])[0] > spacing * 0.45
                        for k in range(len(outline))):
                    points.append([x / w, y / h])
                x += spacing
            y += spacing * 0.87
            row += 1
    return points, hull


def from_outline(mesh: Optional[Dict[str, Any]], outline: List[Sequence[float]], spacing: float,
                 size: Tuple[float, float]) -> Dict[str, Any]:
    """A mesh following a drawn or traced outline, keeping the old deformation if any."""
    points, hull = fill_outline(outline, spacing, size)
    if mesh is None:
        result = {"points": [[round(u, 5), round(v, 5)] for u, v in points], "hull": hull, "triangles": [],
                  "base": zeros(len(points)), "shapes": {}}
        return _retriangulate(result, size)
    return resample(mesh, points, hull, size)


def apply_shape(mesh: Dict[str, Any], name: str, weight: float = 1.0) -> Dict[str, Any]:
    """Add a shape's deformation to the base and drop the shape."""
    result = _copy(mesh)
    shape = result["shapes"].pop(name, None)
    if shape:
        result["base"] = [[round(b[0] + s[0] * weight, 2), round(b[1] + s[1] * weight, 2)] for b, s in zip(result["base"], shape)]
    return result


# --- tracing the picture's outline -------------------------------------------------------------
def _simplify(points: List[Point], tolerance: float) -> List[Point]:
    """Douglas-Peucker on an open polyline."""
    if len(points) < 3:
        return points
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        start, end = stack.pop()
        best, best_d = None, tolerance
        for k in range(start + 1, end):
            d, _ = segment_distance(points[k], points[start], points[end])
            if d > best_d:
                best, best_d = k, d
        if best is not None:
            keep[best] = True
            stack += [(start, best), (best, end)]
    return [p for p, k in zip(points, keep) if k]


def _simplify_ring(ring: List[Point], tolerance: float) -> List[Point]:
    if len(ring) < 4:
        return ring
    # split at the two points farthest apart so both halves are open polylines
    first = 0
    far = max(range(len(ring)), key=lambda k: math.hypot(ring[k][0] - ring[0][0], ring[k][1] - ring[0][1]))
    a = _simplify(ring[first:far + 1], tolerance)
    b = _simplify(ring[far:] + [ring[0]], tolerance)
    return a[:-1] + b[:-1]


def trace_outline(alpha, margin: float = 6.0, detail: float = 3.0, max_points: int = 48,
                  threshold: int = 8) -> Optional[List[Point]]:
    """The outline around the visible part of a picture (alpha: a 2D numpy array,
    0..255), `margin` px outside it, as image px. None for an empty picture."""
    import numpy as np

    alpha = np.asarray(alpha)
    height, width = alpha.shape
    step = max(1, int(math.ceil(max(width, height) / 160)))
    rows, cols = int(math.ceil(height / step)), int(math.ceil(width / step))
    padded = np.zeros((rows * step, cols * step), dtype=alpha.dtype)
    padded[:height, :width] = alpha
    mask = padded.reshape(rows, step, cols, step).max(axis=(1, 3)) > threshold
    if not mask.any():
        return None
    grow = int(round(margin / step))
    for _ in range(max(grow, 0)):
        bigger = mask.copy()
        bigger[1:, :] |= mask[:-1, :]
        bigger[:-1, :] |= mask[1:, :]
        bigger[:, 1:] |= mask[:, :-1]
        bigger[:, :-1] |= mask[:, 1:]
        mask = bigger
    # Separate islands are joined: grow until one piece is left (or give up and wrap them all).
    for _ in range(12):
        if _pieces(mask) <= 1:
            break
        bigger = mask.copy()
        bigger[1:, :] |= mask[:-1, :]
        bigger[:-1, :] |= mask[1:, :]
        bigger[:, 1:] |= mask[:, :-1]
        bigger[:, :-1] |= mask[:, 1:]
        mask = bigger
    if _pieces(mask) > 1:  # islands too far apart: one outline around all of them
        ys, xs = np.nonzero(mask)
        corners = [(float(x) + dx, float(y) + dy) for x, y in zip(xs, ys) for dx in (0.5, 1.5) for dy in (0.5, 1.5)]
        ring = [corners[i] for i in convex_hull(corners)]
    else:
        ring = _outer_ring(mask)
    if ring is None:
        return None
    points = [((x - 0.5) * step, (y - 0.5) * step) for x, y in ring]
    def edge(value: float, limit: float) -> float:  # onto the picture's border when that close
        value = min(max(value, 0.0), limit)
        return 0.0 if value <= step else limit if value >= limit - step else value

    points = [(edge(x, float(width)), edge(y, float(height))) for x, y in points]
    deduped: List[Point] = []
    for p in points:
        if not deduped or math.hypot(p[0] - deduped[-1][0], p[1] - deduped[-1][1]) > 1e-6:
            deduped.append(p)
    tolerance = max(detail, step * 0.75)
    result = _simplify_ring(deduped, tolerance)
    while len(result) > max_points:
        tolerance *= 1.4
        result = _simplify_ring(deduped, tolerance)
    if len(result) < 3 or not is_simple(result):
        hull = convex_hull(deduped)
        result = [deduped[i] for i in hull]
    return result


def _pieces(mask) -> int:
    import numpy as np

    seen = np.zeros_like(mask, dtype=bool)
    count = 0
    rows, cols = mask.shape
    for start in zip(*np.nonzero(mask)):
        if seen[start]:
            continue
        count += 1
        if count > 1:
            return count
        stack = [start]
        seen[start] = True
        while stack:
            r, c = stack.pop()
            for nr, nc in ((r + 1, c), (r - 1, c), (r, c + 1), (r, c - 1)):
                if 0 <= nr < rows and 0 <= nc < cols and mask[nr, nc] and not seen[nr, nc]:
                    seen[nr, nc] = True
                    stack.append((nr, nc))
    return count


def _outer_ring(mask) -> Optional[List[Point]]:
    """Marching squares on the padded mask; the longest closed loop, in sample units."""
    import numpy as np

    grid_ = np.pad(mask, 1).astype(np.uint8)
    rows, cols = grid_.shape
    links: Dict[Point, List[Point]] = {}

    def link(a: Point, b: Point) -> None:
        links.setdefault(a, []).append(b)
        links.setdefault(b, []).append(a)

    for r in range(rows - 1):
        for c in range(cols - 1):
            tl, tr, br, bl = grid_[r, c], grid_[r, c + 1], grid_[r + 1, c + 1], grid_[r + 1, c]
            code = tl * 8 + tr * 4 + br * 2 + bl
            if code in (0, 15):
                continue
            top, right = (c + 0.5, float(r)), (c + 1.0, r + 0.5)
            bottom, left = (c + 0.5, r + 1.0), (float(c), r + 0.5)
            pairs = {
                1: [(left, bottom)], 2: [(bottom, right)], 3: [(left, right)], 4: [(top, right)],
                5: [(left, top), (bottom, right)], 6: [(top, bottom)], 7: [(left, top)], 8: [(left, top)],
                9: [(top, bottom)], 10: [(left, bottom), (top, right)], 11: [(top, right)], 12: [(left, right)],
                13: [(bottom, right)], 14: [(left, bottom)],
            }[code]
            for a, b in pairs:
                link(a, b)
    used = set()
    best: Optional[List[Point]] = None
    for start in list(links):
        if start in used:
            continue
        loop = [start]
        used.add(start)
        previous, current = None, start
        while True:
            nxt = next((p for p in links[current] if p != previous and (p not in used or p == start)), None)
            if nxt is None or nxt == start:
                break
            loop.append(nxt)
            used.add(nxt)
            previous, current = current, nxt
        if len(loop) >= 3 and (best is None or abs(polygon_area(loop)) > abs(polygon_area(best))):
            best = loop
    return best
