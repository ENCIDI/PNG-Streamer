"""Signing in to Twitch."""
import threading

from PySide6.QtCore import QObject, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFont
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget,
)

from app.modules.twitch.account import account
from app.ui import i18n, icons, theme
from app.ui.screens.remote_cards import QrCode
from app.ui.state import AppState
from app.ui.widgets.common import Card, muted


class _Relay(QObject):
    """Carries results from worker threads to the window."""

    changed = Signal()
    signed_in = Signal(bool)


class SignInDialog(QDialog):
    """Shows the code to type at twitch.tv/activate and waits until it is confirmed."""

    def __init__(self, parent: QWidget, login) -> None:
        super().__init__(parent)
        self.login = login
        self.setWindowTitle("PNG Streamer")
        self.setModal(True)
        self.setMinimumWidth(420)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(12)
        heading = QLabel(i18n.t("twitch.sign_in_title"))
        heading.setFont(theme.font(12.5, QFont.DemiBold))
        layout.addWidget(heading)
        layout.addWidget(muted(i18n.t("twitch.sign_in_steps"), "muted", wrap=True))
        row = QHBoxLayout()
        row.setSpacing(16)
        self.qr = QrCode(140)
        self.qr.set_text(login.verification_uri)
        row.addWidget(self.qr)
        column = QVBoxLayout()
        column.setSpacing(8)
        column.addWidget(muted(i18n.t("twitch.code")))
        self.code = QLabel(login.user_code)
        self.code.setFont(theme.mono_font(20))
        self.code.setTextInteractionFlags(Qt.TextSelectableByMouse)
        column.addWidget(self.code)
        open_button = QPushButton(" " + i18n.t("twitch.open_activate"))
        open_button.setObjectName("primary")
        open_button.setIcon(icons.icon("launch", theme.ACCENT_INK))
        open_button.setCursor(Qt.PointingHandCursor)
        open_button.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(login.verification_uri)))
        column.addWidget(open_button)
        column.addStretch()
        row.addLayout(column, 1)
        layout.addLayout(row)
        self.status = muted(i18n.t("twitch.waiting"), "faint", wrap=True)
        layout.addWidget(self.status)
        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = QPushButton(i18n.t("common.cancel"))
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        layout.addLayout(buttons)
        self.relay = _Relay()
        self.relay.signed_in.connect(self._done)
        threading.Thread(target=lambda: self.relay.signed_in.emit(account.finish_sign_in(login)),
                         name="twitch-sign-in", daemon=True).start()

    def _done(self, ok: bool) -> None:
        if ok:
            self.accept()
        elif self.isVisible():
            self.status.setText(i18n.t("twitch.sign_in_failed"))
            self.status.setObjectName("danger")
            self.status.style().polish(self.status)

    def reject(self) -> None:
        self.login.cancel()
        super().reject()


class TwitchAccountCard(Card):
    """Who is signed in and whether the Twitch events arrive."""

    def __init__(self, state: AppState):
        super().__init__()
        self.state = state
        self.relay = _Relay()
        self.relay.changed.connect(self.refresh)
        account.on_change(self.relay.changed.emit)
        self.hint = muted("", "faint", wrap=True)
        self.body.addWidget(self.hint)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.who = QLabel()
        self.who.setFont(theme.font(10.5, QFont.DemiBold))
        row.addWidget(self.who, 1)
        self.status = QLabel()
        row.addWidget(self.status)
        self.button = QPushButton()
        self.button.setCursor(Qt.PointingHandCursor)
        self.button.clicked.connect(self._toggle)
        row.addWidget(self.button)
        self.body.addLayout(row)
        self.error = muted("", "danger", wrap=True)
        self.body.addWidget(self.error)
        self.retranslate()

    def _toggle(self) -> None:
        if account.signed_in() and account.status() != "auth":
            account.sign_out()
            self.refresh()
            return
        self.error.hide()
        self.button.setEnabled(False)
        login = account.begin_sign_in()
        self.button.setEnabled(True)
        if login is None:
            self.error.setText(i18n.t("twitch.no_code"))
            self.error.show()
            return
        dialog = SignInDialog(self.window(), login)
        dialog.exec()
        self.refresh()

    def refresh(self) -> None:
        user = account.user()
        status = account.status()
        signed = user is not None and status != "off"
        self.who.setText(user["name"] if signed else i18n.t("twitch.not_signed_in"))
        self.who.setObjectName("" if signed else "muted")
        self.who.style().polish(self.who)
        texts = {"connected": "twitch.status_connected", "connecting": "twitch.status_connecting",
                 "error": "twitch.status_error", "auth": "twitch.status_auth"}
        colors = {"connected": theme.ACCENT, "connecting": theme.WARNING, "error": theme.DANGER, "auth": theme.DANGER}
        self.status.setVisible(status in texts)
        if status in texts:
            self.status.setText("● " + i18n.t(texts[status]))
            self.status.setStyleSheet(f"color: {colors[status]};")
            self.status.setToolTip(account.eventsub.error)
        primary = status in ("off", "auth")
        self.button.setText(i18n.t("twitch.sign_in" if primary else "twitch.sign_out"))
        self.button.setObjectName("primary" if primary else "")
        self.button.style().polish(self.button)

    def retranslate(self) -> None:
        self.set_title(i18n.t("twitch.title"))
        self.hint.setText(i18n.t("twitch.hint"))
        self.error.hide()
        self.refresh()
