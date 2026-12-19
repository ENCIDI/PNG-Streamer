"""Reading chat aloud: what is read, the voice, who may, filters, the queue and output."""
import threading
from typing import Any, Callable, Dict, List

from app.modules import logging_manager as logm

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from app.modules.tts import engines, voices_store
from app.modules.tts.service import BROWSER, output_devices, settings, speaker
from app.ui import i18n, icons, theme
from app.ui.screens.base import Screen
from app.ui.state import AppState
from app.ui.widgets import dialogs
from app.ui.widgets.common import Card, Combo, LabeledSlider, SwitchRow, muted, number_field


_LOGGER = logm.get_logger(__name__)


class _Relay(QObject):
    changed = Signal()
    voices = Signal(list)
    progress = Signal(str, int, int)
    installed = Signal(str, str)


def _row(label: QLabel, widget: QWidget) -> QVBoxLayout:
    column = QVBoxLayout()
    column.setSpacing(4)
    column.addWidget(label)
    column.addWidget(widget)
    return column


class TtsScreen(Screen):
    def __init__(self, state: AppState):
        super().__init__(state)
        self.relay = _Relay()
        self.relay.changed.connect(self._refresh_status)
        self.relay.voices.connect(self._fill_voices)
        self.relay.progress.connect(self._on_progress)
        self.relay.installed.connect(self._on_installed)
        self._downloading = ""
        self._progress = 0
        self._cancel = threading.Event()
        self._error = ""
        speaker.on_change(self.relay.changed.emit)
        self._loading = True
        self._binders: List[Callable[[Dict[str, Any]], None]] = []

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        host = QWidget()
        self.grid = QGridLayout(host)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(16)
        scroll.setWidget(host)
        self.root.addWidget(scroll, 1)

        self.main_card = Card()
        self.enabled = self._switch("tts-enabled")
        self.main_card.body.addWidget(self.enabled)
        status_row = QHBoxLayout()
        self.status = muted("", "muted", wrap=True)
        status_row.addWidget(self.status, 1)
        self.skip = self._button("tts.skip", "stop", speaker.skip)
        self.clear = self._button("tts.clear", "trash", speaker.clear)
        self.pause = self._button("tts.pause", "pause", speaker.pause)
        for button in (self.skip, self.clear, self.pause):
            status_row.addWidget(button)
        self.main_card.body.addLayout(status_row)

        self.what_card = Card()
        self.read_chat = self._switch("tts-read-chat")
        self.what_card.body.addWidget(self.read_chat)
        self.command_label, self.command = muted(), self._line("tts-command")
        self.reward_label, self.reward = muted(), self._line("tts-reward")
        self.bits_label, self.bits = muted(), self._number("tts-bits", 0, 1_000_000)
        row = QHBoxLayout()
        row.setSpacing(12)
        row.addLayout(_row(self.command_label, self.command), 1)
        row.addLayout(_row(self.bits_label, self.bits))
        self.what_card.body.addLayout(row)
        self.what_card.body.addLayout(_row(self.reward_label, self.reward))
        self.subs = self._switch("tts-subs")
        self.donations = self._switch("tts-donations")
        self.what_card.body.addWidget(self.subs)
        self.what_card.body.addWidget(self.donations)

        self.voice_card = Card()
        self.voice_label = muted()
        self.voice = Combo()
        self.voice.currentIndexChanged.connect(lambda _: self._save("tts-voice", self.voice.currentData() or ""))
        self.voice_card.body.addLayout(_row(self.voice_label, self.voice))
        self.rate = self._slider("tts-rate", 50, 300, lambda v: f"{v}%", scale=100)
        self.pitch = self._slider("tts-pitch", 0, 200, lambda v: f"{v}%", scale=100)
        self.volume = self._slider("tts-volume", 0, 100, lambda v: f"{v}%")
        for slider in (self.rate, self.pitch, self.volume):
            self.voice_card.body.addWidget(slider)
        test_row = QHBoxLayout()
        self.test_text = QLineEdit()
        self.test_button = self._button("tts.listen", "play", self._listen, text=True)
        test_row.addWidget(self.test_text, 1)
        test_row.addWidget(self.test_button)
        self.voice_card.body.addLayout(test_row)
        self.auto_language = self._switch("tts-auto-language")
        self.voice_card.body.addWidget(self.auto_language)
        self.voices_hint = muted("", "faint", wrap=True)
        self.voice_card.body.addWidget(self.voices_hint)

        self.voices_card = Card()
        self.voices_intro = muted("", "faint", wrap=True)
        self.voices_card.body.addWidget(self.voices_intro)
        self.voices_list = QVBoxLayout()
        self.voices_list.setSpacing(10)
        self.voices_card.body.addLayout(self.voices_list)
        self.voices_error = muted("", "faint", wrap=True)
        self.voices_card.body.addWidget(self.voices_error)
        self.threads_label, self.threads = muted(), self._number("tts-threads", 1, 8)
        self.voices_card.body.addLayout(_row(self.threads_label, self.threads))
        self.threads_hint = muted("", "faint", wrap=True)
        self.voices_card.body.addWidget(self.threads_hint)

        self.who_card = Card()
        self.who_label, self.who = muted(), Combo()
        self.who.currentIndexChanged.connect(lambda _: self._save("tts-who", self.who.currentData()))
        self.who_card.body.addLayout(_row(self.who_label, self.who))
        row = QHBoxLayout()
        row.setSpacing(12)
        self.cooldown_label, self.cooldown = muted(), self._number("tts-cooldown", 0, 3600)
        self.user_cooldown_label, self.user_cooldown = muted(), self._number("tts-user-cooldown", 0, 3600)
        row.addLayout(_row(self.cooldown_label, self.cooldown))
        row.addLayout(_row(self.user_cooldown_label, self.user_cooldown))
        row.addStretch()
        self.who_card.body.addLayout(row)
        self.read_names = self._switch("tts-read-names")
        self.who_card.body.addWidget(self.read_names)
        self.template_label, self.template = muted(), self._line("tts-name-template")
        self.who_card.body.addLayout(_row(self.template_label, self.template))
        self.mod_skip = self._switch("tts-mod-skip")
        self.who_card.body.addWidget(self.mod_skip)

        self.filter_card = Card()
        row = QHBoxLayout()
        row.setSpacing(12)
        self.length_label, self.length = muted(), self._number("tts-max-length", 20, 1000)
        self.too_long_label, self.too_long = muted(), Combo()
        self.too_long.currentIndexChanged.connect(lambda _: self._save("tts-too-long", self.too_long.currentData()))
        row.addLayout(_row(self.length_label, self.length))
        row.addLayout(_row(self.too_long_label, self.too_long), 1)
        self.filter_card.body.addLayout(row)
        self.link_label, self.link = muted(), self._line("tts-link-word")
        self.filter_card.body.addLayout(_row(self.link_label, self.link))
        self.emotes = self._switch("tts-skip-emotes")
        self.hidden = self._switch("tts-skip-hidden")
        self.filter_card.body.addWidget(self.emotes)
        self.filter_card.body.addWidget(self.hidden)
        self.banned_label = muted()
        self.banned = QPlainTextEdit()
        self.banned.setFixedHeight(70)
        self.banned.focusOutEvent = self._banned_left
        self.filter_card.body.addLayout(_row(self.banned_label, self.banned))
        self.banned_mode_label, self.banned_mode = muted(), Combo()
        self.banned_mode.currentIndexChanged.connect(lambda _: self._save("tts-banned-mode", self.banned_mode.currentData()))
        self.filter_card.body.addLayout(_row(self.banned_mode_label, self.banned_mode))
        self.replacements_label = muted()
        self.replacements = QPlainTextEdit()
        self.replacements.setFixedHeight(70)
        self.replacements.focusOutEvent = self._replacements_left
        self.filter_card.body.addLayout(_row(self.replacements_label, self.replacements))
        self.replacements_hint = muted("", "faint", wrap=True)
        self.filter_card.body.addWidget(self.replacements_hint)

        self.output_card = Card()
        row = QHBoxLayout()
        row.setSpacing(12)
        self.delay_label, self.delay = muted(), self._number("tts-delay", 0, 30)
        self.queue_label, self.queue = muted(), self._number("tts-queue", 1, 200)
        row.addLayout(_row(self.delay_label, self.delay))
        row.addLayout(_row(self.queue_label, self.queue))
        row.addStretch()
        self.output_card.body.addLayout(row)
        self.delay_hint = muted("", "faint", wrap=True)
        self.output_card.body.addWidget(self.delay_hint)
        self.stale_label, self.stale = muted(), self._number("tts-stale", 0, 3600)
        self.output_card.body.addLayout(_row(self.stale_label, self.stale))
        self.stale_hint = muted("", "faint", wrap=True)
        self.output_card.body.addWidget(self.stale_hint)
        self.output_label, self.output = muted(), Combo()
        self.output.currentIndexChanged.connect(self._on_output)
        self.output_card.body.addLayout(_row(self.output_label, self.output))
        url_row = QHBoxLayout()
        self.url = QLineEdit()
        self.url.setReadOnly(True)
        self.url.setObjectName("url")
        self.url.setFont(theme.mono_font(8.5))
        self.copy = self._button("panel_ui.copy", "copy", lambda: QGuiApplication.clipboard().setText(self.url.text()),
                                 text=True)
        url_row.addWidget(self.url, 1)
        url_row.addWidget(self.copy)
        self.url_box = QWidget()
        self.url_box.setLayout(url_row)
        url_row.setContentsMargins(0, 0, 0, 0)
        self.output_card.body.addWidget(self.url_box)
        self.output_hint = muted("", "faint", wrap=True)
        self.output_card.body.addWidget(self.output_hint)

        for column, cards in enumerate(((self.main_card, self.voice_card, self.voices_card, self.filter_card),
                                        (self.what_card, self.who_card, self.output_card))):
            stack = QVBoxLayout()
            stack.setSpacing(16)
            for card in cards:
                stack.addWidget(card)
            stack.addStretch()
            self.grid.addLayout(stack, 0, column)
        self.grid.setColumnStretch(0, 1)
        self.grid.setColumnStretch(1, 1)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._refresh_status)
        self._voices_loaded = False
        state.server_changed.connect(self._refresh_url)
        self.retranslate()

    def _switch(self, key: str) -> SwitchRow:
        row = SwitchRow()
        row.toggled.connect(lambda on: self._save(key, on))
        self._binders.append(lambda cfg: row.setChecked(bool(cfg[key])))
        return row

    def _line(self, key: str) -> QLineEdit:
        line = QLineEdit()
        line.editingFinished.connect(lambda: self._save(key, line.text().strip()))
        self._binders.append(lambda cfg: line.hasFocus() or line.setText(str(cfg[key] or "")))
        return line

    def _number(self, key: str, low: int, high: int):
        field = number_field(low, high)
        field.setFixedWidth(110)
        field.valueChanged.connect(lambda value: self._save(key, value))
        self._binders.append(lambda cfg: field.setValue(int(float(cfg[key] or 0))))
        return field

    def _slider(self, key: str, low: int, high: int, fmt, scale: int = 1) -> LabeledSlider:
        slider = LabeledSlider(low, high, fmt)
        slider.valueChanged.connect(lambda value: self._save(key, value / scale if scale != 1 else value))
        self._binders.append(lambda cfg: slider.setValue(float(cfg[key] or 0) * scale))
        return slider

    def _button(self, key: str, icon: str, slot, text: bool = False) -> QPushButton:
        button = QPushButton()
        button.setIcon(icons.icon(icon, theme.TEXT))
        button.setProperty("key", key)
        button.setProperty("text_button", text)
        button.setCursor(Qt.PointingHandCursor)
        button.clicked.connect(slot)
        return button

    def _save(self, key: str, value: Any) -> None:
        if not self._loading:
            self.state.update_settings(**{key.replace("-", "_"): value})
            if key == "tts-enabled":
                self._refresh_status()

    def _banned_left(self, event) -> None:
        QPlainTextEdit.focusOutEvent(self.banned, event)
        self._save("tts-banned", self.banned.toPlainText())

    def _replacements_left(self, event) -> None:
        QPlainTextEdit.focusOutEvent(self.replacements, event)
        self._save("tts-replacements", self.replacements.toPlainText())

    def _fill_catalog(self) -> None:
        while self.voices_list.count():
            item = self.voices_list.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
            elif item.layout() is not None:
                while item.layout().count():
                    child = item.layout().takeAt(0)
                    if child.widget() is not None:
                        child.widget().deleteLater()
        have = set(voices_store.installed())
        prefix = i18n.get_language().split("-")[0].lower()
        ordered = sorted(voices_store.catalog(), key=lambda v: (v["language"].split("-")[0].lower() != prefix,
                                                                 v["language"], v["name"]))
        for voice in ordered:
            box = QWidget()
            row = QHBoxLayout(box)
            row.setContentsMargins(0, 0, 0, 0)
            texts = QVBoxLayout()
            texts.setSpacing(2)
            title = QLabel(f"{voice['name']} · {voice['language']} · "
                           f"{i18n.t('tts.voice_size', mb=round(voice['size'] / 1_000_000))}")
            texts.addWidget(title)
            usage = muted(i18n.t(f"tts.usage_{voice['usage']}"), "faint", wrap=True)
            texts.addWidget(usage)
            row.addLayout(texts, 1)
            if self._downloading == voice["id"]:
                row.addWidget(muted(f"{self._progress}%"))
                row.addWidget(self._action(i18n.t("tts.voice_cancel"), "close", self._cancel.set))
            elif voice["id"] in have:
                row.addWidget(muted(i18n.t("tts.voice_installed")))
                row.addWidget(self._action(i18n.t("tts.voice_remove"), "trash",
                                           lambda _=False, v=voice: self._remove_voice(v)))
            else:
                button = self._action(i18n.t("tts.voice_download"), "download",
                                      lambda _=False, v=voice: self._download_voice(v))
                button.setEnabled(not self._downloading)
                row.addWidget(button)
            self.voices_list.addWidget(box)
        self.voices_error.setText(self._error)
        self.voices_error.setVisible(bool(self._error))

    def _action(self, text: str, icon: str, slot) -> QPushButton:
        button = QPushButton(" " + text)
        button.setIcon(icons.icon(icon, theme.TEXT))
        button.setProperty("text_button", True)
        button.setCursor(Qt.PointingHandCursor)
        button.clicked.connect(slot)
        return button

    def _download_voice(self, voice: Dict[str, Any]) -> None:
        if self._downloading:
            return
        self._downloading, self._progress, self._error = voice["id"], 0, ""
        self._cancel.clear()
        self._fill_catalog()

        def work() -> None:
            error = ""
            try:
                voices_store.install(voice, progress=lambda done, total: self.relay.progress.emit(
                    voice["id"], done, total), cancel=self._cancel.is_set)
            except voices_store.VoiceError as failure:
                error = failure.reason
            except Exception as failure:
                error = "other"
                _LOGGER.warning("Voice install failed: %s", failure)
            self.relay.installed.emit(voice["id"], error)

        threading.Thread(target=work, name="tts-download", daemon=True).start()

    def _on_progress(self, voice_id: str, done: int, total: int) -> None:
        percent = int(done * 100 / total) if total else 0
        if voice_id == self._downloading and percent != self._progress:
            self._progress = percent
            self._fill_catalog()

    def _on_installed(self, voice_id: str, error: str) -> None:
        self._downloading = ""
        self._error = "" if error in ("", "cancelled") else i18n.t(
            {"network": "tts.voice_err_network", "hash": "tts.voice_err_hash"}.get(error, "tts.voice_err_other"))
        if not error:
            current = settings()["tts-voice"]
            if not current or not str(current).startswith("neural:"):
                self._loading, previous = True, self._loading
                self.state.update_settings(tts_voice="neural:" + voice_id)
                self._loading = previous
        self._fill_catalog()
        self._load_voices()

    def _remove_voice(self, voice: Dict[str, Any]) -> None:
        if dialogs.confirm(self.window(), i18n.t("tts.voice_remove"),
                           i18n.t("tts.voice_remove_ask", name=voice["name"]), i18n.t("tts.voice_remove"), danger=True):
            voices_store.remove(voice["id"])
            if settings()["tts-voice"] == "neural:" + voice["id"]:
                self.state.update_settings(tts_voice="")
            self._fill_catalog()
            self._load_voices()

    def _on_output(self, _index: int) -> None:
        self._save("tts-output", self.output.currentData() or "")
        self._refresh_url()

    def _listen(self) -> None:
        text = self.test_text.text().strip() or i18n.t("tts.sample")
        speaker.say(text, kind="manual")

    def _load_voices(self) -> None:
        threading.Thread(target=lambda: self.relay.voices.emit(engines.voices(refresh=True)), name="tts-voices",
                         daemon=True).start()

    def _fill_voices(self, voices: List[Dict[str, str]]) -> None:
        loading, self._loading = self._loading, True
        current = settings()["tts-voice"]
        self.voice.set_items([(i18n.t("tts.voice_default"), "")] +
                             [(f"{v['name']} · {v['engine']}", v["id"]) for v in voices], current)
        self._loading = loading
        neural_found = any(v["engine"] == engines.ENGINES["neural"].name for v in voices)
        self.voices_hint.setText(i18n.t("tts.voices_hint") if neural_found else i18n.t("tts.voices_first"))

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._timer.start(500)
        self._load_all()
        self._fill_catalog()
        if not self._voices_loaded:
            self._voices_loaded = True
            self._load_voices()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._timer.stop()

    def _load_all(self) -> None:
        self._loading = True
        config = settings()
        for bind in self._binders:
            bind(config)
        if not self.banned.hasFocus():
            self.banned.setPlainText(config["tts-banned"])
        if not self.replacements.hasFocus():
            self.replacements.setPlainText(config["tts-replacements"])
        self.who.set_items([(i18n.t(f"choice.{w}"), w) for w in ("all", "subs", "vip", "mods")], config["tts-who"])
        self.too_long.set_items([(i18n.t("tts.too_long_cut"), "cut"), (i18n.t("tts.too_long_skip"), "skip")],
                                config["tts-too-long"])
        self.banned_mode.set_items([(i18n.t("tts.banned_skip"), "skip"), (i18n.t("tts.banned_remove"), "remove")],
                                   config["tts-banned-mode"])
        devices = output_devices()
        current = config["tts-output"]
        items = [(i18n.t("tts.output_default"), "")] + [(d, d) for d in devices] + [(i18n.t("tts.output_browser"), BROWSER)]
        if current and current != BROWSER and current not in devices:
            items.insert(1, (current, current))
        self.output.set_items(items, current)
        self._loading = False
        self._refresh_url()
        self._refresh_status()

    def _refresh_url(self) -> None:
        browser = self.output.currentData() == BROWSER
        self.url_box.setVisible(browser)
        self.url.setText(f"http://127.0.0.1:{self.state.port()}/tts")
        self.output_hint.setText(i18n.t("tts.output_browser_hint" if browser else "tts.output_hint"))

    def _refresh_status(self) -> None:
        status = speaker.status()
        if not settings()["tts-enabled"]:
            text = i18n.t("tts.status_off")
        elif status["speaking"]:
            text = i18n.t("tts.status_speaking", text=status["text"][:120])
        else:
            text = i18n.t("tts.status_idle")
        if status["queue"]:
            text += "  ·  " + i18n.t("tts.status_queue", count=status["queue"])
        if status["paused"]:
            text += "  ·  " + i18n.t("tts.status_paused")
        self.status.setText(text)
        self.pause.setText(" " + i18n.t("tts.resume" if status["paused"] else "tts.pause"))

    def retranslate(self) -> None:
        self.header.set_text(i18n.t("tts.title"), i18n.t("tts.subtitle"))
        self.main_card.set_title(i18n.t("tts.card_main"))
        self.what_card.set_title(i18n.t("tts.card_what"))
        self.voice_card.set_title(i18n.t("tts.card_voice"))
        self.who_card.set_title(i18n.t("tts.card_who"))
        self.filter_card.set_title(i18n.t("tts.card_filters"))
        self.output_card.set_title(i18n.t("tts.card_output"))
        self.voices_card.set_title(i18n.t("tts.card_voices"))
        self.voices_intro.setText(i18n.t("tts.voices_intro"))
        self.auto_language.set_text(i18n.t("tts.auto_language"), i18n.t("tts.auto_language_hint"))
        self.threads_label.setText(i18n.t("tts.threads"))
        self.threads_hint.setText(i18n.t("tts.threads_hint"))
        self.replacements_label.setText(i18n.t("tts.replacements"))
        self.replacements_hint.setText(i18n.t("tts.replacements_hint"))
        self.stale_label.setText(i18n.t("tts.stale"))
        self.stale_hint.setText(i18n.t("tts.stale_hint"))
        self.enabled.set_text(i18n.t("tts.enabled"), i18n.t("tts.enabled_hint"))
        self.read_chat.set_text(i18n.t("tts.read_chat"), i18n.t("tts.read_chat_hint"))
        self.command_label.setText(i18n.t("tts.command"))
        self.command.setPlaceholderText(i18n.t("tts.command_off"))
        self.bits_label.setText(i18n.t("tts.bits"))
        self.reward_label.setText(i18n.t("tts.reward"))
        self.reward.setPlaceholderText(i18n.t("tts.reward_hint"))
        self.subs.set_text(i18n.t("tts.subs"))
        self.donations.set_text(i18n.t("tts.donations"))
        self.voice_label.setText(i18n.t("tts.voice"))
        self.rate.set_label(i18n.t("tts.rate"))
        self.pitch.set_label(i18n.t("tts.pitch"))
        self.volume.set_label(i18n.t("tts.volume"))
        self.test_text.setPlaceholderText(i18n.t("tts.sample"))
        self.who_label.setText(i18n.t("tts.who"))
        self.cooldown_label.setText(i18n.t("tts.cooldown"))
        self.user_cooldown_label.setText(i18n.t("tts.user_cooldown"))
        self.read_names.set_text(i18n.t("tts.read_names"))
        self.template_label.setText(i18n.t("tts.template"))
        self.mod_skip.set_text(i18n.t("tts.mod_skip"), i18n.t("tts.mod_skip_hint"))
        self.length_label.setText(i18n.t("tts.max_length"))
        self.too_long_label.setText(i18n.t("tts.too_long"))
        self.link_label.setText(i18n.t("tts.link_word"))
        self.link.setPlaceholderText(i18n.t("tts.link_word_hint"))
        self.emotes.set_text(i18n.t("tts.skip_emotes"))
        self.hidden.set_text(i18n.t("tts.skip_hidden"), i18n.t("tts.skip_hidden_hint"))
        self.banned_label.setText(i18n.t("tts.banned"))
        self.banned_mode_label.setText(i18n.t("tts.banned_mode"))
        self.delay_label.setText(i18n.t("tts.delay"))
        self.delay_hint.setText(i18n.t("tts.delay_hint"))
        self.queue_label.setText(i18n.t("tts.queue"))
        self.output_label.setText(i18n.t("tts.output"))
        for button in (self.skip, self.clear, self.pause, self.test_button, self.copy):
            button.setText(" " + i18n.t(button.property("key")))
            button.setToolTip(i18n.t(button.property("key")))
        self._load_all()
        self._fill_catalog()
        if self._voices_loaded:
            self._load_voices()
