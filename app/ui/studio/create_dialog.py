"""Choose the scene for an advanced profile: one from the library, or a new
one from the profile's frames, an .ora file or an empty canvas."""
from pathlib import Path
from typing import Any, Dict, Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QCursor, QFont
from PySide6.QtWidgets import QDialog, QFileDialog, QFrame, QHBoxLayout, QLabel, QMenu, QPushButton, QVBoxLayout, QWidget

from app.modules import logging_manager as logm
from app.studio import convert, ora, project as pj
from app.ui import i18n, icons, theme

_LOGGER = logm.get_logger(__name__)


class _Option(QFrame):
    def __init__(self, title: str, text: str, icon: str, on_click):
        super().__init__()
        self.setObjectName("subcard")
        self.setCursor(Qt.PointingHandCursor)
        self._on_click = on_click
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(14)
        mark = QLabel()
        mark.setPixmap(icons.pixmap(icon, theme.ACCENT, 22))
        layout.addWidget(mark, 0, Qt.AlignTop)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        heading = QLabel(title)
        heading.setFont(theme.font(10.5, QFont.DemiBold))
        body = QLabel(text)
        body.setObjectName("muted")
        body.setWordWrap(True)
        texts.addWidget(heading)
        texts.addWidget(body)
        layout.addLayout(texts, 1)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._on_click()


class CreateAvatarDialog(QDialog):
    def __init__(self, parent: QWidget, profile: Dict[str, Any]):
        super().__init__(parent)
        self.profile = profile
        self.avatar_id: Optional[str] = None
        self.from_frames = False  # the profile then gets matching thresholds and blink timing
        self.setWindowTitle("PNG Streamer")
        self.setMinimumWidth(520)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(12)
        title = QLabel(i18n.t("create.title"))
        title.setFont(theme.font(13, QFont.DemiBold))
        layout.addWidget(title)
        hint = QLabel(i18n.t("create.hint"))
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        scenes = pj.list_scenes()
        if scenes:
            layout.addWidget(_Option(i18n.t("create.library"), i18n.t("create.library_hint", count=len(scenes)), "grid",
                                     lambda: self._pick_scene(scenes)))
        has_frames = bool(profile.get("images"))
        if has_frames:
            layout.addWidget(_Option(i18n.t("create.classic"), i18n.t("create.classic_hint"), "image",
                                     lambda: self._from_profile("classic")))
            layout.addWidget(_Option(i18n.t("create.bouncy"), i18n.t("create.bouncy_hint"), "play",
                                     lambda: self._from_profile("bouncy")))
        layout.addWidget(_Option(i18n.t("create.ora"), i18n.t("create.ora_hint"), "upload", self._from_ora))
        layout.addWidget(_Option(i18n.t("create.empty"), i18n.t("create.empty_hint"), "plus", self._empty))
        self.error = QLabel()
        self.error.setObjectName("danger")
        self.error.setWordWrap(True)
        self.error.hide()
        layout.addWidget(self.error)
        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = QPushButton(i18n.t("common.cancel"))
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        layout.addLayout(buttons)

    def _done(self, avatar_id: str) -> None:
        self.avatar_id = avatar_id
        self.accept()

    def _pick_scene(self, scenes) -> None:
        menu = QMenu(self)
        for scene in scenes:
            menu.addAction(scene["name"], lambda s=scene["id"]: self._done(s))
        menu.exec(QCursor.pos())

    def _from_profile(self, template: str) -> None:
        self.from_frames = True
        self._done(convert.create_from_simple(self.profile, template, self.profile.get("name")))

    def _from_ora(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, i18n.t("create.ora"), "", i18n.t("create.ora_filter"))
        if not path:
            return
        try:
            self._done(ora.import_ora(Path(path), self.profile.get("name")))
        except ora.OraError as error:
            _LOGGER.warning("ORA import failed: %s", error)
            self.error.setText(i18n.t("create.ora_failed", error=error))
            self.error.show()

    def _empty(self) -> None:
        self._done(pj.create(pj.normalize({"name": self.profile.get("name", "")})))
