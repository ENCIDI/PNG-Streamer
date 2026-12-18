"""Draws a widget with Qt by the same rules as its page in OBS (app/assets/panel/widget.html):
the same boxes, font sizes in pixels, line height 1.2, stroke outside the letters,
border inside the box, images fitted like CSS object-fit."""
from pathlib import Path
from typing import Any, Dict, List, Optional

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen, QPixmap, QTextLayout,
                           QTextOption, QTransform)

from app.modules.widgets import store

LINE_HEIGHT = 1.2


class AssetCache:
    def __init__(self) -> None:
        self._pixmaps: Dict[str, Optional[QPixmap]] = {}

    def pixmap(self, widget_id: str, name: str) -> Optional[QPixmap]:
        key = f"{widget_id}/{name}"
        if key not in self._pixmaps:
            path = store.asset_path(widget_id, name) if name else None
            pixmap = QPixmap(str(path)) if path else QPixmap()
            self._pixmaps[key] = None if pixmap.isNull() else pixmap
        return self._pixmaps[key]

    def clear(self) -> None:
        self._pixmaps.clear()


def _font(element: Dict[str, Any]) -> QFont:
    font = QFont(element["font"])
    font.setFamilies([element["font"], "Inter", "sans-serif"])
    font.setPixelSize(max(1, int(round(element["size"]))))
    font.setWeight(QFont.DemiBold if element["bold"] else QFont.Normal)
    font.setItalic(bool(element["italic"]))
    return font


def text_lines(text: str, font: QFont, width: float) -> List[tuple]:
    """(line text, x offset inside the line box width, natural width) for wrapped text."""
    lines = []
    for paragraph in text.split("\n"):
        layout = QTextLayout(paragraph, font)
        option = QTextOption()
        option.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        layout.setTextOption(option)
        layout.beginLayout()
        while True:
            line = layout.createLine()
            if not line.isValid():
                break
            line.setLineWidth(max(1.0, width))
            lines.append((paragraph[line.textStart():line.textStart() + line.textLength()].rstrip(),
                          line.naturalTextWidth()))
        layout.endLayout()
        if not paragraph:
            lines.append(("", 0.0))
    return lines


