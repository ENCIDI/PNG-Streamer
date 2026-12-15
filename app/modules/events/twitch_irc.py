"""Twitch IRC lines (see twitch_chat.parse_line) -> bus events."""
from typing import Any, Dict, List

from app.modules.events.event import make_event, make_user

SOURCE = "twitch"
_GIFTS = ("subgift", "anonsubgift", "submysterygift", "anonsubmysterygift")


def roles(tags: Dict[str, str]) -> set:
    badges = {b.split("/", 1)[0] for b in (tags.get("badges") or "").split(",") if b}
    found = set()
    if "broadcaster" in badges:
        found |= {"broadcaster", "mods", "vip", "subs"}
    if tags.get("mod") == "1" or "moderator" in badges:
        found |= {"mods", "vip"}
    if tags.get("vip") == "1" or "vip" in badges:
        found.add("vip")
    if tags.get("subscriber") == "1" or "subscriber" in badges or "founder" in badges:
        found.add("subs")
    return found


def _number(value: Any, default: int = 0) -> int:
    text = str(value or "").strip()
    return int(text) if text.isdigit() else default


def _user(parsed: Dict[str, Any]) -> Dict[str, Any]:
    tags = parsed["tags"]
    login = (tags.get("login") or parsed["prefix"].split("!", 1)[0] or "").lower()
    return make_user(tags.get("user-id", ""), login, tags.get("display-name") or login, tags.get("color", ""),
                     roles(tags))


def events_from(parsed: Dict[str, Any]) -> List[Dict[str, Any]]:
    command, tags = parsed["command"], parsed["tags"]
    channel = (parsed.get("params") or [""])[0].lstrip("#") if parsed.get("params") else ""
    base = {"channel": channel}
    if command == "PRIVMSG":
        user = _user(parsed)
        text = parsed["trailing"]
        if text.startswith("\x01ACTION ") and text.endswith("\x01"):
            text = text[8:-1]
        data = {**base, "message_id": tags.get("id", ""), "first": tags.get("first-msg") == "1",
                "emotes": tags.get("emotes", "")}
        found = [make_event(SOURCE, "chat.message", user, text, data=data)]
        bits = _number(tags.get("bits"))
        if bits:
            found.append(make_event(SOURCE, "cheer", user, text, amount=bits, currency="bits", data=data))
        words = text.strip().split(" ", 1)
        if words and words[0].startswith("!") and len(words[0]) > 1:
            found.append(make_event(SOURCE, "chat.command", user, text, data={
                **data, "command": words[0].lower(), "argument": words[1].strip() if len(words) > 1 else "",
                "bits": bits}))
        return found
    if command == "USERNOTICE":
        kind = tags.get("msg-id", "")
        user = _user(parsed)
        text = parsed["trailing"] or None
        if kind in ("sub", "resub"):
            months = _number(tags.get("msg-param-cumulative-months"), 1)
            return [make_event(SOURCE, kind, user, text, amount=months, data={
                **base, "tier": tags.get("msg-param-sub-plan", ""), "months": months})]
        if kind in _GIFTS:
            mass = kind.endswith("mysterygift")
            count = _number(tags.get("msg-param-mass-gift-count"), 1) if mass else 1
            return [make_event(SOURCE, "gift", user, text, amount=count, data={
                **base, "tier": tags.get("msg-param-sub-plan", ""), "anonymous": kind.startswith("anon"),
                "recipient": tags.get("msg-param-recipient-display-name", ""), "mass": mass,
                "part_of_mass": bool(tags.get("msg-param-community-gift-id")) and not mass})]
        if kind == "raid":
            viewers = _number(tags.get("msg-param-viewerCount"))
            raider = make_user(tags.get("user-id", ""), tags.get("msg-param-login") or user["login"],
                               tags.get("msg-param-displayName") or user["name"], tags.get("color", ""), user["roles"])
            return [make_event(SOURCE, "raid", raider, amount=viewers, data=base)]
        return []
    if command == "CLEARMSG":
        return [make_event(SOURCE, "chat.deleted", data={**base, "message_id": tags.get("target-msg-id", ""),
                                                         "login": tags.get("login", "")})]
    if command == "CLEARCHAT":
        return [make_event(SOURCE, "chat.cleared", data={**base, "login": parsed["trailing"].lower()})]
    return []
