"""Settings → Plugins: the plugins found, on/off, their settings and log, installing .pgx files."""
from pathlib import Path
from typing import Any, Dict

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit,
    QPushButton, QVBoxLayout, QWidget,
)

from app.modules.plugins.host import localized, plugins
from app.ui import i18n, icons, theme
from app.ui.widgets import dialogs
from app.ui.widgets.common import Card, Combo, Switch, clear_layout, muted


class _Relay(QObject):
    changed = Signal()


class SettingsDialog(QDialog):
    def __init__(self, parent: QWidget, manifest: Dict[str, Any], on_action) -> None:
        super().__init__(parent)
        self.manifest = manifest
        self.on_action = on_action
        self.setWindowTitle(localized(manifest["name"]) or manifest["id"])
        self.setMinimumWidth(460)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(10)
        title = QLabel(localized(manifest["name"]) or manifest["id"])
        title.setFont(theme.font(12.5, QFont.DemiBold))
        layout.addWidget(title)
        layout.addWidget(muted(localized(manifest["description"]), "muted", wrap=True))
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.WrapAllRows)
        self.fields: Dict[str, Any] = {}
        values = plugins.settings_of(manifest["id"])
        for item in manifest["settings"]:
            value = values.get(item["id"])
            if item["type"] == "bool":
                field = QCheckBox()
                field.setChecked(bool(value))
            elif item["type"] == "number":
                field = QDoubleSpinBox()
                field.setRange(-1e9, 1e9)
                field.setDecimals(0)
                field.setValue(float(value or 0))
            elif item["type"] == "choice":
                field = Combo()
                field.set_items([(c, c) for c in item["choices"]], value)
            else:
                field = QLineEdit(str(value or ""))
                if item["type"] == "secret":
                    field.setEchoMode(QLineEdit.Password)
            self.fields[item["id"]] = (item, field)
            form.addRow(localized(item["label"]) or item["id"], field)
        layout.addLayout(form)
        for spec in manifest["buttons"]:
            button = QPushButton(localized(spec.get("label")) or spec["action"])
            button.clicked.connect(lambda _=False, action=spec["action"]: self.on_action(manifest["id"], action))
            layout.addWidget(button, 0, Qt.AlignLeft)
        permissions = manifest["permissions"]
        if permissions:
            layout.addWidget(muted(i18n.t("plugins.permissions", list=", ".join(permissions)), "faint", wrap=True))
        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = QPushButton(i18n.t("common.cancel"))
        cancel.clicked.connect(self.reject)
        save = QPushButton(i18n.t("common.save"))
        save.setObjectName("primary")
        save.clicked.connect(self._save)
        buttons.addWidget(cancel)
        buttons.addWidget(save)
        layout.addLayout(buttons)

    def _save(self) -> None:
        values = {}
        for key, (item, field) in self.fields.items():
            if item["type"] == "bool":
                values[key] = field.isChecked()
            elif item["type"] == "number":
                values[key] = field.value()
            elif item["type"] == "choice":
                values[key] = field.currentData()
            else:
                values[key] = field.text().strip()
        plugins.save_settings(self.manifest["id"], values)
        self.accept()


class LogDialog(QDialog):
    def __init__(self, parent: QWidget, plugin_id: str) -> None:
        super().__init__(parent)
        self.plugin_id = plugin_id
        self.shown = None
        self.setWindowTitle(i18n.t("plugins.log"))
        self.resize(640, 400)
        layout = QVBoxLayout(self)
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setFont(theme.mono_font(8.5))
        layout.addWidget(self.text)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._refresh)
        self.timer.start(1000)
        self._refresh()

    def _refresh(self) -> None:
        process = plugins.running.get(self.plugin_id)
        lines = list(process.log) if process else []
        content = "\n".join(lines) if lines else i18n.t("plugins.log_empty")
        if content == self.shown:
            return
        self.shown = content
        bar = self.text.verticalScrollBar()
        at_end = bar.value() >= bar.maximum() - 4
        self.text.setPlainText(content)
        if at_end:
            bar.setValue(bar.maximum())


