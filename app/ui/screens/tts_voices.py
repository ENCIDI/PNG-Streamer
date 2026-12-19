"""The voice catalog: every neural voice the sherpa-onnx release offers, searchable, with downloads."""
import threading
import time
from typing import Any, Dict, List, Optional

from PySide6.QtCore import QLocale, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from app.modules import logging_manager as logm
from app.modules.tts import engines, voices_store
from app.modules.tts.service import settings
from app.ui import i18n, icons, theme
from app.ui.state import AppState
from app.ui.widgets.common import Combo, muted

_LOGGER = logm.get_logger(__name__)

SHOWN_AT_MOST = 150


def language_title(code: str) -> str:
    locale = QLocale(code.replace("-", "_"))
    native = locale.nativeLanguageName()
    if not native or locale.language() == QLocale.AnyLanguage:
        return code
    return f"{native[:1].upper()}{native[1:]} · {code}"


def license_line(license_text: str, usage: str) -> str:
    meaning = i18n.t(f"tts.usage_{usage}")
    return meaning if license_text.strip().lower() in ("", "unknown") else f"{license_text}: {meaning}"


def error_text(reason: str) -> str:
    return i18n.t({"network": "tts.voice_err_network", "hash": "tts.voice_err_hash"}.get(reason, "tts.voice_err_other"))


class _Relay(QObject):
    listed = Signal(object, str)
    progress = Signal(str, int, int)
    installed = Signal(str, str)
    licensed = Signal(str, object)


