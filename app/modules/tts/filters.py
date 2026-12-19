"""Turning a chat message into something worth reading aloud, or None to skip it."""
import re
from typing import Any, Dict, Iterable, List, Optional

LINK = re.compile(r"(?i)\b(?:https?://\S+|www\.\S+|[a-z0-9-]+\.(?:com|net|org|ru|tv|gg|io|me|ly|be|co|uk|de|ua)\b\S*)")
REPEAT = re.compile(r"(.)\1{3,}")
SPACES = re.compile(r"\s+")
EMOJI = re.compile(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u200D\u20E3\U000E0020-\U000E007F]")


def words(text: str) -> List[str]:
    return [w.strip().casefold() for w in re.split(r"[,\n]", text or "") if w.strip()]


def replacement_pairs(text: str) -> List[tuple]:
    pairs = []
    for line in (text or "").splitlines():
        if "=" in line:
            source, target = line.split("=", 1)
            if source.strip():
                pairs.append((source.strip(), target.strip()))
    return pairs


def apply_replacements(text: str, pairs: Iterable[tuple]) -> str:
    for source, target in pairs:
        pattern = r"(?<!\w)" + re.escape(source) + r"(?!\w)"
        text = re.sub(pattern, lambda _m, t=target: f" {t} ", text, flags=re.IGNORECASE)
    return text


def clean(text: str, emotes: Iterable[str] = (), settings: Optional[Dict[str, Any]] = None) -> Optional[str]:
    """None when the message must not be read (a banned word, nothing left to read)."""
    settings = settings or {}
    out = text or ""
    if out.startswith("\x01ACTION ") and out.endswith("\x01"):
        out = out[8:-1]
    link_word = settings.get("tts-link-word", "")
    out = LINK.sub(f" {link_word} " if link_word else " ", out)
    skip_emotes = set(emotes) if settings.get("tts-skip-emotes", True) else set()
    if skip_emotes:
        out = " ".join(w for w in out.split() if w not in skip_emotes)
    out = REPEAT.sub(lambda m: m.group(1) * 3, out)
    out = EMOJI.sub(" ", out)
    pairs = replacement_pairs(settings.get("tts-replacements", ""))
    if pairs:
        out = apply_replacements(out, pairs)
    banned = words(settings.get("tts-banned", ""))
    if banned:
        lowered = out.casefold()
        if settings.get("tts-banned-mode", "skip") == "skip":
            if any(word in lowered for word in banned):
                return None
        else:
            for word in banned:
                out = re.sub(re.escape(word), settings.get("tts-banned-replacement", "") or " ", out, flags=re.I)
    out = SPACES.sub(" ", out).strip()
    limit = int(settings.get("tts-max-length", 200) or 200)
    if len(out) > limit:
        if settings.get("tts-too-long", "cut") == "skip":
            return None
        cut = out[:limit]
        out = cut[:cut.rfind(" ")] if " " in cut[limit // 2:] else cut
    return out if re.search(r"\w", out) else None


def emote_words(text: str, emotes_tag: str) -> List[str]:
    """The words of a message that are Twitch emotes (from the IRC emotes tag)."""
    found = []
    for part in (emotes_tag or "").split("/"):
        if ":" not in part:
            continue
        for span in part.split(":", 1)[1].split(","):
            try:
                start, end = (int(x) for x in span.split("-"))
            except ValueError:
                continue
            found.append(text[start:end + 1])
    return found


def sentences(text: str, size: int = 160) -> List[str]:
    """Long texts are read in pieces, so reading starts sooner and a skip stops sooner."""
    parts = re.split(r"(?<=[.!?…])\s+", text)
    chunks: List[str] = []
    for part in parts:
        while len(part) > size:
            cut = part.rfind(" ", 0, size)
            cut = cut if cut > size // 3 else size
            chunks.append(part[:cut].strip())
            part = part[cut:].strip()
        if part:
            chunks.append(part)
    return chunks
