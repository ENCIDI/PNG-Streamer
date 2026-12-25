"""The voice catalog: every neural voice the sherpa-onnx release offers, searchable, with downloads."""
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional

from PySide6.QtCore import QLocale, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from app.modules import logging_manager as logm
from app.modules.tts import custom_voices, engines, neural, voices_store
from app.modules.tts.service import settings
from app.ui import i18n, icons, theme
from app.ui.state import AppState
from app.ui.widgets.common import Combo, action_button, muted

_LOGGER = logm.get_logger(__name__)

SHOWN_AT_MOST = 150
CHECK_WORKERS = 4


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
    keys = {"network": "tts.voice_err_network", "hash": "tts.voice_err_hash", "unsupported": "tts.custom_err_unsupported",
            "unsafe": "tts.custom_err_unsafe", "phonemizer": "tts.custom_err_phonemizer", "model": "tts.custom_err_model"}
    return i18n.t(keys.get(reason, "tts.voice_err_other"))


class _Relay(QObject):
    listed = Signal(object, str)
    progress = Signal(str, int, int)
    installed = Signal(str, str)
    licensed = Signal(str, object)
    imported = Signal(str, str)


class VoiceCatalog(QDialog):
    def __init__(self, parent: Optional[QWidget], state: AppState, import_first: bool = False) -> None:
        super().__init__(parent)
        self.state = state
        self.setAcceptDrops(True)
        self.setWindowTitle("PNG Streamer")
        self.resize(1000, 700)
        self._init_state()
        self._build()
        self._retranslate()
        self._fill_filters()
        self._fill()
        self._start_checks()
        if not self._voices or voices_store.is_stale():
            self.reload()
        if import_first:
            QTimer.singleShot(0, self.add_own)

    def _init_state(self) -> None:
        self._importing = False
        self.relay = _Relay()
        self.relay.listed.connect(self._on_listed)
        self.relay.progress.connect(self._on_progress)
        self.relay.installed.connect(self._on_installed)
        self.relay.licensed.connect(self._on_licensed)
        self.relay.imported.connect(self._on_imported)
        self.changed = False
        self._voices: List[Dict[str, Any]] = voices_store.catalog()
        self._downloading = ""
        self._progress = 0
        self._cancel = threading.Event()
        self._error = ""
        self._status = ""
        self._checking = set()
        self._failed = set()
        self._closing = False
        self._pool: Optional[ThreadPoolExecutor] = None
        self._refreshing = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(150)
        self._timer.timeout.connect(self._fill)

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(12)
        self.title = QLabel()
        self.title.setFont(theme.font(12.5, QFont.DemiBold))
        layout.addWidget(self.title)
        self.source = muted("", "faint", wrap=True)
        layout.addWidget(self.source)
        self._build_filters(layout)
        self._build_options(layout)
        self._build_rows(layout)
        self._build_footer(layout)

    def _build_filters(self, layout: QVBoxLayout) -> None:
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

    def _build_options(self, layout: QVBoxLayout) -> None:
        options = QHBoxLayout()
        self.add_button = QPushButton()
        self.add_button.setProperty("text_button", True)
        self.add_button.setCursor(Qt.PointingHandCursor)
        self.add_button.setIcon(icons.icon("upload", theme.TEXT))
        self.add_button.clicked.connect(self.add_own)
        options.addWidget(self.add_button)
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

    def _build_rows(self, layout: QVBoxLayout) -> None:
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

    def _build_footer(self, layout: QVBoxLayout) -> None:
        self.custom_hint = muted("", "faint", wrap=True)
        layout.addWidget(self.custom_hint)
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

    def _retranslate(self) -> None:
        self.title.setText(i18n.t("tts.catalog_title"))
        self.source.setText(i18n.t("tts.catalog_source"))
        self.search.setPlaceholderText(i18n.t("tts.catalog_search"))
        self.only_installed.setText(i18n.t("tts.catalog_only_installed"))
        self.refresh_button.setText(" " + i18n.t("tts.catalog_refresh"))
        self.close_button.setText(i18n.t("tts.catalog_close"))
        self.add_button.setText(" " + i18n.t("tts.custom_add"))
        self.custom_hint.setText(i18n.t("tts.custom_hint"))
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
        self._start_checks()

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
        for voice in self._voices:
            if voice["id"] in have and not voice.get("license") and (neural.voices_dir() / voice["id"] / "MODEL_CARD").is_file():
                voice.update(voices_store.license_of(voice, allow_network=False))
        listed = {v["id"] for v in self._voices}
        extra = [self._local_entry(voice_id) for voice_id in sorted(have - listed)]
        found = [v for v in self._voices + extra if self._matches(v, words, language, usage, have)]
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

    @staticmethod
    def _local_entry(voice_id: str) -> Dict[str, Any]:
        info = voices_store.license_of({"id": voice_id}, allow_network=False)
        mark = custom_voices.info(voice_id) or {}
        return {"id": voice_id, "language": neural.language_of(voice_id).replace("_", "-"),
                "name": str(mark.get("name") or neural.Neural._title(voice_id)), "quality": "",
                "size": voices_store.disk_size(voice_id), "license": info["license"], "usage": info["usage"],
                "custom": custom_voices.is_custom(voice_id)}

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
        quality += f" · {i18n.t('tts.custom_badge')}" if voice.get("custom") else ""
        texts.addWidget(QLabel(f"{voice['name']} · {language_title(voice['language'])}{quality} · "
                               f"{i18n.t('tts.voice_size', mb=round(voice['size'] / 1_000_000))}"))
        known = bool(voice.get("license"))
        waiting = voice["id"] in self._checking
        if known:
            license_text = license_line(voice["license"], voice["usage"])
        elif waiting:
            license_text = i18n.t("tts.license_checking")
        else:
            license_text = i18n.t("tts.license_not_checked")
        texts.addWidget(muted(license_text, "faint", wrap=True))
        row.addLayout(texts, 1)
        if not known and not waiting:
            row.addWidget(action_button(i18n.t("tts.license_check"), "info",
                                        lambda _=False, v=voice: self._check_license(v)))
        if self._downloading == voice["id"]:
            row.addWidget(muted(f"{self._progress}%"))
            row.addWidget(action_button(i18n.t("tts.voice_cancel"), "close", self._cancel.set))
        elif installed:
            row.addWidget(muted(i18n.t("tts.voice_installed")))
            if voice.get("custom"):
                row.addWidget(action_button(i18n.t("tts.custom_export"), "upload",
                                            lambda _=False, v=voice: self._export(v)))
        else:
            button = action_button(i18n.t("tts.voice_download"), "download",
                                   lambda _=False, v=voice: self._download(v))
            button.setEnabled(not self._downloading)
            row.addWidget(button)
        return box

    def add_own(self) -> None:
        if self._importing:
            return
        files = " ".join(f"*{ext}" for ext in (custom_voices.EXTENSION, ".zip", ".tar.bz2", ".tar.gz", ".onnx"))
        path, _ = QFileDialog.getOpenFileName(self, i18n.t("tts.custom_pick"), "",
                                              f"{i18n.t('tts.custom_files')} ({files})")
        if path:
            self.import_file(Path(path))

    def import_file(self, path: Path) -> None:
        if self._importing:
            return
        self._importing, self._error = True, ""
        self._status = i18n.t("tts.custom_importing")
        self.add_button.setEnabled(False)
        self._update_message()

        def work() -> None:
            voice_id, error, detail = "", "", ""
            try:
                voice_id = custom_voices.import_voice(path)
            except voices_store.VoiceError as failure:
                error, detail = failure.reason, str(failure)
            except Exception as failure:
                error, detail = "other", str(failure)
                _LOGGER.warning("Voice import failed: %s", failure)
            self.relay.imported.emit(voice_id, error + "|" + detail if error else "")

        threading.Thread(target=work, name="tts-import", daemon=True).start()

    def _on_imported(self, voice_id: str, error: str) -> None:
        self._importing = False
        self.add_button.setEnabled(True)
        self._status = ""
        if error:
            reason, _, detail = error.partition("|")
            self._error = error_text(reason)
            _LOGGER.info("Voice import refused: %s", detail)
        else:
            self.changed = True
            self._error = ""
            self.state.update_settings(tts_voice="neural:" + voice_id)
            self._status = i18n.t("tts.custom_added", name=neural.Neural._title(voice_id))
        self._fill()

    def _export(self, voice: Dict[str, Any]) -> None:
        path, _ = QFileDialog.getSaveFileName(self, i18n.t("tts.custom_export"), voice["id"] + custom_voices.EXTENSION,
                                              f"{i18n.t('tts.custom_files')} (*{custom_voices.EXTENSION})")
        if not path:
            return
        try:
            target = custom_voices.export_voice(voice["id"], Path(path))
            self._error, self._status = "", i18n.t("tts.custom_exported", path=str(target))
        except voices_store.VoiceError as failure:
            self._error = error_text(failure.reason)
        self._update_message()

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        for url in event.mimeData().urls():
            if url.isLocalFile():
                self.import_file(Path(url.toLocalFile()))
                return

    def _start_checks(self) -> None:
        pending = [v for v in self._voices
                   if not v.get("license") and v["id"] not in self._checking and v["id"] not in self._failed]
        if not pending or self._closing:
            return
        prefix = i18n.get_language().split("-")[0].lower()
        pending.sort(key=lambda v: (v["language"].split("-")[0].lower() != prefix, v["language"], v["name"]))
        if self._pool is None:
            self._pool = ThreadPoolExecutor(max_workers=CHECK_WORKERS, thread_name_prefix="tts-license")
        for voice in pending:
            self._checking.add(voice["id"])
            self._pool.submit(self._check_one, voice)
        self._timer.start()

    def _check_one(self, voice: Dict[str, Any]) -> None:
        if self._closing:
            return
        try:
            result = voices_store.license_of(voice)
        except voices_store.VoiceError:
            result = {"license": "", "usage": "unknown"}
        except Exception as failure:
            _LOGGER.warning("License check failed: %s", failure)
            result = {"license": "", "usage": "unknown"}
        self.relay.licensed.emit(voice["id"], result)

    def _check_license(self, voice: Dict[str, Any]) -> None:
        self._failed.discard(voice["id"])
        self._start_checks()

    def _on_licensed(self, voice_id: str, result: Dict[str, str]) -> None:
        self._checking.discard(voice_id)
        if not result.get("license"):
            self._failed.add(voice_id)
        for voice in self._voices:
            if voice["id"] == voice_id and result.get("license"):
                voice["license"], voice["usage"] = result["license"], result["usage"]
        self._timer.start()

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
        self._closing = True
        if self._pool is not None:
            self._pool.shutdown(wait=False, cancel_futures=True)
        super().done(result)
