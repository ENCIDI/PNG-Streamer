import json
from pathlib import Path
from typing import Any, Dict, List

from fastapi import WebSocket
from fastapi.responses import FileResponse, HTMLResponse, Response

from app.modules import audio_manager as am, chat_style, logic_manager as lm, panel_layout, slots, storage_manager as sm
from app.modules.studio_bridge import service as avatar_service
from app.modules.twitch_chat import chat as twitch_chat, visible
from app.modules.web.core import APP, FONTS_DIR, PANEL_ASSETS, load_page
from app.modules.web.guard import NO_REFERRER, socket_allowed
from app.modules.web.helpers import FEED_ERRORS, Feed
from app.modules.web.pages import panel_strings
from app.modules.web.server import is_running
from app.ui import i18n

PANEL_HEARTBEAT_TIMEOUT = 30.0
_CHAT_FONTS = {"Inter-Regular.ttf", "Inter-Medium.ttf", "Inter-SemiBold.ttf"}


@APP.get("/panel", response_class=HTMLResponse)
def panel_page() -> HTMLResponse:
    html = load_page("panel.html")
    html = html.replace("__STRINGS__", json.dumps(panel_strings(), ensure_ascii=False)).replace("__LANG__", i18n.get_language())
    return HTMLResponse(html, headers=NO_REFERRER)


@APP.get("/panel/manifest.json")
def panel_manifest() -> dict:
    return {
        "name": "PNG Streamer",
        "short_name": "PNG Streamer",
        "start_url": "/panel",
        "display": "standalone",
        "background_color": "#0D0E12",
        "theme_color": "#0D0E12",
        "icons": [
            {"src": "/panel/assets/icon-192.png", "sizes": "192x192", "type": "image/png"},
            {"src": "/panel/assets/icon-512.png", "sizes": "512x512", "type": "image/png"},
        ],
    }


@APP.get("/panel/assets/{name}")
def panel_asset(name: str) -> Response:
    path = PANEL_ASSETS / Path(name).name
    if not path.is_file() or path.suffix not in (".png", ".webm", ".mp4"):
        return Response(status_code=404)
    return FileResponse(path, headers={"Cache-Control": "max-age=3600"})


def panel_state() -> Dict[str, Any]:
    profile = lm.get_active_image_profile() or {}
    settings = sm.load_settings()["settings"]
    doc = avatar_service.doc() if lm.is_advanced(profile) else None
    sound = lm.get_active_sound_profile() or {}
    state = {
        "type": "state",
        "live": is_running(),
        "advanced": lm.is_advanced(profile),
        "profile": profile.get("id"),
        "profile_name": profile.get("name"),
        "sound_profile": sound.get("id"),
        "profiles": [{"id": p["id"], "name": p.get("name") or str(p["id"])} for p in sm.list_profiles()],
        "sound_profiles": [{"id": p["id"], "name": p.get("name") or str(p["id"])} for p in sm.list_sound_profiles()],
        "params": [
            {
                "id": p["id"],
                "name": p.get("name") or p["id"],
                "type": p["type"],
                "min": p.get("min", 0),
                "max": p.get("max", 1),
                "value": p.get("value"),
                "hotkey": p.get("hotkey", ""),
                "manual": p.get("source", "none") == "none",
            }
            for p in avatar_service.params()
        ],
        "sequences": [{"id": s["id"], "name": s.get("name") or s["id"]} for s in (doc or {}).get("sequences", [])],
        "chat_enabled": bool(settings.get("chat-enabled") and settings.get("twitch-channel")),
        "chat_channel": settings.get("twitch-channel", ""),
        "slots": [{"id": s["id"], "name": s["name"] or i18n.t("slots.name", number=s["id"]),
                   "profile": s["image-profile"], "sound_profile": s["sound-profile"]}
                  for s in slots.list_slots() if s["enabled"]],
    }
    layout = panel_layout.resolve(settings.get("panel-layout"), state, i18n.t)
    state["pages"] = layout["pages"]
    state["chat_shown"] = panel_layout.uses(layout, "chat")
    state["meter_shown"] = panel_layout.uses(layout, "meter")
    return state


def _chat_style() -> Dict[str, Any]:
    look = chat_style.style(sm.load_settings()["settings"])
    return {"type": "style", **look, "bg_css": chat_style.rgba(look["bg_color"], look["bg"])}


def _chat_messages(limit: int) -> List[Dict[str, Any]]:
    return visible(twitch_chat.snapshot(limit * 2), sm.load_settings()["settings"])[-limit:]


@APP.websocket("/panel/ws")
async def panel_socket(websocket: WebSocket) -> None:
    if not socket_allowed(websocket):
        await websocket.close(code=4403)
        return
    await websocket.accept()
    feed = Feed(websocket)
    last_state = None
    last_chat = None
    try:
        while feed.open and feed.silent_for() < PANEL_HEARTBEAT_TIMEOUT:
            state = panel_state()
            if state != last_state:
                await feed.send(state)
                last_state = state
            settings = sm.load_settings()["settings"]
            chat_key = (twitch_chat.revision, settings.get("chat-hide-commands"), settings.get("chat-hidden-users"),
                        settings.get("chat-7tv"), settings.get("chat-hide-links"))
            if state["chat_shown"] and chat_key != last_chat:
                last_chat = chat_key
                await feed.send({"type": "chat", "messages": _chat_messages(150)})
            if state["meter_shown"]:
                await feed.send({"type": "level", "v": round(am.get_current_volume(), 1)})
            await feed.wait(0.1)
    except FEED_ERRORS:
        pass
    finally:
        feed.close()


@APP.get("/chat", response_class=HTMLResponse)
def chat_page() -> str:
    return load_page("chat.html").replace("__STYLE__", json.dumps(_chat_style()))


@APP.get("/chat/fonts/{name}")
def chat_font(name: str) -> Response:
    """The app's Inter for the overlay: OBS shows the chat in the same font as the preview."""
    path = FONTS_DIR / Path(name).name
    if path.name not in _CHAT_FONTS or not path.is_file():
        return Response(status_code=404)
    return FileResponse(path, media_type="font/ttf", headers={"Cache-Control": "max-age=86400"})


@APP.websocket("/chat/ws")
async def chat_socket(websocket: WebSocket) -> None:
    if not socket_allowed(websocket):
        await websocket.close(code=4403)
        return
    await websocket.accept()
    feed = Feed(websocket)
    last = -1
    last_style = None
    last_filter = None
    try:
        while feed.open:
            style = _chat_style()
            if style != last_style:
                await feed.send(style)
                last_style = style
            settings = sm.load_settings()["settings"]
            chat_filter = (settings.get("chat-hide-commands"), settings.get("chat-hidden-users"), settings.get("chat-7tv"),
                           settings.get("chat-hide-links"))
            if twitch_chat.revision != last or chat_filter != last_filter:
                last, last_filter = twitch_chat.revision, chat_filter
                await feed.send({"type": "chat", "messages": _chat_messages(50)})
            await feed.wait(0.2)
    except FEED_ERRORS:
        pass
    finally:
        feed.close()
