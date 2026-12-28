"""The event canvas editor: one board for the whole app, like a whiteboard.

Nodes come from the list on the left (drag, double click, or Tab on the board);
wires go from an output socket to an input socket; frames group nodes and switch
them on and off together; notes are plain text on the board. Every change is saved
at once and the running board picks it up."""
import time
from pathlib import Path
from typing import List, Optional
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QCursor, QKeySequence
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QSplitter,
    QToolTip,
    QVBoxLayout,
    QWidget,
)
from app.modules.events import canvas, nodes, templates
from app.ui import i18n, icons, theme
from app.ui.widgets import dialogs
from app.ui.widgets.common import muted
from app.ui.studio.events_model import (
    BoardModel,
    CATEGORY_COLORS,
    GROUP_COLORS,
    HANDLE_REACH,
    HEAD_H,
    MIME,
    MIN_FRAME,
    NODE_W,
    PORT_NAMES,
    PORT_R,
    PROBLEM_TEXTS,
    RESIZE_CURSORS,
    ROW_H,
    TYPE_COLORS,
    UNDO_LIMIT,
    new_id,
    node_title,
    slot_label,
)
from app.ui.studio.events_items import FrameItem, NodeItem, WireItem, bezier
from app.ui.studio.events_board import BoardView
from app.ui.studio.events_library import Library, TEMPLATES
from app.ui.studio.events_inspector import CommitEdit, EDITABLE, Inspector


class RunLog(QListWidget):
    """What fired lately; a click shows the path on the board."""

    def __init__(self, board: BoardView) -> None:
        super().__init__()
        self.board = board
        self.itemClicked.connect(self._show)
        self._revision = -1

    def refresh(self) -> None:
        if canvas.engine.revision == self._revision:
            return
        first = self._revision < 0
        self._revision = canvas.engine.revision
        self.clear()
        entries = list(canvas.engine.log)[:80]
        if not entries:
            item = QListWidgetItem(i18n.t("events.log_empty"))
            item.setFlags(Qt.NoItemFlags)
            self.addItem(item)
            return
        for entry in entries:
            stamp = time.strftime("%H:%M:%S", time.localtime(entry["time"]))
            title = node_title(entry["type"]) if entry["type"] in nodes.TYPES else entry["type"]
            parts = [stamp, title, entry["event"]]
            if entry["test"]:
                parts.append(i18n.t("events.log_test"))
            if entry["error"]:
                parts.append(i18n.t("events.log_error", error=entry["error"]))
            item = QListWidgetItem("  ·  ".join(p for p in parts if p))
            item.setData(Qt.UserRole, entry["path"])
            item.setData(Qt.UserRole + 1, entry.get("values") or {})
            if entry["error"]:
                item.setForeground(theme.color(theme.DANGER))
            self.addItem(item)
        if not first and entries:
            self.board.flash(entries[0]["path"])

    def _show(self, item) -> None:
        path = item.data(Qt.UserRole) or []
        chosen = [("node", i) for i in path if i in self.board.node_items]
        if chosen:
            self.board.model.select(chosen)
            self.board.rebuild()
        self.board.replay(path)
        self.board.show_values(item.data(Qt.UserRole + 1) or {})


