import itertools
from types import SimpleNamespace

from PySide6.QtCore import QObject, QPointF, QRectF, QSizeF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QImage, QPainter, QPainterPath, QPen, QPixmap


def norm(value):
    if isinstance(value, (bool, int, str)) or value is None:
        return value
    if isinstance(value, float):
        return round(value, 4)
    if isinstance(value, (QRectF,)):
        return ["rect", round(value.x(), 3), round(value.y(), 3), round(value.width(), 3), round(value.height(), 3)]
    if isinstance(value, (QPointF,)):
        return ["pt", round(value.x(), 3), round(value.y(), 3)]
    if isinstance(value, QSizeF):
        return ["size", round(value.width(), 3), round(value.height(), 3)]
    if isinstance(value, QColor):
        return ["color", value.name(QColor.HexArgb)]
    if isinstance(value, QPen):
        return ["pen", norm(value.color()), round(value.widthF(), 3), norm(value.style()), norm(value.capStyle())]
    if isinstance(value, QBrush):
        return ["brush", norm(value.color()), norm(value.style())]
    if isinstance(value, QFont):
        return ["font", round(value.pointSizeF(), 2), int(value.weight())]
    if isinstance(value, QPainterPath):
        return ["path", norm(value.boundingRect())]
    if isinstance(value, QPixmap):
        return ["pixmap", value.width(), value.height()]
    if isinstance(value, (list, tuple)):
        return [norm(v) for v in value]
    inner = getattr(value, "value", None)
    if isinstance(inner, int):
        return inner
    try:
        return int(value)
    except (TypeError, ValueError):
        return type(value).__name__


class Recorder:
    def __init__(self, width=400, height=300):
        self.image = QImage(width, height, QImage.Format_ARGB32)
        self.image.fill(0)
        self.painter = QPainter(self.image)
        self.log = []

    def __getattr__(self, name):
        target = getattr(self.painter, name)

        def call(*args, **kwargs):
            self.log.append([name, norm(args), norm(kwargs)])
            result = target(*args, **kwargs)
            if name in ("font", "opacity", "pen", "brush"):
                return result
            return result

        return call

    def finish(self):
        self.painter.end()
        return self.log


class StubMetrics:
    def __init__(self, font):
        pass

    def horizontalAdvance(self, text):
        return 7.0 * len(text)

    def elidedText(self, text, mode, width):
        limit = max(int(width // 7), 1)
        return text if len(text) <= limit else text[:limit - 1] + "~"
