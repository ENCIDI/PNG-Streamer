import threading
from typing import Any, Dict, List, Optional

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox, QColorDialog, QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QPlainTextEdit, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from app.modules.twitch.account import account
from app.ui import i18n, icons, theme
from app.ui.screens.base import Screen
from app.ui.state import AppState
from app.ui.widgets import dialogs
from app.ui.widgets.common import Card, muted, number_field

DEFAULT_COLOR = "#9146FF"


class _Relay(QObject):
    """Carries results from worker threads to the window."""

    changed = Signal()
    rewards = Signal(list)
    done = Signal(str, str)


class _Limit(QWidget):
    """A limit that can be off: a switch and a number."""

    def __init__(self, maximum: int) -> None:
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self.check = QCheckBox()
        self.number = number_field(1, maximum)
        self.number.setFixedWidth(110)
        self.number.setEnabled(False)
        self.check.toggled.connect(self.number.setEnabled)
        row.addWidget(self.check)
        row.addWidget(self.number)
        row.addStretch()

    def set_value(self, enabled: bool, value: int) -> None:
        self.check.setChecked(bool(enabled))
        self.number.setValue(max(1, int(value or 1)))

    def value(self) -> int:
        return self.number.value() if self.check.isChecked() else 0


class RewardsScreen(Screen):
    """Every channel point reward in one list, and the full settings of the selected one.

    Twitch lets an app change or delete only the rewards that same app created, so the others are read-only."""

    def __init__(self, state: AppState):
        super().__init__(state)
        self.relay = _Relay()
        self.relay.rewards.connect(self._show)
        self.relay.changed.connect(self.refresh)
        self.relay.done.connect(self._finished)
        account.on_change(self.relay.changed.emit)
        self._rewards: List[Dict[str, Any]] = []
        self._current: Optional[Dict[str, Any]] = None
        self._color = DEFAULT_COLOR
        self._loaded = False
        self._build_header_actions()
        self._build_signed_out()
        self._build_body()
        self.retranslate()
        self._set_color(DEFAULT_COLOR)
        self._fill(None)

    def _build_header_actions(self) -> None:
        self.reload = QPushButton()
        self.reload.setObjectName("icon")
        self.reload.setIcon(icons.icon("refresh", theme.MUTED, theme.TEXT))
        self.reload.clicked.connect(self.refresh)
        self.add = QPushButton()
        self.add.setObjectName("primary")
        self.add.setIcon(icons.icon("plus", theme.ACCENT_INK))
        self.add.clicked.connect(self._new)
        self.header.actions.addWidget(self.reload)
        self.header.actions.addWidget(self.add)

    def _build_signed_out(self) -> None:
        self.signed_out = QWidget()
        gate = QVBoxLayout(self.signed_out)
        gate.setContentsMargins(0, 0, 0, 0)
        gate_card = Card()
        self.signed_out_text = muted("", wrap=True)
        gate_card.body.addWidget(self.signed_out_text)
        self.sign_in = QPushButton()
        self.sign_in.setObjectName("primary")
        self.sign_in.clicked.connect(lambda: self.state.page_requested.emit("settings"))
        gate_card.body.addWidget(self.sign_in, 0, Qt.AlignLeft)
        gate.addWidget(gate_card)
        gate.addStretch()
        self.root.addWidget(self.signed_out, 1)

    def _build_body(self) -> None:
        self.body = QWidget()
        body = QHBoxLayout(self.body)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(16)
        self._build_list_card(body)
        self._build_editor(body)
        self.root.addWidget(self.body, 1)

    def _build_list_card(self, body: QHBoxLayout) -> None:
        self.list_card = Card()
        self.list = QListWidget()
        self.list.setFrameShape(QFrame.NoFrame)
        self.list.currentItemChanged.connect(self._select)
        self.list_card.body.addWidget(self.list, 1)
        self.list_card.setFixedWidth(320)
        body.addWidget(self.list_card)

    def _build_editor(self, body: QHBoxLayout) -> None:
        self.editor = Card()
        self.note = muted("", "faint", wrap=True)
        self.editor.body.addWidget(self.note)
        self._build_fields()
        self.message = muted("", "faint", wrap=True)
        self.editor.body.addWidget(self.message)
        self._build_editor_buttons()
        self.editor.body.addStretch()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(self.editor)
        body.addWidget(scroll, 1)

    def _build_fields(self) -> None:
        self.fields = QWidget()
        form = QFormLayout(self.fields)
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(10)
        form.setRowWrapPolicy(QFormLayout.DontWrapRows)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        self.form = form
        self.title_edit = QLineEdit()
        self.title_edit.setMaxLength(45)
        self.cost = number_field(1, 100_000_000)
        self.cost.setFixedWidth(140)
        self.prompt = QPlainTextEdit()
        self.prompt.setFixedHeight(72)
        self.color_button = QPushButton()
        self.color_button.setCursor(Qt.PointingHandCursor)
        self.color_button.setFixedWidth(140)
        self.color_button.clicked.connect(self._pick_color)
        self.enabled = QCheckBox()
        self.paused = QCheckBox()
        self.needs_text = QCheckBox()
        self.skip_queue = QCheckBox()
        self.max_stream = _Limit(1_000_000)
        self.max_user = _Limit(1_000_000)
        self.cooldown = _Limit(604_800)
        self.row_labels: Dict[str, QLabel] = {}
        for key, widget in (("title", self.title_edit), ("cost", self.cost), ("prompt", self.prompt),
                            ("color", self.color_button), ("enabled", self.enabled), ("paused", self.paused),
                            ("needs_text", self.needs_text), ("skip_queue", self.skip_queue),
                            ("max_stream", self.max_stream), ("max_user", self.max_user),
                            ("cooldown", self.cooldown)):
            label = QLabel()
            self.row_labels[key] = label
            form.addRow(label, widget)
        self.editor.body.addWidget(self.fields)

    def _build_editor_buttons(self) -> None:
        buttons = QHBoxLayout()
        self.save = QPushButton()
        self.save.setObjectName("primary")
        self.save.setIcon(icons.icon("check", theme.ACCENT_INK))
        self.save.clicked.connect(self._save)
        self.delete = QPushButton()
        self.delete.setIcon(icons.icon("trash", theme.TEXT))
        self.delete.clicked.connect(self._delete)
        buttons.addWidget(self.save)
        buttons.addStretch()
        buttons.addWidget(self.delete)
        self.editor.body.addLayout(buttons)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._loaded:
            self.refresh()

    def _signed(self) -> bool:
        return account.signed_in() and account.status() != "auth"

    def refresh(self) -> None:
        signed = self._signed()
        self.body.setVisible(signed)
        self.signed_out.setVisible(not signed)
        self.add.setEnabled(signed)
        self.reload.setEnabled(signed)
        if not signed:
            return
        self._loaded = True
        threading.Thread(target=lambda: self.relay.rewards.emit(account.rewards()), name="twitch-rewards",
                         daemon=True).start()

    def _show(self, rewards: List[Dict[str, Any]]) -> None:
        keep = self._current.get("id") if self._current else None
        self._rewards = rewards
        self.list.blockSignals(True)
        self.list.clear()
        row = -1
        for index, reward in enumerate(rewards):
            item = QListWidgetItem(f"{reward.get('title', '')}  ·  {reward.get('cost', '')}")
            item.setData(Qt.UserRole, reward)
            if not reward.get("is_enabled", True) or reward.get("is_paused"):
                item.setForeground(theme.color(theme.MUTED))
            if not reward.get("manageable"):
                item.setToolTip(i18n.t("rewards.read_only_tip"))
            self.list.addItem(item)
            if keep and reward.get("id") == keep:
                row = index
        self.list.blockSignals(False)
        if row >= 0:
            self.list.setCurrentRow(row)
        elif self._current is None or self._current.get("id"):
            self.list.setCurrentRow(0) if rewards else self._fill(None)

    def _select(self, item: Optional[QListWidgetItem]) -> None:
        self._fill(item.data(Qt.UserRole) if item is not None else None)

    def _new(self) -> None:
        self.list.blockSignals(True)
        self.list.clearSelection()
        self.list.setCurrentRow(-1)
        self.list.blockSignals(False)
        self._fill({"id": "", "manageable": True, "title": "", "cost": 100, "is_enabled": True})
        self.title_edit.setFocus()

    def _fill(self, reward: Optional[Dict[str, Any]]) -> None:
        self._current = reward
        has = reward is not None
        editable = has and bool(reward.get("manageable"))
        self.fields.setEnabled(editable)
        self.save.setEnabled(editable)
        self.delete.setEnabled(editable and bool(reward.get("id")))
        self._update_note()
        self.message.setText("")
        reward = reward or {}
        self.title_edit.setText(reward.get("title", ""))
        self.cost.setValue(int(reward.get("cost") or 100))
        self.prompt.setPlainText(reward.get("prompt", ""))
        self._set_color(reward.get("background_color") or DEFAULT_COLOR)
        self.enabled.setChecked(bool(reward.get("is_enabled", True)))
        self.paused.setChecked(bool(reward.get("is_paused", False)))
        self.needs_text.setChecked(bool(reward.get("is_user_input_required", False)))
        self.skip_queue.setChecked(bool(reward.get("should_redemptions_skip_request_queue", False)))
        stream = reward.get("max_per_stream_setting") or {}
        user = reward.get("max_per_user_per_stream_setting") or {}
        cooldown = reward.get("global_cooldown_setting") or {}
        self.max_stream.set_value(stream.get("is_enabled"), stream.get("max_per_stream", 1))
        self.max_user.set_value(user.get("is_enabled"), user.get("max_per_user_per_stream", 1))
        self.cooldown.set_value(cooldown.get("is_enabled"), cooldown.get("global_cooldown_seconds", 60))

    def _update_note(self) -> None:
        reward = self._current
        if reward is None:
            self.note.setText(i18n.t("rewards.pick"))
        else:
            self.note.setText("" if reward.get("manageable") else i18n.t("rewards.read_only"))

    def _set_color(self, color: str) -> None:
        self._color = color if QColor(color).isValid() else DEFAULT_COLOR
        ink = "#000000" if QColor(self._color).lightness() > 140 else "#FFFFFF"
        self.color_button.setText(self._color.upper())
        self.color_button.setStyleSheet(f"background: {self._color}; color: {ink}; border-radius: 8px; padding: 6px;")

    def _pick_color(self) -> None:
        chosen = QColorDialog.getColor(QColor(self._color), self)
        if chosen.isValid():
            self._set_color(chosen.name())

    def options(self) -> Dict[str, Any]:
        return {"title": self.title_edit.text().strip(), "cost": self.cost.value(),
                "prompt": self.prompt.toPlainText().strip(), "color": self._color, "enabled": self.enabled.isChecked(),
                "paused": self.paused.isChecked(), "needs_text": self.needs_text.isChecked(),
                "skip_queue": self.skip_queue.isChecked(), "max_stream": self.max_stream.value(),
                "max_user": self.max_user.value(), "cooldown": self.cooldown.value()}

    def _busy(self, busy: bool) -> None:
        self.save.setEnabled(not busy)
        self.delete.setEnabled(not busy and bool(self._current and self._current.get("id")))

    def _save(self) -> None:
        options = self.options()
        if not options["title"]:
            self.title_edit.setFocus()
            return
        reward_id = (self._current or {}).get("id", "")
        self._busy(True)
        threading.Thread(target=lambda: self.relay.done.emit("save", account.save_reward(reward_id, options)),
                         name="twitch-reward-save", daemon=True).start()

    def _delete(self) -> None:
        reward = self._current or {}
        if not reward.get("id") or not dialogs.confirm(
                self, i18n.t("rewards.delete_title"), i18n.t("rewards.delete_text", name=reward.get("title", "")),
                i18n.t("rewards.delete"), danger=True):
            return
        self._busy(True)
        threading.Thread(target=lambda: self.relay.done.emit("delete", account.delete_reward(reward["id"])),
                         name="twitch-reward-delete", daemon=True).start()

    def _finished(self, action: str, error: str) -> None:
        self._busy(False)
        if error:
            self.message.setText(i18n.t("rewards.failed", reason=error))
            return
        self.message.setText(i18n.t("rewards.saved" if action == "save" else "rewards.deleted"))
        if action == "delete":
            self._current = None
        elif self._current is not None and not self._current.get("id"):
            self._current = None
        self.refresh()

    def retranslate(self) -> None:
        self.header.set_text(i18n.t("rewards.title"), i18n.t("rewards.subtitle"))
        self.reload.setToolTip(i18n.t("source.refresh"))
        self.message.setText("")
        self._update_note()
        self.add.setText(" " + i18n.t("rewards.new"))
        self.signed_out_text.setText(i18n.t("rewards.signed_out"))
        self.sign_in.setText(i18n.t("rewards.go_settings"))
        for key, label in self.row_labels.items():
            label.setText(i18n.t("rewards.title_field" if key == "title" else f"rewards.{key}"))
        self.enabled.setText(i18n.t("rewards.enabled_hint"))
        self.paused.setText(i18n.t("rewards.paused_hint"))
        self.needs_text.setText(i18n.t("rewards.needs_text_hint"))
        self.skip_queue.setText(i18n.t("rewards.skip_queue_hint"))
        self.save.setText(" " + i18n.t("rewards.save"))
        self.delete.setText(" " + i18n.t("rewards.delete"))
        self.prompt.setPlaceholderText(i18n.t("rewards.prompt_hint"))
        self.max_stream.check.setText(i18n.t("rewards.limit_on"))
        self.max_user.check.setText(i18n.t("rewards.limit_on"))
        self.cooldown.check.setText(i18n.t("rewards.limit_on"))
        self.cooldown.number.setSuffix(" " + i18n.t("rewards.seconds"))
