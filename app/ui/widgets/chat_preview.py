"""Preview of the Twitch chat overlay: drawn the way chat.html shows it in OBS
(bottom-anchored bubbles, name colors, emotes), with the overlay settings
applied live. Shows sample messages until the real chat has some."""
import time
from typing import Any, Dict, List, Optional, Tuple

from PySide6.QtCore import QRectF, QSize, Qt, QUrl
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QLinearGradient, QPainter, QPen, QPixmap
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import QSizePolicy, QWidget

from app.modules import chat_style, twitch_chat as tc
from app.ui import i18n, theme

SOURCE_W, SOURCE_H = 400, 600  # the browser source size the README suggests

# Text parts are translation keys ("t:…"), so the sample speaks the app's language.
_SAMPLE = [
    ("Lis_Ryzhiy", "#FF7AC6", [("text", "t:chat_sample.hello"), ("text", " "), ("emote", "25")]),
    ("nightbot", "#5AC8FA", [("text", "t:chat_sample.follow")]),
    ("pixel_owl", "#C8F65A", [("text", "!discord")]),
    ("MoonCat", "#B58CFF", [("text", "t:chat_sample.avatar")]),
    ("dark_knight", "#1E1E7A", [("text", "GG "), ("emote", "354"), ("text", " "), ("emote", "354")]),
    ("streamfan", "#FFB547", [("text", "t:chat_sample.next")]),
    ("pepe_fan", "#4CD9A0", [("text", "EZ RainTime Clap PETPET")]),
]


def sample_messages() -> List[Dict[str, Any]]:
    now = time.time()
    messages = []
    for index, (name, color, parts) in enumerate(_SAMPLE):
        fragments = [
            {"type": "emote", "text": "Kappa" if value == "25" else "4Head", "url": tc.EMOTE_URL.format(id=value)}
            if kind == "emote" else {"type": "text", "text": i18n.t(value[2:]) if value.startswith("t:") else value}
            for kind, value in parts
        ]
        messages.append({
            "id": f"sample-{index}", "user": name.lower(), "name": name, "color": tc.readable(color),
            "text": "".join(f["text"] for f in fragments), "action": False, "fragments": fragments, "time": now,
        })
    return messages


class _Emotes:
    """Downloads emote images once and keeps them for the session."""

    def __init__(self) -> None:
        self._network: Optional[QNetworkAccessManager] = None
        self.images: Dict[str, QPixmap] = {}
        self._pending: set = set()
        self._listeners: List[Any] = []

    def get(self, url: str, listener: QWidget) -> Optional[QPixmap]:
        if url in self.images:
            return self.images[url]
        if listener not in self._listeners:
            self._listeners.append(listener)
            listener.destroyed.connect(lambda *_: self._listeners.remove(listener) if listener in self._listeners else None)
        if url not in self._pending:
            if self._network is None:
                self._network = QNetworkAccessManager()
            self._pending.add(url)
            reply = self._network.get(QNetworkRequest(QUrl(url)))
            reply.finished.connect(lambda r=reply, u=url: self._done(r, u))
        return None

    def _done(self, reply: QNetworkReply, url: str) -> None:
        pixmap = QPixmap()
        if reply.error() == QNetworkReply.NoError and pixmap.loadFromData(reply.readAll()):
            self.images[url] = pixmap
        reply.deleteLater()
        for listener in list(self._listeners):
            listener.update()


_EMOTES = _Emotes()


