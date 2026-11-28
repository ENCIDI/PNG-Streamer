"""The Chat screen's card for chat triggers: which inputs listen to the chat,
a box to try a command without a real chat, and what fired lately."""
import time

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from app.studio.chat_triggers import normalize_chat, triggers
from app.ui import i18n, icons, theme
from app.ui.widgets.common import Card, Combo, chip, clear_layout, muted


class TriggerCard(Card):
    changed = Signal()  # from the chat thread; delivered on the UI thread

    def __init__(self, state):
        super().__init__()
        self.state = state
        self.hint = muted("", "faint", wrap=True)
        self.body.addWidget(self.hint)
        self.inputs = QVBoxLayout()
        self.inputs.setSpacing(4)
        self.body.addLayout(self.inputs)
        # Two rows: the message to try, then who sends it — one row does not fit the column.
        test = QHBoxLayout()
        test.setSpacing(6)
        self.test_text = QLineEdit()
        self.test_text.returnPressed.connect(self._test)
        test.addWidget(self.test_text, 1)
        self.test_button = QPushButton()
        self.test_button.setIcon(icons.icon("play", theme.TEXT))
        self.test_button.clicked.connect(self._test)
        test.addWidget(self.test_button)
        self.body.addLayout(test)
        sender = QHBoxLayout()
        sender.setSpacing(6)
        self.test_as_label = muted()
        sender.addWidget(self.test_as_label)
        self.test_as = Combo()
        sender.addWidget(self.test_as, 1)
        self.body.addLayout(sender)
        self.log = QVBoxLayout()
        self.log.setSpacing(2)
        self.body.addLayout(self.log)
        self.changed.connect(self.refresh)
        triggers.on_change(self.changed.emit)
        state.profiles_changed.connect(self.refresh)
        self.retranslate()

    def _test(self) -> None:
        text = self.test_text.text().strip()
        if text:
            triggers.simulate(text, self.test_as.currentData(), "Tester")
            self.refresh()

    def refresh(self) -> None:
        clear_layout(self.inputs)
        inputs = triggers.bound_inputs()
        if not inputs:
            self.inputs.addWidget(muted(i18n.t("trig.no_inputs"), "faint", wrap=True))
        for param in inputs:
            chat = normalize_chat(param.get("chat"))
            detail = chat["command"] if chat["event"] == "command" else f"≥ {chat['minimum']}"
            row = QHBoxLayout()
            row.addWidget(QLabel(param.get("name") or param["id"]))
            row.addWidget(chip(f"{i18n.t('trig.event_' + chat['event'])} {detail}".strip()))
            row.addStretch()
            row.addWidget(muted(i18n.t(f"trig.who_{chat['who']}"), "faint"))
            holder = QWidget()
            holder.setLayout(row)
            row.setContentsMargins(0, 0, 0, 0)
            self.inputs.addWidget(holder)
        clear_layout(self.log)
        entries = list(triggers.log)[:8]
        if not entries:
            self.log.addWidget(muted(i18n.t("trig.empty_log"), "faint"))
        for entry in entries:
            stamp = time.strftime("%H:%M:%S", time.localtime(entry["time"]))
            if entry["fired"]:
                what = i18n.t("trig.fired", input=entry["input"])
                color = theme.ACCENT
            else:
                what = i18n.t(f"trig.blocked_{entry['blocked'] or 'cooldown'}", input=entry["input"])
                color = theme.FAINT
            mark = f" · {i18n.t('trig.test_mark')}" if entry["test"] else ""
            label = QLabel(f"{stamp}  <b>{entry['name']}</b>  {what}{mark}")
            label.setTextFormat(Qt.RichText)
            label.setStyleSheet(f"color: {color};")
            self.log.addWidget(label)

    def retranslate(self) -> None:
        self.set_title(i18n.t("trig.card"))
        self.hint.setText(i18n.t("trig.card_hint"))
        self.test_text.setPlaceholderText(i18n.t("trig.test_placeholder"))
        self.test_as_label.setText(i18n.t("trig.test_as"))
        self.test_as.set_items([(i18n.t("trig.test_viewer"), set()), (i18n.t("trig.test_sub"), {"subscriber"}),
                                (i18n.t("trig.test_mod"), {"subscriber", "moderator"})])
        self.test_button.setText(" " + i18n.t("trig.test"))
        self.refresh()
