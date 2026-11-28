"""Icons and cursors of the Studio's tools, drawn like app/ui/icons.py (a 20×20
grid of lines) and registered there, so `icons.icon("tool_rotate")` works.
The Studio window calls register(); the main app never needs them."""
import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QCursor, QPainter, QPainterPath, QPixmap

from app.ui import icons


def _pointer(p: QPainter) -> None:
    path = QPainterPath(QPointF(5, 3))
    for x, y in ((5, 16), (8.6, 12.6), (11.2, 17.5), (13.4, 16.4), (10.9, 11.6), (15.6, 11.4)):
        path.lineTo(x, y)
    path.closeSubpath()
    p.drawPath(path)


def _rotate(p: QPainter) -> None:
    p.drawArc(QRectF(3.5, 3.5, 13, 13), 40 * 16, 280 * 16)
    tip = QPointF(10 + 6.5 * math.cos(math.radians(40)), 10 - 6.5 * math.sin(math.radians(40)))
    p.drawPolyline([tip + QPointF(-3.4, -0.6), tip, tip + QPointF(-0.4, -3.4)])
    p.drawEllipse(QPointF(10, 10), 1.2, 1.2)


def _scale(p: QPainter) -> None:
    p.drawRect(QRectF(3, 9, 8, 8))
    p.drawLine(QPointF(9, 11), QPointF(16.5, 3.5))
    p.drawPolyline([QPointF(11.5, 3.5), QPointF(16.5, 3.5), QPointF(16.5, 8.5)])


def _pivot(p: QPainter) -> None:
    p.drawEllipse(QPointF(10, 10), 4.5, 4.5)
    for a, b in (((10, 2.5), (10, 6)), ((10, 14), (10, 17.5)), ((2.5, 10), (6, 10)), ((14, 10), (17.5, 10))):
        p.drawLine(QPointF(*a), QPointF(*b))


def _warp(p: QPainter) -> None:
    for i in range(3):
        y = 4 + i * 6
        path = QPainterPath(QPointF(3, y))
        path.cubicTo(QPointF(8, y - 2.4), QPointF(12, y + 2.4), QPointF(17, y))
        p.drawPath(path)
    for i in range(3):
        x = 4 + i * 6
        path = QPainterPath(QPointF(x, 3))
        path.cubicTo(QPointF(x + 2.4, 8), QPointF(x - 2.4, 12), QPointF(x, 17))
        p.drawPath(path)


def _hand(p: QPainter) -> None:
    path = QPainterPath(QPointF(6, 11))
    path.lineTo(6, 5.5)
    path.quadTo(6, 4, 7.4, 4)
    path.quadTo(8.8, 4, 8.8, 5.5)
    path.lineTo(8.8, 9)
    path.lineTo(8.8, 3.8)
    path.quadTo(8.8, 2.4, 10.2, 2.4)
    path.quadTo(11.6, 2.4, 11.6, 3.8)
    path.lineTo(11.6, 9)
    path.lineTo(11.6, 4.8)
    path.quadTo(11.6, 3.4, 13, 3.4)
    path.quadTo(14.4, 3.4, 14.4, 4.8)
    path.lineTo(14.4, 12)
    path.quadTo(14.4, 17.5, 9.6, 17.5)
    path.quadTo(6.6, 17.5, 4.8, 14.6)
    path.lineTo(3.2, 11.8)
    path.quadTo(2.6, 10.6, 3.8, 10.1)
    path.quadTo(5, 9.6, 6, 11)
    p.drawPath(path)


def _zoom(p: QPainter) -> None:
    p.drawEllipse(QPointF(8.5, 8.5), 5.5, 5.5)
    p.drawLine(QPointF(12.6, 12.6), QPointF(17, 17))
    p.drawLine(QPointF(6, 8.5), QPointF(11, 8.5))
    p.drawLine(QPointF(8.5, 6), QPointF(8.5, 11))


def _zoom_out(p: QPainter) -> None:
    p.drawEllipse(QPointF(8.5, 8.5), 5.5, 5.5)
    p.drawLine(QPointF(12.6, 12.6), QPointF(17, 17))
    p.drawLine(QPointF(6, 8.5), QPointF(11, 8.5))


def _fit(p: QPainter) -> None:
    for (x, y), (dx, dy) in (((3, 3), (1, 1)), ((17, 3), (-1, 1)), ((3, 17), (1, -1)), ((17, 17), (-1, -1))):
        p.drawPolyline([QPointF(x, y + dy * 4), QPointF(x, y), QPointF(x + dx * 4, y)])
    p.drawRect(QRectF(7, 7, 6, 6))