class PluginsCard(Card):
    def __init__(self, state) -> None:
        super().__init__()
        self.state = state
        self.relay = _Relay()
        self.relay.changed.connect(self.refresh)
        listener = self.relay.changed.emit
        plugins.on_change(listener)
        self.destroyed.connect(lambda *_, callback=listener: plugins.off_change(callback))
        self.hint = muted("", "faint", wrap=True)
        self.body.addWidget(self.hint)
        self.rows = QVBoxLayout()
        self.rows.setSpacing(8)
        self.body.addLayout(self.rows)
        buttons = QHBoxLayout()
        self.install = QPushButton()
        self.install.setIcon(icons.icon("upload", theme.TEXT))
        self.install.clicked.connect(self._install)
        self.folder = QPushButton()
        self.folder.setIcon(icons.icon("folder", theme.TEXT))
        self.folder.clicked.connect(self._add_folder)
        buttons.addWidget(self.install)
        buttons.addWidget(self.folder)
        buttons.addStretch()
        self.body.addLayout(buttons)
        self.retranslate()

    def refresh(self) -> None:
        clear_layout(self.rows)
        for manifest in plugins.available():
            self.rows.addWidget(self._row(manifest))

    def _row(self, manifest: Dict[str, Any]) -> QWidget:
        plugin_id = manifest["id"]
        row = QWidget()
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(8)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        name = QLabel(f"{localized(manifest['name']) or plugin_id}  ·  {manifest['version']}")
        name.setFont(theme.font(10, QFont.DemiBold))
        texts.addWidget(name)
        status = plugins.status(plugin_id)
        process = plugins.running.get(plugin_id)
        detail = process.detail if process else ""
        status_text = i18n.t(f"plugins.status_{status}") + (f" · {detail}" if detail else "")
        origin = i18n.t(f"plugins.origin_{manifest['origin']}")
        caption = muted(f"{origin} · {status_text}", "danger" if status in ("crashed", "error") else "faint", wrap=True)
        caption.setToolTip(localized(manifest["description"]))
        texts.addWidget(caption)
        line.addLayout(texts, 1)
        for icon, tip, slot in (("settings", "plugins.settings", lambda: self._settings(manifest)),
                                ("info", "plugins.log", lambda: LogDialog(self.window(), plugin_id).exec())):
            button = QPushButton()
            button.setObjectName("flat")
            button.setIcon(icons.icon(icon, theme.TEXT))
            button.setToolTip(i18n.t(tip))
            button.setFixedSize(30, 30)
            button.clicked.connect(slot)
            line.addWidget(button)
        if manifest["origin"] != "builtin":
            remove = QPushButton()
            remove.setObjectName("flat")
            remove.setIcon(icons.icon("trash", theme.DANGER))
            remove.setToolTip(i18n.t("plugins.remove"))
            remove.setFixedSize(30, 30)
            remove.clicked.connect(lambda: self._remove(manifest))
            line.addWidget(remove)
        switch = Switch()
        switch.setChecked(plugins.enabled(plugin_id))
        switch.toggled.connect(lambda on: self._toggle(manifest, on))
        line.addWidget(switch, 0, Qt.AlignVCenter)
        return row

    def _toggle(self, manifest: Dict[str, Any], on: bool) -> None:
        if on and manifest["origin"] != "builtin" and not dialogs.confirm(
                self.window(), i18n.t("plugins.trust_title", name=localized(manifest["name"]) or manifest["id"]),
                i18n.t("plugins.trust_text", list=", ".join(manifest["permissions"]) or "—"), i18n.t("plugins.enable")):
            self.refresh()
            return
        plugins.set_enabled(manifest["id"], on)

    def _settings(self, manifest: Dict[str, Any]) -> None:
        SettingsDialog(self.window(), manifest, self._run_action).exec()
        self.refresh()

    def _run_action(self, plugin_id: str, action_id: str) -> None:
        if not plugins.run_action(plugin_id, action_id):
            self.state.notify.emit(i18n.t("plugins.action_failed"), "error")

    def _remove(self, manifest: Dict[str, Any]) -> None:
        if dialogs.confirm(self.window(), i18n.t("plugins.remove_title", name=localized(manifest["name"]) or manifest["id"]),
                           i18n.t("plugins.remove_text"), i18n.t("plugins.remove"), danger=True):
            plugins.uninstall(manifest["id"])

    def _install(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, i18n.t("plugins.install"), "", i18n.t("plugins.filter"))
        if path:
            manifest = plugins.install(Path(path))
            if manifest is None:
                self.state.notify.emit(i18n.t("plugins.install_failed"), "error")
            else:
                self.state.notify.emit(i18n.t("plugins.installed", name=localized(manifest["name"]) or manifest["id"]),
                                       "info")

    def _add_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, i18n.t("plugins.dev_folder"))
        if folder and plugins.add_dev_folder(Path(folder)) is None:
            self.state.notify.emit(i18n.t("plugins.no_manifest"), "error")

    def retranslate(self) -> None:
        self.set_title(i18n.t("plugins.title"))
        self.hint.setText(i18n.t("plugins.hint"))
        self.install.setText(" " + i18n.t("plugins.install"))
        self.folder.setText(" " + i18n.t("plugins.dev_folder"))
        self.folder.setToolTip(i18n.t("plugins.dev_folder_hint"))
        self.refresh()
