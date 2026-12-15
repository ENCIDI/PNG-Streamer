"""Draws an evaluator render list with QPainter (the browser widget draws the
same list on a canvas)."""
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPixmap, QPolygonF, QRadialGradient, QTransform
from PySide6.QtWidgets import QSizePolicy, QWidget

from app.studio import project as pj
from app.ui import theme

_COMPOSITION = {
    "normal": QPainter.CompositionMode_SourceOver,
    "add": QPainter.CompositionMode_Plus,
    "multiply": QPainter.CompositionMode_Multiply,
    "screen": QPainter.CompositionMode_Screen,
}


class AssetCache:
    """Pixmaps of one avatar project, reloaded when files change."""

    def __init__(self) -> None:
        self.avatar_id: Optional[str] = None
        self._files: Dict[str, Tuple[Path, int]] = {}
        self._pixmaps: Dict[Tuple[str, int], QPixmap] = {}
        self._tinted: Dict[Tuple[Any, ...], QPixmap] = {}

    def set_project(self, avatar_id: Optional[str], doc: Optional[Dict[str, Any]]) -> None:
        self.avatar_id = avatar_id
        self._files = {}
        if avatar_id is None or doc is None:
            return
        for asset in doc.get("assets", []):
            path = pj.assets_dir(avatar_id) / Path(str(asset["file"])).name
            try:
                self._files[asset["id"]] = (path, path.stat().st_mtime_ns)
            except OSError:
                continue

    def pixmap(self, asset_id: str) -> Optional[QPixmap]:
        entry = self._files.get(asset_id)
        if entry is None:
            return None
        key = (str(entry[0]), entry[1])
        pm = self._pixmaps.get(key)
        if pm is None:
            pm = QPixmap(str(entry[0]))
            if pm.isNull():
                return None
            if len(self._pixmaps) > 512:
                self._pixmaps.clear()
            self._pixmaps[key] = pm
        return pm

    def tinted(self, asset_id: str, tint: List[float]) -> Optional[QPixmap]:
        base = self.pixmap(asset_id)
        if base is None:
            return None
        key = (asset_id, *tint, base.cacheKey())
        pm = self._tinted.get(key)
        if pm is None:
            pm = QPixmap(base)
            painter = QPainter(pm)
            painter.setCompositionMode(QPainter.CompositionMode_SourceAtop)
            color = QColor(int(tint[0]), int(tint[1]), int(tint[2]))
            color.setAlphaF(float(tint[3]))
            painter.fillRect(pm.rect(), color)
            painter.end()
            if len(self._tinted) > 128:
                self._tinted.clear()
            self._tinted[key] = pm
        return pm


def _triangle_transform(src, dst) -> Optional[QTransform]:
    (sx0, sy0), (sx1, sy1), (sx2, sy2) = src
    (dx0, dy0), (dx1, dy1), (dx2, dy2) = dst
    den = (sx1 - sx0) * (sy2 - sy0) - (sx2 - sx0) * (sy1 - sy0)
    if abs(den) < 1e-9:
        return None
    a = ((dx1 - dx0) * (sy2 - sy0) - (dx2 - dx0) * (sy1 - sy0)) / den
    b = ((dy1 - dy0) * (sy2 - sy0) - (dy2 - dy0) * (sy1 - sy0)) / den
    c = ((dx2 - dx0) * (sx1 - sx0) - (dx1 - dx0) * (sx2 - sx0)) / den
    d = ((dy2 - dy0) * (sx1 - sx0) - (dy1 - dy0) * (sx2 - sx0)) / den
    e = dx0 - a * sx0 - c * sy0
    f = dy0 - b * sx0 - d * sy0
    return QTransform(a, b, c, d, e, f)


