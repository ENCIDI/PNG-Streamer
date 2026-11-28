"""What the avatar is doing right now (Test page): the state of every logic
layer, transitions in progress, playing sequences and the input values."""
from typing import Any, Dict

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QFont, QPainter
from PySide6.QtWidgets import QSizePolicy, QWidget

from app.studio import project as pj
from app.ui import i18n, theme
from app.ui.studio.controller import StudioController


class LiveState(QWidget):
    ROW = 22

    def __init__(self, controller: StudioController):
        super().__init__()
        self.controller = controller
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        controller.frame_changed.connect(self.update)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return QSize(300, 260)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        debug: Dict[str, Any] = self.controller.debug or {}
        doc = self.controller.document.doc
        x, y, width = 12.0, 10.0, self.width() - 24.0
        if self.controller.mode != "logic" or not debug:
            p.setPen(theme.color(theme.FAINT))
            p.drawText(QRectF(x, y, width, 40), Qt.TextWordWrap, i18n.t("live.idle"))
            return

        def heading(text: str) -> None:
            nonlocal y
            p.setPen(theme.color(theme.MUTED))
            p.setFont(theme.font(7.5, QFont.DemiBold))
            p.drawText(QRectF(x, y, width, 16), Qt.AlignLeft, text.upper())
            y += 20

        def row(name: str, value: str, progress: float = -1.0, accent: bool = False) -> None:
            nonlocal y
            p.setFont(theme.font(8.5))
            p.setPen(theme.color(theme.MUTED))
            p.drawText(QRectF(x, y, width * 0.45, self.ROW), Qt.AlignVCenter, p.fontMetrics().elidedText(name, Qt.ElideRight, int(width * 0.45)))
            p.setPen(theme.color(theme.ACCENT if accent else theme.TEXT))
            right = QRectF(x + width * 0.47, y, width * 0.53, self.ROW)
            p.drawText(right, Qt.AlignVCenter, p.fontMetrics().elidedText(value, Qt.ElideRight, int(right.width())))
            if progress >= 0:
                bar = QRectF(right.left(), y + self.ROW - 3, right.width(), 2)
                p.fillRect(bar, theme.color(theme.SURFACE_3))
                p.fillRect(QRectF(bar.left(), bar.top(), bar.width() * min(1.0, progress), 2), theme.color(theme.ACCENT, 0.8))
            y += self.ROW

        heading(i18n.t("live.states"))
        for machine in doc["machines"]:
            info = debug.get("machines", {}).get(machine["id"]) or {}
            state = pj.find(machine["states"], info.get("state"))
            text = (state or {}).get("name") or info.get("state") or "—"
            transition = info.get("transition")
            if transition:
                target = pj.find(machine["transitions"], transition["id"]) or {}
                to_state = pj.find(machine["states"], target.get("to")) or {}
                text = f"{text} → {to_state.get('name') or target.get('to', '')}"
            row(machine["name"] or machine["id"], text, info.get("progress", -1.0), accent=bool(transition))
        sequences = debug.get("sequences") or []
        if sequences:
            y += 6
            heading(i18n.t("live.sequences"))
            for item in sequences:
                sequence = pj.find(doc["sequences"], item["id"]) or {}
                row(sequence.get("name") or item["id"], f"{item['t'] / 1000:.1f} s", accent=True)
        y += 6
        heading(i18n.t("live.inputs"))
        values = debug.get("params") or {}
        for param in doc["params"]:
            value = values.get(param["id"])
            if param["type"] == "trigger":
                text, accent = ("● " + i18n.t("live.fired")) if value else "—", bool(value)
            elif param["type"] == "bool":
                text, accent = (i18n.t("live.on") if value else i18n.t("live.off")), bool(value)
            else:
                text, accent = f"{float(value or 0):.2f}", False
            row(param.get("name") or param["id"], text, accent=accent)
