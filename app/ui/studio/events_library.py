"""The node library list and the ready-made templates of the event editor."""
from pathlib import Path
from PySide6.QtCore import QMimeData, Qt, Signal
from PySide6.QtGui import QBrush, QDrag
from PySide6.QtWidgets import QAbstractItemView, QFileDialog, QMenu, QTreeWidget, QTreeWidgetItem
from app.modules.events import examples, nodes, templates
from app.modules.plugins.host import plugins
from app.ui import i18n, theme
from app.ui.widgets import dialogs
from app.ui.studio.events_model import CATEGORY_COLORS, MIME, node_title


def _template_tomato():
    return ([{"id": "t", "type": "trigger.chat_command", "x": 0, "y": 0, "props": {"command": "!tomato", "who": "all"}},
             {"id": "c", "type": "flow.cooldown", "x": 260, "y": 0, "props": {"seconds": 30, "scope": "user"}},
             {"id": "a", "type": "action.avatar", "x": 520, "y": 0, "props": {"mode": "fire", "slot": 1, "param": ""}}],
            [{"from": ["t", "exec"], "to": ["c", "exec"]}, {"from": ["c", "passed"], "to": ["a", "exec"]}])


def _template_key():
    return ([{"id": "t", "type": "trigger.key", "x": 0, "y": 0,
              "props": {"mode": "random", "pool": "letters", "change": "time", "seconds": 15}},
             {"id": "a", "type": "action.avatar", "x": 260, "y": 0, "props": {"mode": "fire", "slot": 1, "param": ""}}],
            [{"from": ["t", "exec"], "to": ["a", "exec"]}])


def _template_subs():
    return ([{"id": "t", "type": "trigger.sub", "x": 0, "y": 0, "props": {"minimum": 0}},
             {"id": "k", "type": "flow.counter", "x": 260, "y": 0, "props": {"every": 10}},
             {"id": "a", "type": "action.avatar", "x": 520, "y": 0, "props": {"mode": "sequence", "slot": 1, "sequence": ""}}],
            [{"from": ["t", "exec"], "to": ["k", "exec"]}, {"from": ["k", "hit"], "to": ["a", "exec"]}])


def _template_raid():
    text = "{a}, " + ("спасибо за рейд!" if i18n.get_language() == "ru" else "thanks for the raid!")
    return ([{"id": "t", "type": "trigger.raid", "x": 0, "y": 0, "props": {"minimum": 0}},
             {"id": "s", "type": "data.text", "x": 260, "y": 120, "props": {"template": text}},
             {"id": "m", "type": "action.chat", "x": 520, "y": 0, "props": {"text": ""}}],
            [{"from": ["t", "exec"], "to": ["m", "exec"]}, {"from": ["t", "name"], "to": ["s", "a"]},
             {"from": ["s", "text"], "to": ["m", "text"]}])


def _words(ru: str, en: str) -> str:
    return ru if i18n.get_language() == "ru" else en


def _template_sub_thanks():
    return ([{"id": "t", "type": "trigger.sub", "x": 0, "y": 0, "props": {"minimum": 0}},
             {"id": "s", "type": "data.text", "x": 260, "y": 130,
              "props": {"template": _words("{a}, спасибо за подписку!", "{a}, thanks for subscribing!")}},
             {"id": "m", "type": "action.chat", "x": 520, "y": 0, "props": {"text": ""}}],
            [{"from": ["t", "exec"], "to": ["m", "exec"]}, {"from": ["t", "name"], "to": ["s", "a"]},
             {"from": ["s", "text"], "to": ["m", "text"]}])


def _template_chat_voice():
    return ([{"id": "t", "type": "trigger.chat_message", "x": 0, "y": 0, "props": {"who": "all", "contains": ""}},
             {"id": "s", "type": "data.text", "x": 260, "y": 150, "props": {"template": "{a}: {b}"}},
             {"id": "v", "type": "action.speech", "x": 520, "y": 0, "props": {"do": "say", "text": "", "voice": ""}}],
            [{"from": ["t", "exec"], "to": ["v", "exec"]}, {"from": ["t", "name"], "to": ["s", "a"]},
             {"from": ["t", "text"], "to": ["s", "b"]}, {"from": ["s", "text"], "to": ["v", "text"]}])


def _template_followers():
    return ([{"id": "t", "type": "trigger.follow", "x": 0, "y": 0, "props": {}},
             {"id": "n", "type": "data.variable", "x": 260, "y": 0,
              "props": {"type": "number", "name": "followers", "op": "add", "value": 1, "scope": "global"}},
             {"id": "r", "type": "data.variable", "x": 260, "y": 130,
              "props": {"type": "number", "name": "followers", "scope": "global"}},
             {"id": "s", "type": "data.text", "x": 520, "y": 130,
              "props": {"template": _words("Новый подписчик №{a}!", "New follower no. {a}!")}},
             {"id": "m", "type": "action.chat", "x": 780, "y": 0, "props": {"text": ""}}],
            [{"from": ["t", "exec"], "to": ["n", "exec"]}, {"from": ["n", "exec"], "to": ["m", "exec"]},
             {"from": ["r", "value"], "to": ["s", "a"]}, {"from": ["s", "text"], "to": ["m", "text"]}])


