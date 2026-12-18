"""Overlay widgets that go with the ready-made boards: created on first use, never overwritten."""
from typing import Any, Dict, List, Optional

from app.modules.widgets import store

ACCENT = "#C8F65A"
DANGER = "#FF4D4D"


def _frame(width: int, height: int) -> Dict[str, Any]:
    return {"id": "bg", "type": "shape", "x": 0, "y": 0, "w": width, "h": height, "radius": 22, "fill_opacity": 88,
            "border_width": 2}


def _text(element_id: str, x: int, y: int, w: int, h: int, template: str, size: int, **extra: Any) -> Dict[str, Any]:
    return {"id": element_id, "type": "text", "x": x, "y": y, "w": w, "h": h, "template": template, "size": size, **extra}


def _bar(element_id: str, x: int, y: int, w: int, h: int, value: str, maximum: str, fill: str) -> Dict[str, Any]:
    return {"id": element_id, "type": "progress", "x": x, "y": y, "w": w, "h": h, "value": value, "max": maximum,
            "fill": fill, "radius": 14}


def boss() -> Dict[str, Any]:
    elements: List[Dict[str, Any]] = [
        _frame(900, 250),
        _text("title", 30, 14, 560, 46, "BOSS · LEVEL {fields.level}", 30, align="left", color=ACCENT),
        _text("phase", 560, 14, 310, 46, "{fields.phase}", 26, align="right", color=DANGER),
        _bar("hp_bar", 30, 74, 840, 46, "{fields.hp}", "{fields.maxhp}", DANGER),
        _text("hp_text", 30, 74, 840, 46, "{fields.hp} / {fields.maxhp}", 28),
        _text("top", 30, 144, 840, 70, "Top damage: {fields.top_name} · {fields.top_dmg}", 30, align="left"),
    ]
    return {"id": "boss", "name": "Chat boss", "kind": "overlay", "size": [900, 250], "elements": elements,
            "fields": {"hp": 1000, "maxhp": 1000, "level": 1, "phase": "FRESH", "top_name": "-", "top_dmg": 0}}


def auction() -> Dict[str, Any]:
    elements = [
        _frame(900, 270),
        _text("state", 600, 14, 270, 44, "{fields.state}", 26, align="right", color=ACCENT),
        _text("lot", 30, 14, 560, 44, "LOT: {fields.lot}", 30, align="left"),
        _text("bid", 30, 78, 840, 100, "{fields.bid}", 84, color=ACCENT),
        _text("leader", 30, 196, 840, 54, "Leader: {fields.leader}", 30),
    ]
    return {"id": "auction", "name": "Auction", "kind": "overlay", "size": [900, 270], "elements": elements,
            "fields": {"lot": "-", "bid": 0, "leader": "-", "state": "WAITING"}}


def votes() -> Dict[str, Any]:
    elements = [
        _frame(700, 230),
        _text("title", 30, 12, 640, 44, "Vote: !yes or !no", 28, color=ACCENT),
        _text("yes_label", 30, 70, 150, 50, "YES {fields.yes}", 28, align="left"),
        _bar("yes_bar", 190, 78, 480, 36, "{fields.yes}", "{fields.total}", ACCENT),
        _text("no_label", 30, 140, 150, 50, "NO {fields.no}", 28, align="left"),
        _bar("no_bar", 190, 148, 480, 36, "{fields.no}", "{fields.total}", DANGER),
    ]
    return {"id": "votes", "name": "Yes/no vote", "kind": "overlay", "size": [700, 230], "elements": elements,
            "fields": {"yes": 0, "no": 0, "total": 1}}


BUILDERS = {"boss": boss, "auction": auction, "votes": votes}


def ensure(name: str) -> Optional[str]:
    """The widget a board needs, made if it is not there yet."""
    build = BUILDERS.get(name)
    if build is None:
        return None
    raw = build()
    if store.find(raw["id"]) is None:
        store.save(store.normalize(raw, raw["id"]))
    return raw["id"]