def _draw_mesh(painter: QPainter, pm: QPixmap, item: Dict[str, Any]) -> None:
    mesh = item["mesh"]
    source, pts, tris = mesh["src"], mesh["pts"], mesh["tris"]
    w, h = float(item["w"]), float(item["h"])
    sx, sy = pm.width() / w if w else 1.0, pm.height() / h if h else 1.0
    base = painter.transform()

    def src(i):
        return (source[i * 2], source[i * 2 + 1])

    def dst(i):
        return (pts[i * 2], pts[i * 2 + 1])

    for k in range(0, len(tris) - 2, 3):
        tri = tris[k:k + 3]
        s = [src(i) for i in tri]
        t = [dst(i) for i in tri]
        transform = _triangle_transform(s, t)
        if transform is None:
            continue
        cx = sum(p[0] for p in t) / 3
        cy = sum(p[1] for p in t) / 3
        grown = QPolygonF([QPointF(x + (x - cx) * 0.02, y + (y - cy) * 0.02) for x, y in t])
        painter.save()
        painter.setTransform(base)
        path = QPainterPath()
        path.addPolygon(grown)
        painter.setClipPath(path)
        painter.setTransform(QTransform().scale(1 / sx, 1 / sy) * transform * base)
        painter.drawPixmap(0, 0, pm)
        painter.restore()


def paint_items(painter: QPainter, items: List[Dict[str, Any]], cache: AssetCache, view: QTransform) -> None:
    """Draw render items; `view` maps canvas pixels to widget pixels."""
    painter.save()
    painter.setRenderHint(QPainter.SmoothPixmapTransform)
    painter.setRenderHint(QPainter.Antialiasing)
    for item in items:
        pm = cache.tinted(item["asset"], item["tint"]) if item.get("tint") else cache.pixmap(item["asset"])
        if pm is None:
            continue
        a, b, c, d, e, f = item["m"]
        node = QTransform(a, b, c, d, e, f)
        painter.setTransform(node * view)
        painter.setOpacity(float(item.get("o", 1.0)))
        painter.setCompositionMode(_COMPOSITION.get(item.get("blend", "normal"), QPainter.CompositionMode_SourceOver))
        if item.get("mesh"):
            _draw_mesh(painter, pm, item)
        else:
            painter.drawPixmap(QRectF(0, 0, float(item["w"]), float(item["h"])), pm, QRectF(pm.rect()))
    painter.restore()


def fit_transform(canvas: Dict[str, Any], rect: QRectF) -> QTransform:
    w, h = float(canvas.get("w", 1000)), float(canvas.get("h", 1000))
    scale = min(rect.width() / w, rect.height() / h) if w and h else 1.0
    ox = rect.x() + (rect.width() - w * scale) / 2
    oy = rect.y() + (rect.height() - h * scale) / 2
    return QTransform(scale, 0, 0, scale, ox, oy)


class LiveAvatarView(QWidget):
    """Shows the running Studio avatar (from the background service)."""

    def __init__(self, minimum: int = 220):
        super().__init__()
        self.setMinimumSize(minimum, minimum)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.cache = AssetCache()
        self._revision = -1
        self._frame: Optional[Dict[str, Any]] = None
        self._background: Optional[QPixmap] = None
        self.empty_text = ""
        self.slot_id = 1

    def tick(self) -> None:
        if not self.isVisible():
            return
        from app.modules.studio_bridge import service_for

        service = service_for(self.slot_id)
        revision = (id(service), service.frame_revision)
        if revision != self._revision:
            self._revision = revision
            self.cache.set_project(service.avatar_id(), service.doc())
        self._frame = service.frame()
        self.update()

    def resizeEvent(self, event) -> None:
        self._background = None
        super().resizeEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        if self._background is None:
            self._background = stage_background(self)
        painter.drawPixmap(0, 0, self._background)
        frame = self._frame
        rect = QRectF(self.rect()).adjusted(12, 12, -12, -12)
        if frame is None:
            if self.empty_text:
                painter.setPen(theme.color(theme.MUTED))
                painter.drawText(QRectF(self.rect()), Qt.AlignCenter, self.empty_text)
            return
        paint_items(painter, frame["items"], self.cache, fit_transform(frame["canvas"], rect))


