"""A guided tour of the Studio: the window is dimmed except for the part being
explained, with a card next to it. The tour switches pages by itself.

Started on the first visit to the Studio and again with the "?" button."""
from typing import Callable, List, Optional, Tuple

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from app.ui import i18n, theme

# (page or None, target name or None, text key). The texts are
# tour.<key>_title and tour.<key>_text in i18n_studio.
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

    # --- running -------------------------------------------------------------------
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

    # --- geometry --------------------------------------------------------------------
    def _target_rect(self) -> Optional[QRect]:
        name = self._target_name
        if not name:
            return None
        widgets = self.window_.tour_targets(name)
        rect: Optional[QRect] = None
        for widget in widgets:
            if widget is None or not widget.isVisible():
                continue
            box = QRect(widget.mapTo(self.window_, QPoint(0, 0)), widget.size())
            rect = box if rect is None else rect.united(box)
        return rect

    def _layout(self) -> None:
        self.setGeometry(self.window_.rect())
        self.card.adjustSize()
        target = self._target_rect()
        self.hole = QRectF(target).adjusted(-6, -6, 6, 6) if target is not None else None
        card = self.card.size()
        bounds = self.rect().adjusted(16, 16, -16, -16)
        if target is None:
            position = QPoint(bounds.center().x() - card.width() // 2, bounds.center().y() - card.height() // 2)
        else:
            # Beside the target where there is room: right, left, below, above, inside.
            gap = 18
            candidates = [
                QPoint(target.right() + gap, target.top()),
                QPoint(target.left() - gap - card.width(), target.top()),
                QPoint(target.left(), target.bottom() + gap),
                QPoint(target.left(), target.top() - gap - card.height()),
                # a big panel: inside it, in the bottom right corner, over the least content
                QPoint(target.right() - card.width() - 24, target.bottom() - card.height() - 24),
            ]
            position = candidates[-1]
            for point in candidates:
                if bounds.contains(QRect(point, card)):
                    position = point
                    break
            position.setX(max(bounds.left(), min(position.x(), bounds.right() - card.width())))
            position.setY(max(bounds.top(), min(position.y(), bounds.bottom() - card.height())))
        self.card.move(position)
        self.update()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self.window_ and event.type() == QEvent.Resize and self.isVisible():
            self._layout()
        return False

    # --- painting and keys -------------------------------------------------------------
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
        event.accept()  # the window underneath stays still during the tour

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


def start_tour(window, on_finished: Optional[Callable[[], None]] = None) -> TourOverlay:
    overlay = TourOverlay(window)
    if on_finished is not None:
        overlay.finished.connect(on_finished)
    overlay.start()
    return overlay
