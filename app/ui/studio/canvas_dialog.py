"""Canvas size: numbers, presets, "fit the content", and where the existing
content stays when the canvas grows or shrinks (like Image > Canvas Size)."""
import copy
from typing import Dict, Optional, Tuple

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QButtonGroup, QDialog, QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from app.ui import i18n, theme
from app.ui.widgets.common import Combo, muted, number_field

PRESETS = ((1000, 1000), (800, 800), (1920, 1080), (1080, 1920), (1280, 720))
ANCHORS = {
    "top-left": (0, 0), "top": (0.5, 0), "top-right": (1, 0),
    "left": (0, 0.5), "center": (0.5, 0.5), "right": (1, 0.5),
    "bottom-left": (0, 1), "bottom": (0.5, 1), "bottom-right": (1, 1),
}


def content_bounds(controller) -> Optional[Tuple[float, float, float, float]]:
    """Where the rig's images are, in canvas pixels (left, top, right, bottom)."""
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QPolygonF

    from app.ui.studio.canvas import _to_q

    frame = controller.runtime.rest_frame()
    box = None
    for item in frame["items"]:
        rect = _to_q(tuple(item["m"])).map(QPolygonF(QRectF(0, 0, item["w"], item["h"]))).boundingRect()
        box = rect if box is None else box.united(rect)
    return (box.left(), box.top(), box.right(), box.bottom()) if box is not None else None


def resize(document, width: int, height: int, anchor: str = "center", shift: Optional[Tuple[float, float]] = None) -> None:
    """New canvas size; top-level layers move so the content keeps its place
    relative to the anchor (or by `shift`)."""
    canvas = document.doc["canvas"]
    if shift is None:
        ax, ay = ANCHORS.get(anchor, (0.5, 0.5))
        shift = ((width - canvas["w"]) * ax, (height - canvas["h"]) * ay)
    nodes = copy.deepcopy(document.doc["nodes"])
    for node in nodes:
        if node["parent"] is None:
            node["x"] = round(float(node["x"]) + shift[0], 2)
            node["y"] = round(float(node["y"]) + shift[1], 2)
    # keys of top-level positions move with them
    clips = copy.deepcopy(document.doc["clips"])
    roots = {n["id"] for n in nodes if n["parent"] is None}
    for clip in clips:
        for track in clip["tracks"]:
            if track["node"] in roots and track["prop"] in ("x", "y"):
                delta = shift[0] if track["prop"] == "x" else shift[1]
                for key in track["keys"]:
                    key["v"] = round(float(key["v"]) + delta, 2)
    with document.edit("canvas size"):
        document.set(("canvas",), {**canvas, "w": max(16, int(width)), "h": max(16, int(height))})
        document.set(("nodes",), nodes)
        document.set(("clips",), clips)


class CanvasSizeDialog(QDialog):
    def __init__(self, parent, document, controller):
        super().__init__(parent)
        self.document = document
        self.controller = controller
        self.setWindowTitle("PNG Streamer")
        self.setMinimumWidth(420)
        canvas = document.doc["canvas"]
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(12)
        title = QLabel(i18n.t("canvas.title"))
        title.setFont(theme.font(12.5, QFont.DemiBold))
        layout.addWidget(title)
        layout.addWidget(muted(i18n.t("canvas.hint"), "faint", wrap=True))
        sizes = QHBoxLayout()
        self.width_field = number_field(16, 8192)
        self.height_field = number_field(16, 8192)
        self.width_field.setValue(canvas["w"])
        self.height_field.setValue(canvas["h"])
        for label, field in ((i18n.t("canvas.width"), self.width_field), (i18n.t("canvas.height"), self.height_field)):
            box = QVBoxLayout()
            box.addWidget(muted(label))
            box.addWidget(field)
            sizes.addLayout(box)
        presets = QVBoxLayout()
        presets.addWidget(muted(i18n.t("canvas.preset")))
        self.preset = Combo()
        self.preset.set_items([("—", None)] + [(f"{w} × {h}", (w, h)) for w, h in PRESETS]
                              + [(i18n.t("canvas.fit_content"), "fit")])
        self.preset.currentIndexChanged.connect(self._preset)
        presets.addWidget(self.preset)
        sizes.addLayout(presets, 1)
        layout.addLayout(sizes)
        anchor_row = QHBoxLayout()
        anchor_row.addWidget(muted(i18n.t("canvas.anchor")), 0, Qt.AlignTop)
        grid = QGridLayout()
        grid.setSpacing(3)
        self.anchor_group = QButtonGroup(self)
        self.anchor_buttons: Dict[str, QPushButton] = {}
        for name, (ax, ay) in ANCHORS.items():
            button = QPushButton()
            button.setObjectName("anchor")
            button.setCheckable(True)
            button.setFixedSize(QSize(26, 26))
            self.anchor_group.addButton(button)
            self.anchor_buttons[name] = button
            grid.addWidget(button, int(ay * 2), int(ax * 2))
        self.anchor_buttons["center"].setChecked(True)
        anchor_row.addLayout(grid)
        anchor_row.addStretch()
        layout.addLayout(anchor_row)
        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = QPushButton(i18n.t("common.cancel"))
        cancel.clicked.connect(self.reject)
        apply = QPushButton(i18n.t("canvas.apply"))
        apply.setObjectName("primary")
        apply.setDefault(True)
        apply.clicked.connect(self._apply)
        buttons.addWidget(cancel)
        buttons.addWidget(apply)
        layout.addLayout(buttons)
        self._fit_shift: Optional[Tuple[float, float]] = None

    def _anchor(self) -> str:
        return next((name for name, b in self.anchor_buttons.items() if b.isChecked()), "center")

    def _preset(self, _index: int) -> None:
        value = self.preset.currentData()
        self._fit_shift = None
        if value == "fit":
            bounds = content_bounds(self.controller)
            if bounds is None:
                return
            left, top, right, bottom = bounds
            margin = 16
            self.width_field.setValue(round(right - left + margin * 2))
            self.height_field.setValue(round(bottom - top + margin * 2))
            self._fit_shift = (margin - left, margin - top)
        elif value:
            self.width_field.setValue(value[0])
            self.height_field.setValue(value[1])

    def _apply(self) -> None:
        resize(self.document, self.width_field.value(), self.height_field.value(), self._anchor(), self._fit_shift)
        self.accept()