def paint_text(p: QPainter, element: Dict[str, Any], rect: QRectF) -> None:
    font = _font(element)
    metrics = QFontMetricsF(font)
    line_height = font.pixelSize() * LINE_HEIGHT
    lines = text_lines(element.get("text", ""), font, rect.width())
    total = line_height * len(lines)
    y = rect.top() + (rect.height() - total) / 2
    path = QPainterPath()
    for text, natural in lines:
        if element["align"] == "left":
            x = rect.left()
        elif element["align"] == "right":
            x = rect.right() - natural
        else:
            x = rect.left() + (rect.width() - natural) / 2
        baseline = y + (line_height - (metrics.ascent() + metrics.descent())) / 2 + metrics.ascent()
        path.addText(QPointF(x, baseline), font, text)
        y += line_height
    if element["shadow"]:
        p.save()
        p.translate(0, 2)
        shadow = QColor(0, 0, 0, 120)
        p.fillPath(path, shadow)
        p.restore()
    stroke = float(element["stroke_width"])
    if stroke > 0:
        p.strokePath(path, QPen(QColor(element["stroke"]), stroke * 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.fillPath(path, QColor(element["color"]))


def paint_image(p: QPainter, element: Dict[str, Any], rect: QRectF, pixmap: Optional[QPixmap]) -> None:
    if pixmap is None:
        return
    if element["fit"] == "stretch":
        p.drawPixmap(rect, pixmap, QRectF(pixmap.rect()))
        return
    scale_x, scale_y = rect.width() / pixmap.width(), rect.height() / pixmap.height()
    scale = min(scale_x, scale_y) if element["fit"] == "contain" else max(scale_x, scale_y)
    w, h = pixmap.width() * scale, pixmap.height() * scale
    target = QRectF(rect.center().x() - w / 2, rect.center().y() - h / 2, w, h)
    p.save()
    p.setClipRect(rect)
    p.drawPixmap(target, pixmap, QRectF(pixmap.rect()))
    p.restore()


def paint_shape(p: QPainter, element: Dict[str, Any], rect: QRectF) -> None:
    fill = QColor(element["fill"])
    fill.setAlphaF(element["fill_opacity"] / 100.0)
    radius = min(element["radius"], rect.width() / 2, rect.height() / 2)
    p.setPen(Qt.NoPen)
    p.setBrush(fill)
    p.drawRoundedRect(rect, radius, radius)
    width = element["border_width"]
    if width > 0:
        p.setPen(QPen(QColor(element["border"]), width))
        p.setBrush(Qt.NoBrush)
        inner = rect.adjusted(width / 2, width / 2, -width / 2, -width / 2)
        p.drawRoundedRect(inner, max(0.0, radius - width / 2), max(0.0, radius - width / 2))


def paint_progress(p: QPainter, element: Dict[str, Any], rect: QRectF) -> None:
    radius = min(element["radius"], rect.width() / 2, rect.height() / 2)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(element["back"]))
    p.drawRoundedRect(rect, radius, radius)
    fraction = float(element.get("fraction", 0))
    if fraction > 0:
        p.save()
        clip = QPainterPath()
        clip.addRoundedRect(rect, radius, radius)
        p.setClipPath(clip)
        p.setBrush(QColor(element["fill"]))
        p.drawRoundedRect(QRectF(rect.left(), rect.top(), rect.width() * fraction, rect.height()), radius, radius)
        p.restore()


def paint_element(p: QPainter, widget_id: str, element: Dict[str, Any], cache: AssetCache) -> None:
    rect = QRectF(element["x"], element["y"], element["w"], element["h"])
    p.save()
    p.setOpacity(p.opacity() * element["opacity"] / 100.0)
    kind = element["type"]
    if kind == "text":
        paint_text(p, element, rect)
    elif kind == "image":
        paint_image(p, element, rect, cache.pixmap(widget_id, element["asset"]))
    elif kind == "shape":
        paint_shape(p, element, rect)
    elif kind == "progress":
        paint_progress(p, element, rect)
    p.restore()


COLOR_FIELD = {"text": "color", "shape": "fill", "progress": "fill"}


def posed(element: Dict[str, Any], pose: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """The element with its animated colour, image and opacity applied (position and transform stay apart)."""
    if not pose:
        return element
    made = dict(element)
    if "opacity" in pose:
        made["opacity"] = pose["opacity"]
    if "color" in pose and element["type"] in COLOR_FIELD:
        made[COLOR_FIELD[element["type"]]] = pose["color"]
    if "asset" in pose and element["type"] == "image":
        made["asset"] = pose["asset"]
    return made


def pose_origin(element: Dict[str, Any], pose: Optional[Dict[str, Any]]) -> QPointF:
    pose = pose or {}
    return QPointF(pose.get("x", element["x"]), pose.get("y", element["y"]))


def pose_transform(element: Dict[str, Any], pose: Optional[Dict[str, Any]]) -> QTransform:
    """Rotation and scale about the element's pivot, in the element's own coordinates."""
    pose = pose or {}
    px, py = element["w"] * element.get("pivot_x", 50) / 100.0, element["h"] * element.get("pivot_y", 50) / 100.0
    transform = QTransform()
    transform.translate(px, py)
    transform.rotate(pose.get("rotation", 0.0))
    transform.scale(pose.get("scale_x", 1.0), pose.get("scale_y", 1.0))
    transform.translate(-px, -py)
    return transform


def paint_posed(p: QPainter, widget_id: str, element: Dict[str, Any], pose: Optional[Dict[str, Any]],
                cache: AssetCache) -> None:
    if pose and not pose.get("visible", 1):
        return
    origin = pose_origin(element, pose)
    p.save()
    p.translate(origin)
    p.setTransform(pose_transform(element, pose), True)
    paint_element(p, widget_id, {**posed(element, pose), "x": 0, "y": 0}, cache)
    p.restore()


def paint_widget(p: QPainter, widget: Dict[str, Any], elements: List[Dict[str, Any]], cache: AssetCache,
                 poses: Optional[Dict[str, Dict[str, Any]]] = None) -> None:
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    p.setRenderHint(QPainter.TextAntialiasing)
    for element in elements:
        paint_posed(p, widget["id"], element, (poses or {}).get(element["id"]), cache)


def render(widget: Dict[str, Any], elements: List[Dict[str, Any]], cache: Optional[AssetCache] = None,
           poses: Optional[Dict[str, Dict[str, Any]]] = None):
    """The widget as a transparent QImage (for tests and thumbnails)."""
    from PySide6.QtGui import QImage

    image = QImage(widget["size"][0], widget["size"][1], QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    paint_widget(painter, widget, elements, cache or AssetCache(), poses)
    painter.end()
    return image


def fonts_folder() -> Path:
    from app import paths

    return paths.RESOURCES_DIR / "assets" / "fonts"