class VoiceCatalog(QDialog):
    def __init__(self, parent: Optional[QWidget], state: AppState) -> None:
        super().__init__(parent)
        self.state = state
        self.setWindowTitle("PNG Streamer")
        self.resize(1000, 700)
        self.relay = _Relay()
        self.relay.listed.connect(self._on_listed)
        self.relay.progress.connect(self._on_progress)
        self.relay.installed.connect(self._on_installed)
        self.relay.licensed.connect(self._on_licensed)
        self.changed = False
        self._voices: List[Dict[str, Any]] = voices_store.catalog()
        self._downloading = ""
        self._progress = 0
        self._cancel = threading.Event()
        self._error = ""
        self._status = ""
        self._checking = set()
        self._refreshing = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(150)
        self._timer.timeout.connect(self._fill)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(12)
        self.title = QLabel()
        self.title.setFont(theme.font(12.5, QFont.DemiBold))
        layout.addWidget(self.title)
        self.source = muted("", "faint", wrap=True)
        layout.addWidget(self.source)

        filters = QHBoxLayout()
        filters.setSpacing(8)
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda _: self._timer.start())
        filters.addWidget(self.search, 3)
        self.platform = Combo()
        self.platform.currentIndexChanged.connect(lambda _: self._fill())
        filters.addWidget(self.platform, 2)
        self.language = Combo()
        self.language.currentIndexChanged.connect(lambda _: self._fill())
        filters.addWidget(self.language, 2)
        self.usage = Combo()
        self.usage.currentIndexChanged.connect(lambda _: self._fill())
        filters.addWidget(self.usage, 2)
        layout.addLayout(filters)

        options = QHBoxLayout()
        self.only_installed = QCheckBox()
        self.only_installed.toggled.connect(lambda _: self._fill())
        options.addWidget(self.only_installed)
        options.addStretch()
        self.count = muted("", "faint")
        options.addWidget(self.count)
        self.refresh_button = QPushButton()
        self.refresh_button.setProperty("text_button", True)
        self.refresh_button.setCursor(Qt.PointingHandCursor)
        self.refresh_button.setIcon(icons.icon("refresh", theme.TEXT))
        self.refresh_button.clicked.connect(self.reload)
        options.addWidget(self.refresh_button)
        layout.addLayout(options)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.NoFrame)
        self.host = QWidget()
        self.rows = QVBoxLayout(self.host)
        self.rows.setContentsMargins(0, 0, 8, 0)
        self.rows.setSpacing(10)
        self.rows.addStretch()
        self.scroll.setWidget(self.host)
        layout.addWidget(self.scroll, 1)

        self.message = muted("", "faint", wrap=True)
        layout.addWidget(self.message)
        close = QHBoxLayout()
        close.addStretch()
        self.close_button = QPushButton()
        self.close_button.setObjectName("primary")
        self.close_button.setCursor(Qt.PointingHandCursor)
        self.close_button.clicked.connect(self.accept)
        close.addWidget(self.close_button)
        layout.addLayout(close)

        self._retranslate()
        self._fill_filters()
        self._fill()
        if not self._voices or voices_store.is_stale():
            self.reload()

    def _retranslate(self) -> None:
        self.title.setText(i18n.t("tts.catalog_title"))
        self.source.setText(i18n.t("tts.catalog_source"))
        self.search.setPlaceholderText(i18n.t("tts.catalog_search"))
        self.only_installed.setText(i18n.t("tts.catalog_only_installed"))
        self.refresh_button.setText(" " + i18n.t("tts.catalog_refresh"))
        self.close_button.setText(i18n.t("tts.catalog_close"))
        self.platform.set_items([(i18n.t("tts.catalog_platform_neural"), "neural"),
                                 (i18n.t("tts.catalog_platform_system"), "system")], "neural")
        self.usage.set_items([(i18n.t("tts.catalog_any_license"), ""), (i18n.t("tts.usage_free"), "free"),
                              (i18n.t("tts.usage_unknown_short"), "unknown"),
                              (i18n.t("tts.usage_noncommercial_short"), "noncommercial"),
                              (i18n.t("tts.usage_research_short"), "research")], "")

    def _fill_filters(self) -> None:
        current = self.language.currentData() or ""
        codes = sorted({v["language"] for v in self._voices}, key=lambda c: (language_title(c).lower()))
        prefix = i18n.get_language().split("-")[0].lower()
        codes.sort(key=lambda c: c.split("-")[0].lower() != prefix)
        self.language.set_items([(i18n.t("tts.catalog_all_languages"), "")] + [(language_title(c), c) for c in codes],
                                current)

    def reload(self) -> None:
        if self._refreshing:
            return
        self._refreshing = True
        self._status = i18n.t("tts.catalog_loading")
        self._update_message()

        def work() -> None:
            error = ""
            voices: List[Dict[str, Any]] = []
            try:
                voices = voices_store.refresh()
            except voices_store.VoiceError as failure:
                error = failure.reason
            except Exception as failure:
                error = "other"
                _LOGGER.warning("Voice list failed: %s", failure)
            self.relay.listed.emit(voices, error)

        threading.Thread(target=work, name="tts-catalog", daemon=True).start()

    def _on_listed(self, voices: List[Dict[str, Any]], error: str) -> None:
        self._refreshing = False
        if error:
            self._status = i18n.t("tts.catalog_offline_cached") if self._voices else i18n.t("tts.catalog_offline")
        else:
            self._voices = voices
            self._status = ""
        self._fill_filters()
        self._fill()

    def _update_message(self) -> None:
        text = self._error or self._status
        if not text and self._voices and voices_store.fetched_at():
            text = i18n.t("tts.catalog_updated", date=time.strftime("%Y-%m-%d %H:%M", time.localtime(voices_store.fetched_at())))
        self.message.setText(text)

    def _matches(self, voice: Dict[str, Any], words: List[str], language: str, usage: str, have: set) -> bool:
        if language and voice["language"] != language:
            return False
        if usage and voice.get("usage", "unknown") != usage:
            return False
        if self.only_installed.isChecked() and voice["id"] not in have:
            return False
        haystack = " ".join([voice["id"], voice["name"], voice["language"], language_title(voice["language"]),
                             QLocale.languageToString(QLocale(voice["language"].replace("-", "_")).language())]).lower()
        return all(word in haystack for word in words)

    def _clear(self) -> None:
        while self.rows.count() > 1:
            item = self.rows.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()

    def _fill(self) -> None:
        self._clear()
        words = self.search.text().lower().split()
        have = set(voices_store.installed())
        if self.platform.currentData() == "system":
            self._fill_system(words)
            return
        language = self.language.currentData() or ""
        usage = self.usage.currentData() or ""
        found = [v for v in self._voices if self._matches(v, words, language, usage, have)]
        prefix = i18n.get_language().split("-")[0].lower()
        found.sort(key=lambda v: (v["id"] not in have, v["language"].split("-")[0].lower() != prefix, v["language"],
                                  v["name"], v["quality"]))
        for index, voice in enumerate(found[:SHOWN_AT_MOST]):
            self.rows.insertWidget(index, self._row(voice, voice["id"] in have))
        shown = min(len(found), SHOWN_AT_MOST)
        self.count.setText(i18n.t("tts.catalog_count", shown=shown, total=len(found)))
        self._update_message()
        if not found:
            self.rows.insertWidget(0, muted(i18n.t("tts.catalog_empty"), "faint", wrap=True))

    def _fill_system(self, words: List[str]) -> None:
        voices = [v for v in engines.voices() if not v["id"].startswith("neural:")]
        language = self.language.currentData() or ""
        found = [v for v in voices if (not language or v["language"].lower().startswith(language.split("-")[0].lower()))
                 and all(w in f"{v['name']} {v['engine']} {v['language']}".lower() for w in words)]
        for index, voice in enumerate(found):
            box = QWidget()
            row = QVBoxLayout(box)
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(2)
            row.addWidget(QLabel(f"{voice['name']} · {voice['language']}"))
            row.addWidget(muted(voice["engine"], "faint"))
            self.rows.insertWidget(index, box)
        self.count.setText(i18n.t("tts.catalog_count", shown=len(found), total=len(found)))
        self._status = i18n.t("tts.catalog_system_hint")
        self._update_message()
        if not found:
            self.rows.insertWidget(0, muted(i18n.t("tts.catalog_empty"), "faint", wrap=True))

    def _row(self, voice: Dict[str, Any], installed: bool) -> QWidget:
        box = QWidget()
        row = QHBoxLayout(box)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        quality = f" · {voice['quality']}" if voice["quality"] else ""
        texts.addWidget(QLabel(f"{voice['name']} · {language_title(voice['language'])}{quality} · "
                               f"{i18n.t('tts.voice_size', mb=round(voice['size'] / 1_000_000))}"))
        known = bool(voice.get("license"))
        if known:
            license_text = license_line(voice["license"], voice["usage"])
        else:
            license_text = i18n.t("tts.license_not_checked")
        texts.addWidget(muted(license_text, "faint", wrap=True))
        row.addLayout(texts, 1)
        if not known and voice["id"] not in self._checking:
            row.addWidget(self._action(i18n.t("tts.license_check"), "info",
                                       lambda _=False, v=voice: self._check_license(v)))
        if self._downloading == voice["id"]:
            row.addWidget(muted(f"{self._progress}%"))
            row.addWidget(self._action(i18n.t("tts.voice_cancel"), "close", self._cancel.set))
        elif installed:
            row.addWidget(muted(i18n.t("tts.voice_installed")))
        else:
            button = self._action(i18n.t("tts.voice_download"), "download",
                                  lambda _=False, v=voice: self._download(v))
            button.setEnabled(not self._downloading)
            row.addWidget(button)
        return box

    def _action(self, text: str, icon: str, slot) -> QPushButton:
        button = QPushButton(" " + text)
        button.setIcon(icons.icon(icon, theme.TEXT))
        button.setProperty("text_button", True)
        button.setCursor(Qt.PointingHandCursor)
        button.clicked.connect(slot)
        return button

    def _check_license(self, voice: Dict[str, Any]) -> None:
        self._checking.add(voice["id"])
        self._fill()

        def work() -> None:
            try:
                result = voices_store.license_of(voice)
            except voices_store.VoiceError:
                result = {"license": "", "usage": "unknown"}
            except Exception as failure:
                _LOGGER.warning("License check failed: %s", failure)
                result = {"license": "", "usage": "unknown"}
            self.relay.licensed.emit(voice["id"], result)

        threading.Thread(target=work, name="tts-license", daemon=True).start()

    def _on_licensed(self, voice_id: str, result: Dict[str, str]) -> None:
        self._checking.discard(voice_id)
        for voice in self._voices:
            if voice["id"] == voice_id and result.get("license"):
                voice["license"], voice["usage"] = result["license"], result["usage"]
        self._fill()

    def _download(self, voice: Dict[str, Any]) -> None:
        if self._downloading:
            return
        self._downloading, self._progress, self._error = voice["id"], 0, ""
        self._cancel.clear()
        self._fill()

        def work() -> None:
            error = ""
            try:
                voices_store.install(voice, progress=lambda done, total: self.relay.progress.emit(voice["id"], done, total),
                                     cancel=self._cancel.is_set)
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
            self._fill()

    def _on_installed(self, voice_id: str, error: str) -> None:
        self._downloading = ""
        self._error = "" if error in ("", "cancelled") else error_text(error)
        if not error:
            self.changed = True
            if not str(settings()["tts-voice"] or "").startswith("neural:"):
                self.state.update_settings(tts_voice="neural:" + voice_id)
            voices_store.license_of(voices_store.entry(voice_id) or {"id": voice_id}, allow_network=False)
            self._voices = voices_store.catalog() or self._voices
        self._fill()

    def done(self, result: int) -> None:
        self._cancel.set()
        super().done(result)
