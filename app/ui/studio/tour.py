"""A guided tour of the Studio: the window is dimmed except for the part being
explained, with a card next to it. The tour switches pages by itself.

Started on the first visit to the Studio and again with the "?" button."""
from typing import Callable, List, Optional, Tuple

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from app.ui import i18n, theme

STEPS: List[Tuple[Optional[str], Optional[str], str]] = [
    (None, None, "welcome"),
    (None, "menu", "menu"),
    (None, "page_bar", "pages"),
    ("media", "library", "library"),
    ("media", "images", "images"),
    ("rig", "layers", "layers"),
    ("rig", "tools", "tools"),
    ("rig", "viewer", "viewer"),
    ("rig", "inspector", "inspector"),
    ("animate", "clips", "clips"),
    ("animate", "timeline", "timeline"),
    ("animate", "transport", "transport"),
    ("logic", "graph", "graph"),
    ("logic", "inputs", "inputs"),
    ("test", "inputs", "test"),
    (None, "status", "status"),
    (None, "top_save", "saving"),
    (None, "menu", "panels"),
    (None, None, "done"),
]


EVENTS_STEPS: List[Tuple[Optional[str], Optional[str], str]] = [
    (None, None, "ev_welcome"),
    (None, "palette", "ev_palette"),
    (None, "board", "ev_board"),
    (None, "toolbar", "ev_toolbar"),
    (None, "inspector", "ev_inspector"),
    (None, "groups", "ev_groups"),
    (None, "log", "ev_log"),
    (None, None, "ev_done"),
]
WIDGETS_STEPS: List[Tuple[Optional[str], Optional[str], str]] = [
    (None, None, "wd_welcome"),
    (None, "list", "wd_list"),
    (None, "tools", "wd_tools"),
    (None, "view", "wd_view"),
    (None, "props", "wd_props"),
    (None, "url", "wd_url"),
    (None, None, "wd_done"),
]
MODE_STEPS = {"events": EVENTS_STEPS, "widgets": WIDGETS_STEPS}


def target_rect(window, name: Optional[str]) -> Optional[QRect]:
    """Where the named part of the window is, in the window's coordinates (also for a
    floating panel), cut to the window."""
    if not name:
        return None
    rect: Optional[QRect] = None
    for widget in window.tour_targets(name):
        if widget is None or not widget.isVisible():
            continue
        box = QRect(window.mapFromGlobal(widget.mapToGlobal(QPoint(0, 0))), widget.size())
        rect = box if rect is None else rect.united(box)
    if rect is None:
        return None
    rect = rect.intersected(window.rect())
    return rect if not rect.isEmpty() else None


def ring_rect(window, target: QRect, margin: int) -> QRectF:
    """The ring around a target, kept inside the window so all of it shows (bars along an
    edge would otherwise lose their outer side)."""
    inside = QRectF(window.rect()).adjusted(2, 2, -2, -2)
    return QRectF(target).adjusted(-margin, -margin, margin, margin).intersected(inside)