def _template_donation():
    return ([{"id": "t", "type": "trigger.donation", "x": 0, "y": 0, "props": {"minimum": 0}},
             {"id": "s", "type": "data.text", "x": 260, "y": 170, "props": {"template": "{a}: {b} {c}"}},
             {"id": "w", "type": "action.widget", "x": 520, "y": 0, "props": {"do": "show", "widget": ""}}],
            [{"from": ["t", "exec"], "to": ["w", "exec"]}, {"from": ["t", "name"], "to": ["s", "a"]},
             {"from": ["t", "amount"], "to": ["s", "b"]}, {"from": ["t", "currency"], "to": ["s", "c"]},
             {"from": ["s", "text"], "to": ["w", "text"]}])


TEMPLATES = {"tomato": _template_tomato, "key": _template_key, "subs": _template_subs, "raid": _template_raid,
             "sub_thanks": _template_sub_thanks, "chat_voice": _template_chat_voice,
             "followers": _template_followers, "donation": _template_donation, **examples.BUILDERS}


class Library(QTreeWidget):
    """Node types by category and the templates; drag onto the board or double click."""

    add_requested = Signal(str)
    plugins_changed = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setHeaderHidden(True)
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragOnly)
        self.itemDoubleClicked.connect(self._double)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self.menu_for)
        self._text = ""
        self.plugins_changed.connect(lambda: self.fill(self._text))
        listener = self.plugins_changed.emit
        plugins.on_change(listener)
        self.destroyed.connect(lambda *_, callback=listener: plugins.off_change(callback))
        self.fill("")

    def fill(self, text: str) -> None:
        self._text = text
        self.clear()
        needle = text.strip().casefold()
        for category in nodes.CATEGORIES:
            kinds = [k for k, t in list(nodes.TYPES.items()) if t.category == category
                     and (not needle or needle in node_title(k).casefold())]
            if not kinds:
                continue
            head = QTreeWidgetItem([i18n.t(f"events.category_{category}")])
            head.setFlags(Qt.ItemIsEnabled)
            head.setForeground(0, QBrush(theme.color(CATEGORY_COLORS[category])))
            self.addTopLevelItem(head)
            for kind in sorted(kinds, key=node_title):
                item = QTreeWidgetItem([node_title(kind)])
                item.setData(0, Qt.UserRole, kind)
                head.addChild(item)
            head.setExpanded(True)
        ready = [n for n in TEMPLATES if not needle or needle in i18n.t(f"events.template_{n}").casefold()]
        if ready:
            head = QTreeWidgetItem([i18n.t("events.templates")])
            head.setFlags(Qt.ItemIsEnabled)
            self.addTopLevelItem(head)
            for name in ready:
                item = QTreeWidgetItem([i18n.t(f"events.template_{name}")])
                item.setData(0, Qt.UserRole, f"template:{name}")
                head.addChild(item)
            head.setExpanded(True)
        own = [t for t in templates.list_user() if not needle or needle in t["title"].casefold()]
        if own or not needle:
            head = QTreeWidgetItem([i18n.t("events.my_templates")])
            head.setFlags(Qt.ItemIsEnabled)
            self.addTopLevelItem(head)
            for entry in own:
                item = QTreeWidgetItem([entry["title"]])
                item.setData(0, Qt.UserRole, f"usertemplate:{entry['id']}")
                head.addChild(item)
            if not own:
                hint = QTreeWidgetItem([i18n.t("events.my_templates_empty")])
                hint.setFlags(Qt.NoItemFlags)
                head.addChild(hint)
            head.setExpanded(True)

    def menu_for(self, point) -> None:
        item = self.itemAt(point)
        kind = item.data(0, Qt.UserRole) if item is not None else None
        if not kind or not str(kind).startswith("usertemplate:"):
            return
        template_id = str(kind).split(":", 1)[1]
        menu = QMenu(self)
        rename = menu.addAction(i18n.t("events.template_rename"))
        export = menu.addAction(i18n.t("events.template_export"))
        delete = menu.addAction(i18n.t("events.template_delete"))
        chosen = menu.exec(self.viewport().mapToGlobal(point))
        if chosen is rename:
            title = dialogs.prompt_text(self.window(), i18n.t("events.template_name"), item.text(0))
            if title and templates.rename(template_id, title):
                self.fill(self._text)
        elif chosen is export:
            path, _ = QFileDialog.getSaveFileName(self.window(), i18n.t("events.template_export"),
                                                  f"{item.text(0)}{templates.EXTENSION}", i18n.t("events.group_filter"))
            if path:
                templates.export(template_id, Path(path))
        elif chosen is delete and dialogs.confirm(self.window(), i18n.t("events.template_delete"),
                                                  i18n.t("events.template_delete_ask", name=item.text(0)),
                                                  i18n.t("common.delete"), danger=True):
            templates.remove(template_id)
            self.fill(self._text)

    def _double(self, item, column) -> None:
        kind = item.data(0, Qt.UserRole)
        if kind:
            self.add_requested.emit(kind)

    def startDrag(self, actions) -> None:
        item = self.currentItem()
        kind = item.data(0, Qt.UserRole) if item else None
        if not kind:
            return
        mime = QMimeData()
        mime.setData(MIME, kind.encode("utf-8"))
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.exec(Qt.CopyAction)