def stage_background(widget: QWidget) -> QPixmap:
    dpr = widget.devicePixelRatioF()
    pm = QPixmap(int(widget.width() * dpr), int(widget.height() * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    rect = QRectF(widget.rect())
    gradient = QRadialGradient(rect.center(), max(rect.width(), rect.height()) * 0.6)
    gradient.setColorAt(0, theme.color("#1D2028"))
    gradient.setColorAt(1, theme.color("#111318"))
    p.setPen(Qt.NoPen)
    p.setBrush(gradient)
    p.drawRoundedRect(rect, 12, 12)
    p.setBrush(theme.color(theme.TEXT, 0.05))
    step = 18
    for x in range(step // 2, int(rect.width()), step):
        for y in range(step // 2, int(rect.height()), step):
            p.drawEllipse(QPointF(x, y), 0.9, 0.9)
    p.end()
    return pm


class ProjectPreview(QWidget):
    """Runs its own engine for one project (not necessarily the active one),
    driven by the live microphone."""

    def __init__(self, minimum: int = 220):
        super().__init__()
        from app.studio.evaluator import AvatarRuntime  # noqa: F401  (import cost paid once)

        self.setMinimumSize(minimum, minimum)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.cache = AssetCache()
        self.runtime = None
        self.avatar_id: Optional[str] = None
        self.profile: Optional[Dict[str, Any]] = None
        self._revision = 0
        self._frame: Optional[Dict[str, Any]] = None
        self._background: Optional[QPixmap] = None
        self._last = time.perf_counter()
        self.empty_text = ""

    def set_project(self, avatar_id: Optional[str], profile: Optional[Dict[str, Any]] = None) -> None:
        """`profile`: whose bindings drive the preview (thresholds, blink timing)."""
        from app.studio.bindings import bind
        from app.studio.evaluator import AvatarRuntime

        self.avatar_id = avatar_id
        self.profile = profile
        doc = pj.load(avatar_id) if avatar_id else None
        self.runtime = AvatarRuntime(bind(doc, profile)) if doc else None
        self._revision = pj.revision(avatar_id) if avatar_id else 0
        self.cache.set_project(avatar_id, doc)
        self._frame = None
        self.update()

    def tick(self) -> None:
        from app.modules import audio_manager as am
        from app.studio.params import Inputs

        now = time.perf_counter()
        dt = (now - self._last) * 1000.0
        self._last = now
        if self.runtime is None or not self.isVisible():
            return
        if self.avatar_id and pj.revision(self.avatar_id) != self._revision:
            from app.studio.bindings import bind

            doc = pj.load(self.avatar_id)
            if doc:
                self.runtime.load(bind(doc, self.profile))
                self.cache.set_project(self.avatar_id, doc)
            self._revision = pj.revision(self.avatar_id)
        self._frame = self.runtime.step(dt, Inputs(volume=am.get_current_volume()))
        self.update()

    def resizeEvent(self, event) -> None:
        self._background = None
        super().resizeEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        if self._background is None:
            self._background = stage_background(self)
        painter.drawPixmap(0, 0, self._background)
        if self._frame is None:
            if self.empty_text:
                painter.setPen(theme.color(theme.MUTED))
                painter.drawText(QRectF(self.rect()), Qt.AlignCenter, self.empty_text)
            return
        rect = QRectF(self.rect()).adjusted(12, 12, -12, -12)
        paint_items(painter, self._frame["items"], self.cache, fit_transform(self._frame["canvas"], rect))


def scene_pixmap(avatar_id: Optional[str], longest: int = 480) -> Optional[QPixmap]:
    """The scene at rest, drawn into a transparent pixmap of the canvas' shape."""
    from app.studio.evaluator import AvatarRuntime

    doc = pj.load(avatar_id) if avatar_id else None
    if doc is None:
        return None
    canvas = doc["canvas"]
    scale = longest / max(canvas["w"], canvas["h"])
    pm = QPixmap(max(1, round(canvas["w"] * scale)), max(1, round(canvas["h"] * scale)))
    pm.fill(Qt.transparent)
    cache = AssetCache()
    cache.set_project(avatar_id, doc)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.SmoothPixmapTransform)
    frame = AvatarRuntime(doc).rest_frame()
    paint_items(painter, frame["items"], cache, QTransform.fromScale(scale, scale))
    painter.end()
    return pm
