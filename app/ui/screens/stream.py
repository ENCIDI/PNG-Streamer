"""Two sections for the stream: the Twitch chat overlay with a live preview,
and the web panel (connecting a phone or tablet, the grid layout editor)."""
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QPushButton, QScrollArea, QStackedWidget, QVBoxLayout, QWidget

from app import features
from app.modules.seventv import seventv
from app.modules.twitch_chat import chat as twitch_chat
from app.ui import i18n
from app.ui.screens.base import Screen
from app.ui.screens.layout_editor import LayoutEditor
from app.ui.screens.remote_cards import ChatCard, ChatLookCard, ChatMessagesCard, PanelCard
from app.ui.state import AppState
from app.ui.widgets.chat_preview import ChatPreview
from app.ui.widgets.common import Card, muted


class _CardColumns(QWidget):
    """Cards in two columns when there is room for both, else one under another
    (a column's cards stay in their order)."""

    COLUMN = 380  # the narrowest a column of settings reads well at

    def __init__(self, left, right, single):
        super().__init__()
        self._left, self._right, self._single = left, right, single
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 6, 0)
        self._layout.setSpacing(16)
        self._columns = [QVBoxLayout(), QVBoxLayout()]
        for column in self._columns:
            column.setSpacing(16)
            self._layout.addLayout(column, 1)
        self._two = None
        self._arrange(True)

    def _arrange(self, two: bool) -> None:
        if two == self._two:
            return
        self._two = two
        for column in self._columns:
            while column.count():
                column.takeAt(0)
        first, second = self._columns
        for card in (self._left if two else self._single):
            first.addWidget(card)
        for card in (self._right if two else []):
            second.addWidget(card)
        first.addStretch()
        second.addStretch()
        # one column: it takes the whole width (an empty second column would keep half)
        self._layout.setStretch(1, 1 if two else 0)

    def minimumSizeHint(self):  # noqa: N802 - Qt API
        hint = super().minimumSizeHint()
        hint.setWidth(max(card.minimumSizeHint().width() for card in [*self._left, *self._right]) + 6)
        return hint

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._arrange(event.size().width() >= 2 * self.COLUMN + 16)