def card_position(bounds: QRect, card: QSize, target: Optional[QRect], gap: int = 18,
                  sides: Tuple[int, ...] = (0, 1, 2, 3)) -> Tuple[QPoint, bool]:
    """Beside the target where the card fits without covering it, trying the sides in
    the given order (0 right, 1 left, 2 below, 3 above). A target with no room around
    it (a big panel, the viewer) gets the card in the corner of the window that covers
    least of it, and False."""
    if target is None:
        return QPoint(bounds.center().x() - card.width() // 2, bounds.center().y() - card.height() // 2), True

    def clamp(point: QPoint) -> QRect:
        x = max(bounds.left(), min(point.x(), bounds.right() - card.width() + 1))
        y = max(bounds.top(), min(point.y(), bounds.bottom() - card.height() + 1))
        return QRect(QPoint(x, y), card)

    keep_clear = target.adjusted(-gap // 2, -gap // 2, gap // 2, gap // 2)
    beside = [
        QPoint(target.right() + gap, target.top()),
        QPoint(target.left() - gap - card.width(), target.top()),
        QPoint(target.right() - card.width(), target.bottom() + gap),
        QPoint(target.right() - card.width(), target.top() - gap - card.height()),
    ]
    for side in sides:
        box = clamp(beside[side])
        if not box.intersects(keep_clear):
            return box.topLeft(), True
    corners = [clamp(QPoint(bounds.right(), bounds.bottom())), clamp(QPoint(bounds.left(), bounds.bottom())),
               clamp(QPoint(bounds.right(), bounds.top())), clamp(QPoint(bounds.left(), bounds.top()))]

    def covered(box: QRect) -> int:
        common = box.intersected(target)
        return 0 if common.isEmpty() else common.width() * common.height()

    return min(corners, key=covered).topLeft(), False


def place_card(card: QWidget, bounds: QRect, target: Optional[QRect], widths: Tuple[int, ...]) -> None:
    """Puts the card beside the target. A narrower card at the side is better than a
    wide one above or below, where the work usually is (the viewer, the timeline)."""
    def sized(width: int) -> QSize:
        card.setFixedWidth(min(width, max(240, bounds.width())))
        card.adjustSize()
        return card.size()

    for side in range(4):
        for width in widths:
            point, fits = card_position(bounds, sized(width), target, sides=(side,))
            if fits:
                card.move(point)
                return
    card.move(card_position(bounds, sized(widths[0]), target)[0])


class TourOverlay(QWidget):
    finished = Signal()

    def __init__(self, window, steps: List[Tuple[Optional[str], Optional[str], str]] = STEPS):
        super().__init__(window)
        self.window_ = window
        self.steps = [s for s in steps if s[0] in (None, "media") or window.scene_id is not None]
        self.index = 0
        self.hole: Optional[QRectF] = None
        self.setAttribute(Qt.WA_StyledBackground, False)
        self.setFocusPolicy(Qt.StrongFocus)

        self.card = QFrame(self)
        self.card.setObjectName("tourCard")
        self.card.setFixedWidth(380)
        layout = QVBoxLayout(self.card)
        layout.setContentsMargins(20, 16, 20, 14)
        layout.setSpacing(8)
        self.counter = QLabel()
        self.counter.setObjectName("tourCounter")
        layout.addWidget(self.counter)
        self.title = QLabel()
        self.title.setFont(theme.font(12, QFont.DemiBold))
        self.title.setWordWrap(True)
        layout.addWidget(self.title)
        self.text = QLabel()
        self.text.setWordWrap(True)
        self.text.setObjectName("tourText")
        self.text.setTextFormat(Qt.RichText)
        layout.addWidget(self.text)
        buttons = QHBoxLayout()
        buttons.setSpacing(6)
        self.skip = QPushButton(i18n.t("tour.skip"))
        self.skip.setObjectName("flat")
        self.skip.clicked.connect(self.close_tour)
        self.back = QPushButton(i18n.t("tour.back"))
        self.back.clicked.connect(lambda: self.go(self.index - 1))
        self.next = QPushButton()
        self.next.setObjectName("primary")
        self.next.clicked.connect(lambda: self.go(self.index + 1))
        buttons.addWidget(self.skip)
        buttons.addStretch()
        buttons.addWidget(self.back)
        buttons.addWidget(self.next)
        layout.addLayout(buttons)
        window.installEventFilter(self)

    def start(self) -> None:
        self.setGeometry(self.window_.rect())
        self.show()
        self.raise_()
        self.setFocus()
        self.go(0)

    def go(self, index: int) -> None:
        if index >= len(self.steps):
            self.close_tour()
            return
        self.index = max(0, index)
        page, target, key = self.steps[self.index]
        if page is not None and page != self.window_.page:
            self.window_.show_page(page)
        self.counter.setText(f"{self.index + 1} / {len(self.steps)}")
        self.title.setText(i18n.t(f"tour.{key}_title"))
        self.text.setText(i18n.t(f"tour.{key}_text"))
        self.back.setVisible(self.index > 0)
        self.next.setText(i18n.t("tour.finish") if self.index == len(self.steps) - 1 else i18n.t("tour.next"))
        self.skip.setVisible(self.index < len(self.steps) - 1)
        self._target_name = target
        self._layout()

    def close_tour(self) -> None:
        self.window_.removeEventFilter(self)
        self.hide()
        self.deleteLater()
        self.finished.emit()

    def _layout(self) -> None:
        self.setGeometry(self.window_.rect())
        self.raise_()
        target = target_rect(self.window_, self._target_name)
        self.hole = ring_rect(self.window_, target, 6) if target is not None else None
        place_card(self.card, self.rect().adjusted(16, 16, -16, -16), target, (380, 330, 290))
        self.update()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self.window_ and event.type() == QEvent.Resize and self.isVisible():
            self._layout()
        return False

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        shade = QPainterPath()
        shade.addRect(QRectF(self.rect()))
        if self.hole is not None:
            hole = QPainterPath()
            hole.addRoundedRect(self.hole, 10, 10)
            shade = shade.subtracted(hole)
        p.fillPath(shade, QColor(5, 6, 9, 185))
        if self.hole is not None:
            p.setPen(QPen(theme.color(theme.ACCENT), 2))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(self.hole, 10, 10)

    def mousePressEvent(self, event) -> None:
        event.accept()

    def keyPressEvent(self, event) -> None:
        key = event.key()
        if key in (Qt.Key_Right, Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.go(self.index + 1)
        elif key == Qt.Key_Left:
            self.go(self.index - 1)
        elif key == Qt.Key_Escape:
            self.close_tour()
        else:
            super().keyPressEvent(event)


def start_tour(window, on_finished: Optional[Callable[[], None]] = None, steps=None) -> TourOverlay:
    overlay = TourOverlay(window, steps if steps is not None else STEPS)
    if on_finished is not None:
        overlay.finished.connect(on_finished)
    overlay.start()
    return overlay