class ChatPreview(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumSize(260, 320)
        self.settings: Dict[str, Any] = {}
        self.messages: List[Dict[str, Any]] = []
        self.sample = True

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return QSize(420, 600)

    def set_state(self, settings: Dict[str, Any], messages: List[Dict[str, Any]]) -> None:
        self.settings = settings
        fade = chat_style.style(settings)["fade"]
        live = tc.visible(messages, settings)
        if fade > 0:
            live = [m for m in live if time.time() - m["time"] < fade]
        self.sample = not live
        self.messages = tc.visible(sample_messages(), settings) if self.sample else live
        self.update()

    # --- layout of one message ---------------------------------------------------------
    def _layout(self, message: Dict[str, Any], width: float, fonts: Tuple[QFont, QFont],
                emote_scale: float = 1.5) -> Tuple[List[Tuple], float]:
        """Returns ([(kind, x, y, payload, color, w, line_h)], height) for a bubble whose
        text area is `width` wide. kind is "name", "text" or "emote" (payload: url); y is
        the top of the run's line and line_h its height (taller only where an emote is,
        as in the browser)."""
        name_font, text_font = fonts
        metrics = QFontMetricsF(text_font)
        name_metrics = QFontMetricsF(name_font)
        emote_h = metrics.height() * emote_scale / 1.2
        line_h = 1.0  # while laying out, y counts lines; turned into pixels at the end
        runs: List[Tuple] = []
        x, y = 0.0, 0.0
        tokens: List[Tuple[str, str, Optional[Dict[str, Any]]]] = []
        name_text = message["name"] + (" " if message.get("action") else ": ")
        tokens.append(("name", name_text, None))
        for fragment in message["fragments"]:
            if fragment["type"] == "emote":
                tokens.append(("emote", fragment["text"], fragment))
            else:
                for word in fragment["text"].split(" "):
                    tokens.append(("text", word, None))
                    tokens.append(("text", " ", None))
                tokens.pop()
        last_emote: Optional[Tuple] = None
        for kind, text, fragment in tokens:
            if kind == "emote":
                emote_w = emote_h * float(fragment.get("ratio") or 1)
                if fragment.get("zero_width") and last_emote is not None:
                    # On top of the emote before it, centered, taking no room.
                    _, ex, ey, _, _, ew = last_emote
                    runs.append(("emote", ex + (ew - emote_w) / 2, ey, fragment["url"], None, emote_w))
                    continue
                advance = emote_w + 2
            else:
                advance = (name_metrics if kind == "name" else metrics).horizontalAdvance(text)
            if x + advance > width and x > 0 and text != " ":
                x, y = 0.0, y + line_h
            if text == " " and x == 0:
                continue
            if kind != "emote" and text.strip():
                last_emote = None
            if kind == "text" and advance > width:  # one very long word: break it
                chunk = ""
                for char in text:
                    if x + metrics.horizontalAdvance(chunk + char) > width and chunk:
                        runs.append(("text", x, y, chunk, None, metrics.horizontalAdvance(chunk)))
                        x, y, chunk = 0.0, y + line_h, ""
                    chunk += char
                runs.append(("text", x, y, chunk, None, metrics.horizontalAdvance(chunk)))
                x += metrics.horizontalAdvance(chunk)
                continue
            if kind == "emote":
                last_emote = ("emote", x, y, fragment["url"], None, advance - 2)
                runs.append(last_emote)
            else:
                runs.append((kind, x, y, text, message["color"] if kind == "name" else None, advance))
            x += advance
        text_h = metrics.height() * 1.05
        heights = [text_h] * (int(y) + 1)
        for run in runs:
            if run[0] == "emote":
                heights[int(run[2])] = max(text_h, emote_h)
        tops = [sum(heights[:i]) for i in range(len(heights))]
        placed = [(*run[:2], tops[int(run[2])], *run[3:], heights[int(run[2])]) for run in runs]
        return placed, sum(heights)

    # --- painting ------------------------------------------------------------------------
    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        area = QRectF(self.rect()).adjusted(0, 0, 0, -22)
        scale = min(area.width() / SOURCE_W, area.height() / SOURCE_H)
        source = QRectF(0, 0, SOURCE_W * scale, SOURCE_H * scale)
        source.moveCenter(area.center())
        # What the stream looks like behind the transparent overlay.
        p.setPen(QPen(theme.color(theme.BORDER_STRONG), 1))
        gradient = QLinearGradient(source.topLeft(), source.bottomRight())
        gradient.setColorAt(0, theme.color("#2A3040"))
        gradient.setColorAt(1, theme.color("#1C2029"))
        p.setBrush(gradient)
        p.drawRoundedRect(source, 10, 10)
        p.setPen(Qt.NoPen)
        p.setBrush(theme.color(theme.TEXT, 0.05))
        step = 16
        x = source.left() + step / 2
        while x < source.right():
            y = source.top() + step / 2
            while y < source.bottom():
                p.drawEllipse(QRectF(x - 0.9, y - 0.9, 1.8, 1.8))
                y += step
            x += step
        p.setPen(theme.color(theme.FAINT))
        p.setFont(theme.font(8))
        caption = f"{SOURCE_W} × {SOURCE_H}"
        p.drawText(QRectF(source.left(), source.bottom() + 4, source.width(), 18), Qt.AlignCenter, caption)

        look = chat_style.style(self.settings)
        font_px = look["font"] * scale
        name_font = theme.font(9, QFont.ExtraBold)
        text_font = theme.font(9, QFont.DemiBold)
        if look["family"] != "Inter":  # the app's own font is Inter
            name_font.setFamily(look["family"])
            text_font.setFamily(look["family"])
        name_font.setPixelSize(max(6, round(font_px)))
        text_font.setPixelSize(max(6, round(font_px)))
        background = QColor(look["bg_color"])
        background.setAlphaF(look["bg"])
        text_color = QColor(look["text"])
        right, down = look["align"] == "right", look["direction"] == "down"

        p.save()
        p.setClipRect(source.adjusted(1, 1, -1, -1))
        pad_x, pad_y, gap, edge = 12 * scale, 8 * scale, 8 * scale, 12 * scale
        radius = look["radius"] * scale
        inner = source.width() - 2 * edge - 2 * pad_x
        # Newest first, away from the anchored edge (the bottom, or the top for "down").
        cursor = source.top() + edge if down else source.bottom() - edge
        metrics = QFontMetricsF(text_font)
        for message in reversed(self.messages[-look["max"]:]):
            runs, text_h = self._layout(message, inner, (name_font, text_font), look["emote"])
            used = max((r[1] + r[5] for r in runs), default=0)
            width = inner + 2 * pad_x if look["full_width"] else min(inner, used) + 2 * pad_x
            height = text_h + 2 * pad_y
            left = source.right() - edge - width if right else source.left() + edge
            top = cursor if down else cursor - height
            bubble = QRectF(left, top, width, height)
            p.setPen(Qt.NoPen)
            p.setBrush(background)
            p.drawRoundedRect(bubble, radius, radius)
            # Right-aligned text: each line is pushed to the bubble's right edge.
            line_ends: Dict[float, float] = {}
            for run in runs:
                line_ends[run[2]] = max(line_ends.get(run[2], 0.0), run[1] + run[5])
            for kind, rx, ry, payload, color, run_w, box_h in runs:
                shift = (width - 2 * pad_x - line_ends[ry]) if right else 0.0
                x, y = bubble.left() + pad_x + rx + shift, bubble.top() + pad_y + ry
                if kind == "emote":
                    size = metrics.height() * look["emote"] / 1.2
                    pixmap = _EMOTES.get(payload, self)
                    target = QRectF(x, y + (box_h - size) / 2, run_w, size)
                    if pixmap is not None:
                        p.drawPixmap(target, pixmap, QRectF(pixmap.rect()))
                    continue
                font = name_font if kind == "name" else text_font
                p.setFont(font)
                if look["shadow"]:
                    p.setPen(QColor(0, 0, 0, 150))
                    p.drawText(QRectF(x, y + 1, 2000, box_h), Qt.AlignLeft | Qt.AlignVCenter, payload)
                p.setPen(QColor(color) if color and look["name_colors"] else text_color)
                p.drawText(QRectF(x, y, 2000, box_h), Qt.AlignLeft | Qt.AlignVCenter, payload)
            cursor = bubble.bottom() + gap if down else bubble.top() - gap
            if (down and cursor > source.bottom()) or (not down and cursor < source.top()):
                break
        p.restore()