class ChatScreen(Screen):
    """Settings on the left (in two columns when there is room), the overlay preview
    on the right, only as wide as the overlay's shape needs."""

    def __init__(self, state: AppState):
        super().__init__(state)
        body = QHBoxLayout()
        body.setSpacing(16)
        self.chat_card = ChatCard(state)
        self.look_card = ChatLookCard(state)
        self.messages_card = ChatMessagesCard(state)
        self.trigger_card = None
        left = [self.chat_card, self.messages_card]
        if features.STUDIO:  # chat triggers drive Studio inputs
            from app.ui.studio.trigger_card import TriggerCard

            self.trigger_card = TriggerCard(state)
            left.append(self.trigger_card)
        settings_scroll = QScrollArea()
        settings_scroll.setWidgetResizable(True)
        settings_scroll.setFrameShape(QFrame.NoFrame)
        settings_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        single = [self.chat_card, self.look_card, *left[1:]]  # one column: the look right after connecting
        self.columns = _CardColumns(left, [self.look_card], single)
        settings_scroll.setWidget(self.columns)
        self.settings_scroll = settings_scroll
        body.addWidget(settings_scroll, 1)
        self.preview_card = Card()
        self.preview = ChatPreview()
        self.preview_note = muted("", "faint", wrap=True)
        self.preview_card.body.addWidget(self.preview, 1)
        self.preview_card.body.addWidget(self.preview_note)
        body.addWidget(self.preview_card)
        self.root.addLayout(body, 1)

        self._preview_timer = QTimer(self)
        self._preview_timer.setInterval(500)  # fade-outs in the preview
        self._preview_timer.timeout.connect(self._update_preview)
        state.chat_changed.connect(self._update_preview)
        self.retranslate()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._preview_timer.start()
        self._update_preview()
        self._fit_preview()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._preview_timer.stop()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit_preview()

    def _fit_preview(self) -> None:
        """The preview card is as wide as a 400 × 600 overlay drawn at the card's
        height, so no empty bands at its sides; the settings get the rest."""
        from app.ui.widgets.chat_preview import SOURCE_H, SOURCE_W

        margins = self.preview_card.body.contentsMargins()
        chrome = self.preview_card.height() - self.preview.height()
        drawn_h = max(320, self.preview_card.height() - chrome - 22) if self.preview.height() else 600
        width = round(drawn_h * SOURCE_W / SOURCE_H) + margins.left() + margins.right() + 8
        width = max(300, min(width, 560, self.width() // 2))
        if self.preview_card.width() != width:
            self.preview_card.setFixedWidth(width)

    def _update_preview(self) -> None:
        if not self.isVisible():
            return
        settings = self.state.settings()
        if settings.get("chat-7tv", True):
            seventv.load(twitch_chat.room_id)  # global emotes for the preview even before the chat connects
        self.preview.set_state(settings, twitch_chat.snapshot(60))
        self.messages_card.show_7tv()
        self.preview_note.setText(i18n.t("stream.preview_sample") if self.preview.sample else i18n.t("stream.preview_live"))

    def retranslate(self) -> None:
        self.header.set_text(i18n.t("stream.chat_title"), i18n.t("stream.chat_subtitle"))
        self.preview_card.set_title(i18n.t("stream.preview"))
        self.chat_card.retranslate()
        self.look_card.retranslate()
        self.messages_card.retranslate()
        if self.trigger_card is not None:
            self.trigger_card.retranslate()
        self._fit_settings()

    def _fit_settings(self) -> None:
        # Horizontal scrolling is off, so the settings must be at least as wide as
        # one column of cards — otherwise their right edge is cut off (longer languages too).
        scroll = self.settings_scroll
        needed = self.columns.minimumSizeHint().width() + scroll.verticalScrollBar().sizeHint().width()
        scroll.setMinimumWidth(max(400, needed))


_PANEL_TABS = ("stream.tab_layout", "stream.tab_connect")


class PanelScreen(Screen):
    """The grid editor and connecting devices, switched in the header."""

    def __init__(self, state: AppState):
        super().__init__(state)
        segmented = QFrame()
        segmented.setObjectName("segmented")
        segment_layout = QHBoxLayout(segmented)
        segment_layout.setContentsMargins(3, 3, 3, 3)
        segment_layout.setSpacing(2)
        self.tab_group = QButtonGroup(self)
        self.tab_buttons = []
        for index in range(len(_PANEL_TABS)):
            button = QPushButton()
            button.setObjectName("segment")
            button.setCheckable(True)
            button.setCursor(Qt.PointingHandCursor)
            button.clicked.connect(lambda _=False, i=index: self.show_tab(i))
            self.tab_group.addButton(button, index)
            segment_layout.addWidget(button)
            self.tab_buttons.append(button)
        self.header.actions.addWidget(segmented)

        self.stack = QStackedWidget()
        self.root.addWidget(self.stack, 1)
        self.editor = LayoutEditor(state)
        self.stack.addWidget(self.editor)

        connect_page = QScrollArea()
        connect_page.setWidgetResizable(True)
        connect_page.setFrameShape(QFrame.NoFrame)
        connect_holder = QWidget()
        connect_layout = QVBoxLayout(connect_holder)
        connect_layout.setContentsMargins(0, 0, 6, 0)
        connect_layout.setSpacing(16)
        self.panel_card = PanelCard(state)
        connect_layout.addWidget(self.panel_card)
        self.steps_card = Card()
        self.steps = muted("", "muted", wrap=True)
        self.steps_card.body.addWidget(self.steps)
        connect_layout.addWidget(self.steps_card)
        connect_layout.addStretch()
        connect_page.setWidget(connect_holder)
        self.stack.addWidget(connect_page)

        # Nothing to arrange before a device can connect: start there until access is on.
        self.show_tab(0 if state.settings().get("lan-access") else 1)
        self.retranslate()

    def show_tab(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        self.tab_buttons[index].setChecked(True)

    def retranslate(self) -> None:
        self.header.set_text(i18n.t("stream.panel_title"), i18n.t("stream.panel_subtitle"))
        for button, key in zip(self.tab_buttons, _PANEL_TABS):
            button.setText(i18n.t(key))
        self.steps_card.set_title(i18n.t("stream.steps_title"))
        self.steps.setText(i18n.t("stream.steps"))
        self.panel_card.retranslate()
        self._rebuild_editor()

    def _rebuild_editor(self) -> None:
        """The grid editor has many labels, menus and lists: build it anew in the new
        language instead of retranslating each piece (the layout itself is saved)."""
        if getattr(self, "_editor_language", None) == i18n.get_language():
            return
        self._editor_language = i18n.get_language()
        if not hasattr(self, "_built_once"):
            self._built_once = True  # built in this language by __init__
            return
        current = self.stack.currentIndex()
        old = self.editor
        self.editor = LayoutEditor(self.state)
        self.stack.insertWidget(0, self.editor)
        self.stack.removeWidget(old)
        old.deleteLater()
        self.stack.setCurrentIndex(current)