def _onion(p: QPainter) -> None:
    p.drawEllipse(QPointF(7.5, 10), 4.5, 5.5)
    p.drawArc(QRectF(8, 4.5, 9, 11), -70 * 16, 140 * 16)


def _snap(p: QPainter) -> None:
    path = QPainterPath(QPointF(5, 3))
    path.lineTo(5, 10)
    path.arcTo(QRectF(5, 5, 10, 10), 180, 180)
    path.lineTo(15, 3)
    p.drawPath(path)
    p.drawLine(QPointF(3, 3), QPointF(7.5, 3))
    p.drawLine(QPointF(12.5, 3), QPointF(17, 3))


def _layers(p: QPainter) -> None:
    for dy in (0, 4.5):
        path = QPainterPath(QPointF(10, 3.5 + dy))
        for x, y in ((17, 7 + dy), (10, 10.5 + dy), (3, 7 + dy)):
            path.lineTo(x, y)
        path.closeSubpath()
        p.drawPath(path)


def _mesh_edit(p: QPainter) -> None:
    """A triangle mesh with a new point."""
    a, b, c, d = QPointF(3, 16), QPointF(9, 4), QPointF(15.5, 13), QPointF(8.5, 12)
    for u, v in ((a, b), (b, c), (c, a), (a, d), (b, d), (c, d)):
        p.drawLine(u, v)
    p.drawLine(QPointF(15.5, 2.5), QPointF(15.5, 8.5))
    p.drawLine(QPointF(12.5, 5.5), QPointF(18.5, 5.5))


def _mesh_trace(p: QPainter) -> None:
    """An outline around a shape, following it."""
    blob = QPainterPath(QPointF(7, 6))
    blob.cubicTo(QPointF(11, 3), QPointF(15, 6), QPointF(13, 10))
    blob.cubicTo(QPointF(16, 14), QPointF(9, 16), QPointF(7, 13))
    blob.cubicTo(QPointF(4, 12), QPointF(4, 8), QPointF(7, 6))
    p.drawPath(blob)
    for x, y in ((3, 4), (16.5, 3.5), (17.5, 15.5), (3, 17)):
        p.drawEllipse(QPointF(x, y), 1.1, 1.1)


def _mesh_draw(p: QPainter) -> None:
    """A pen drawing an outline point by point."""
    p.drawPolyline([QPointF(3, 15), QPointF(3, 6), QPointF(9, 3)])
    for x, y in ((3, 15), (3, 6), (9, 3)):
        p.drawEllipse(QPointF(x, y), 1.3, 1.3)
    p.drawLine(QPointF(9, 16), QPointF(16, 9))
    p.drawLine(QPointF(16, 9), QPointF(18, 11))
    p.drawLine(QPointF(18, 11), QPointF(11, 18))
    p.drawLine(QPointF(11, 18), QPointF(8, 18.5))
    p.drawLine(QPointF(8, 18.5), QPointF(9, 16))


def _more(p: QPainter) -> None:
    for x in (5, 10, 15):
        p.drawEllipse(QPointF(x, 10), 1.2, 1.2)


_TOOL_DRAWERS = {
    "tool_select": _pointer,
    "tool_rotate": _rotate,
    "tool_scale": _scale,
    "tool_pivot": _pivot,
    "tool_mesh": _warp,
    "tool_hand": _hand,
    "tool_zoom": _zoom,
    "zoom_out": _zoom_out,
    "fit": _fit,
    "onion": _onion,
    "snap": _snap,
    "layers": _layers,
    "mesh_edit": _mesh_edit,
    "mesh_trace": _mesh_trace,
    "mesh_draw": _mesh_draw,
    "more": _more,
}


def register() -> None:
    """Make the tool icons available through icons.icon() / icons.pixmap()."""
    icons._DRAWERS.update(_TOOL_DRAWERS)
    icons._DRAWERS.setdefault("mesh_points", icons._DRAWERS["points"])
    icons._DRAWERS.setdefault("mesh_brush", icons._DRAWERS["brush"])


register()


def cursor(kind: str, hot_x: int = 10, hot_y: int = 10) -> QCursor:
    """A tool's icon as a mouse cursor: white lines with a dark outline, readable on
    any picture (as drawing apps do)."""
    size, dpr = 24, 2.0
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    rect = QRectF(2, 2, 20, 20)
    icons.paint(p, kind, rect, "#101114", stroke=3.4)
    icons.paint(p, kind, rect, "#FFFFFF", stroke=1.4)
    p.end()
    return QCursor(pm, hot_x + 2, hot_y + 2)

