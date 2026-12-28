import copy

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QColor, QPixmap

from app.ui.screens import layout_editor as le
from golden_paint import Recorder, StubMetrics

CATALOG = {
    "events": ["boom"], "avatars": [], "context": {"chat_enabled": True},
    "active_params": {"wave": {"id": "wave", "name": "Wave", "type": "trigger"}, "hat": {"id": "hat", "type": "bool"},
                      "size": {"id": "size", "name": "Size", "type": "number"}},
    "active_sequences": {"dance"},
    "profiles": {1: "Main", 2: "A really long profile name", 3: "C", 4: "Dd", 5: "Eee", 6: "Ffff", 7: "Ggggg"},
    "sound_profiles": {1: "Voice", 2: "Deep voice with echo"},
}


class FakeModel(QObject):
    changed = Signal()
    selection_changed = Signal()

    def __init__(self, catalog):
        super().__init__()
        self.catalog = catalog
        self.selected = None
        self.items = []

    def page(self):
        return {"cols": 4, "items": self.items}

    def item(self, item_id):
        return None


def items():
    out = []
    sizes = ((1, 1), (2, 1), (1, 2), (3, 3), (4, 1), (2, 2))
    for color in ("", "#FF6B6B"):
        for action, target in (("param", "wave"), ("param", "hat"), ("param", "gone"), ("sequence", "dance"),
                               ("sequence", "nope"), ("event", "boom"), ("event", "bam"), ("profile", 1), ("profile", 9),
                               ("sound-profile", 2), ("sound-profile", 8)):
            for w, h in sizes[:3]:
                out.append({"type": "button", "action": action, "target": target, "label": "", "color": color,
                            "x": 0, "y": 0, "w": w, "h": h})
    out.append({"type": "button", "action": "param", "target": "wave", "label": "Custom label", "color": "#5AC8FA",
                "x": 0, "y": 0, "w": 1, "h": 1})
    for target in ("size", "gone"):
        for color in ("", "#B58CFF"):
            for w, h in sizes:
                out.append({"type": "slider", "target": target, "label": "", "color": color, "x": 0, "y": 0, "w": w, "h": h})
    for text in ("", "Hello"):
        for align in ("left", "center", "weird"):
            out.append({"type": "label", "text": text, "align": align, "x": 0, "y": 0, "w": 3, "h": 1})
    for kind in ("profiles", "sounds"):
        for w, h in sizes:
            out.append({"type": kind, "x": 0, "y": 0, "w": w, "h": h})
    for w, h in sizes:
        out.append({"type": "avatar", "slot": 1, "x": 0, "y": 0, "w": w, "h": h})
        out.append({"type": "avatar", "x": 0, "y": 0, "w": w, "h": h})
        out.append({"type": "meter", "x": 0, "y": 0, "w": w, "h": h})
        out.append({"type": "chat", "x": 0, "y": 0, "w": w, "h": h})
    return out


def run(monkeypatch, qt_app):
    monkeypatch.setattr(le, "QFontMetricsF", StubMetrics)
    results = {}
    for chat in (True, False):
        for preview in (None, "pix"):
            catalog = copy.deepcopy(CATALOG)
            catalog["context"]["chat_enabled"] = chat
            model = FakeModel(catalog)
            canvas = le.GridCanvas(model)
            canvas.resize(520, 420)
            pixmap = QPixmap(60, 90)
            pixmap.fill(QColor("#336699"))
            monkeypatch.setattr(canvas, "_avatar_preview", lambda slot=1, p=(pixmap if preview else None): p)
            for index, item in enumerate(items()):
                recorder = Recorder(520, 420)
                recorder.setOpacity(0.35 if index % 5 == 0 else 1.0)
                canvas._paint_item(recorder, item)
                results["%s|%s|%d|%s" % (chat, preview, index, item["type"])] = recorder.finish()
            canvas.deleteLater()
    return results