class EventsEditor(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.model = BoardModel()
        self.board = BoardView(self.model)
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        splitter = QSplitter(Qt.Horizontal)
        splitter.setChildrenCollapsible(False)
        root.addWidget(splitter)

        left = QFrame()
        left.setObjectName("panelBody")
        self.palette = left
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(8, 8, 8, 8)
        left_layout.setSpacing(6)
        self.search = QLineEdit()
        self.search.setPlaceholderText(i18n.t("events.search"))
        self.search.textChanged.connect(lambda text: self.library.fill(text))
        left_layout.addWidget(self.search)
        self.library = Library()
        self.library.add_requested.connect(self._add_from_library)
        left_layout.addWidget(self.library, 3)
        left_layout.addWidget(muted(i18n.t("events.groups")))
        self.groups = QListWidget()
        self.groups.itemChanged.connect(self._group_toggled)
        self.groups.itemClicked.connect(self._group_clicked)
        left_layout.addWidget(self.groups, 1)
        self.groups_hint = muted(i18n.t("events.no_groups"), "faint", wrap=True)
        left_layout.addWidget(self.groups_hint)
        left.setMinimumWidth(200)
        splitter.addWidget(left)

        middle = QWidget()
        middle_layout = QVBoxLayout(middle)
        middle_layout.setContentsMargins(0, 0, 0, 0)
        middle_layout.setSpacing(0)
        bar = QFrame()
        bar.setObjectName("optionsBar")
        self.toolbar = bar
        bar_layout = QHBoxLayout(bar)
        bar_layout.setContentsMargins(8, 3, 8, 3)
        bar_layout.setSpacing(4)
        for icon, tip, slot in (("grid", "events.add_group", self.board.group_selection),
                                ("folder", "events.save_template", self._save_template),
                                ("upload", "events.import_group", self._import_template),
                                ("download", "events.export_group", self._export_group),
                                ("edit", "events.add_note",
                                 lambda: self.board.add_note(self.board.mapToScene(self.board.viewport().rect().center()))),
                                ("move", "events.fit", self.board.fit),
                                ("undo", "grid.undo", self.model.undo),
                                ("redo", "grid.redo", self.model.redo)):
            button = QPushButton()
            button.setObjectName("flat")
            button.setIcon(icons.icon(icon, theme.TEXT))
            button.setToolTip(i18n.t(tip))
            button.setFixedSize(30, 28)
            button.clicked.connect(slot)
            bar_layout.addWidget(button)
        bar_layout.addStretch()
        middle_layout.addWidget(bar)
        vertical = QSplitter(Qt.Vertical)
        vertical.setChildrenCollapsible(False)
        vertical.addWidget(self.board)
        log_box = QWidget()
        self.log_box = log_box
        log_layout = QVBoxLayout(log_box)
        log_layout.setContentsMargins(8, 6, 8, 6)
        log_layout.setSpacing(4)
        log_layout.addWidget(muted(i18n.t("events.log")))
        self.log = RunLog(self.board)
        log_layout.addWidget(self.log)
        vertical.addWidget(log_box)
        vertical.setSizes([600, 150])
        middle_layout.addWidget(vertical, 1)
        splitter.addWidget(middle)

        self.inspector = Inspector(self.model, self.board)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(self.inspector)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setMinimumWidth(240)
        self.side = scroll
        splitter.addWidget(scroll)
        splitter.setSizes([230, 900, 280])
        splitter.setStretchFactor(1, 1)

        self._actions()
        self.model.changed.connect(self._fill_groups)
        self._fill_groups()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(250)

    def tour_targets(self, name: str) -> List[QWidget]:
        return {"palette": [self.palette], "board": [self.board], "toolbar": [self.toolbar], "inspector": [self.side],
                "groups": [self.groups], "log": [self.log_box]}.get(name, [])

    def _actions(self) -> None:
        for keys_, slot in ((QKeySequence.Undo, self.model.undo), (QKeySequence.Redo, self.model.redo),
                            ("Ctrl+Shift+Z", self.model.redo), (QKeySequence.Copy, self._copy),
                            (QKeySequence.Paste, self._paste), ("Ctrl+D", self._duplicate),
                            ("Ctrl+G", self.board.group_selection), ("F", self.board.fit)):
            action = QAction(self)
            action.setShortcut(QKeySequence(keys_))
            action.setShortcutContext(Qt.WidgetWithChildrenShortcut)
            action.triggered.connect(slot)
            self.addAction(action)

    def _selected_nodes(self) -> List[str]:
        return [i for k, i in self.model.selected if k == "node"]

    def _copy(self) -> None:
        from PySide6.QtGui import QGuiApplication

        if self._selected_nodes():
            QGuiApplication.clipboard().setText(self.model.copy_text(self._selected_nodes()))

    def _paste(self) -> None:
        from PySide6.QtGui import QGuiApplication

        point = self.board.mapToScene(self.board.mapFromGlobal(self.board.cursor().pos()))
        if not self.board.viewport().rect().contains(self.board.mapFromScene(point)):
            point = self.board.mapToScene(self.board.viewport().rect().center())
        added = self.model.paste_text(QGuiApplication.clipboard().text(), point)
        if added:
            self.model.select([("node", i) for i in added])
            self.board.rebuild()

    def _duplicate(self) -> None:
        if self._selected_nodes():
            self.board.duplicate(self._selected_nodes())

    def _add_from_library(self, kind: str) -> None:
        point = self.board.mapToScene(self.board.viewport().rect().center())
        if kind.startswith("template:"):
            self.board.insert_template(kind.split(":", 1)[1], point)
        elif kind.startswith("usertemplate:"):
            self.board.insert_user_template(kind.split(":", 1)[1], point)
        else:
            self.board._add_at(kind, point)

    def _chosen_group(self) -> Optional[str]:
        for kind, item_id in self.model.selected:
            if kind == "group":
                return item_id
        item = self.groups.currentItem()
        return item.data(Qt.UserRole) if item is not None else None

    def _export_group(self) -> None:
        group_id = self._chosen_group()
        text = self.model.export_group(group_id) if group_id else None
        if text is None:
            QToolTip.showText(QCursor.pos(), i18n.t("events.export_pick"), self)
            return
        title = self.model.item("groups", group_id)["title"] or "group"
        path, _ = QFileDialog.getSaveFileName(self.window(), i18n.t("events.export_group"), f"{title}.pgg",
                                              i18n.t("events.group_filter"))
        if path:
            Path(path).write_text(text, encoding="utf-8")

    def _save_template(self) -> None:
        group_id = self._chosen_group()
        if not group_id:
            QToolTip.showText(QCursor.pos(), i18n.t("events.export_pick"), self)
            return
        group = self.model.item("groups", group_id)
        title = dialogs.prompt_text(self.window(), i18n.t("events.template_name"),
                                    group["title"] or i18n.t("events.group_title"))
        if title and self.model.save_template(group_id, title):
            self.library.fill(self.search.text())
            QToolTip.showText(QCursor.pos(), i18n.t("events.template_saved"), self)

    def import_template_file(self, path: str) -> Optional[str]:
        try:
            text = Path(path).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            text = ""
        template_id = templates.add(text)
        if template_id is not None:
            self.library.fill(self.search.text())
        return template_id

    def _import_template(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self.window(), i18n.t("events.import_group"), "",
                                              i18n.t("events.group_filter"))
        if not path:
            return
        if self.import_template_file(path) is None:
            QToolTip.showText(QCursor.pos(), i18n.t("events.import_bad"), self)
        else:
            QToolTip.showText(QCursor.pos(), i18n.t("events.template_added"), self)

    def _fill_groups(self) -> None:
        self.groups.blockSignals(True)
        self.groups.clear()
        for group in self.model.doc["groups"]:
            item = QListWidgetItem(group["title"] or i18n.t("events.group_title"))
            item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable | Qt.ItemIsSelectable)
            item.setCheckState(Qt.Checked if group["enabled"] else Qt.Unchecked)
            item.setData(Qt.UserRole, group["id"])
            self.groups.addItem(item)
        self.groups.blockSignals(False)
        self.groups_hint.setVisible(not self.model.doc["groups"])

    def _group_toggled(self, item) -> None:
        group_id = item.data(Qt.UserRole)
        on = item.checkState() == Qt.Checked
        self.model.edit(lambda doc: self.model.item("groups", group_id).update(enabled=on))

    def _group_clicked(self, item) -> None:
        frame = self.board.frames.get(item.data(Qt.UserRole))
        if frame is not None:
            self.board.centerOn(frame.sceneBoundingRect().center())

    def _tick(self) -> None:
        if self.isVisible():
            self.log.refresh()

    def flush(self) -> None:
        self.model.save_now()
