import asyncio
import base64
import json
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
import uvicorn

from app import features, paths
from app.modules import audio_manager as am, lan, logging_manager as logm, logic_manager as lm, panel_layout, storage_manager as sm
from app.modules.events.bus import bus
from app.modules.events.event import make_event
from app.modules.twitch_chat import chat as twitch_chat
from app.modules.output import normalize_output
from app.modules import slots
from app.modules.studio_bridge import service as avatar_service, service_for as avatar_service_for
from app.version import __version__

_LOGGER = logm.get_logger(__name__)


_server_lock = threading.Lock()
_server_thread: Optional[threading.Thread] = None
_server: Optional[uvicorn.Server] = None
_current_port: Optional[int] = None

_SIMPLE_FPS = 30
_AVATAR_FPS = 60

_APP = FastAPI()

_TRANSPARENT_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADElEQVR4nGNgAAAAAgAB5SfUoAAAAABJRU5ErkJggg=="
)


_PANEL_ASSETS = paths.RESOURCES_DIR / "assets" / "panel"
_PUBLIC_PANEL_FILES = {"manifest.json", "icon-192.png", "icon-512.png"}


def _request_token(request: Request) -> Optional[str]:
    return request.cookies.get(lan.COOKIE) or request.query_params.get("token")


@_APP.middleware("http")
async def _lan_guard(request: Request, call_next):
    """Requests from this computer pass; other devices need the pairing token
    (the QR link sets it as a cookie)."""
    host = request.client.host if request.client else None
    if lan.is_local(host):
        return await call_next(request)
    if not lan.enabled():
        return Response(status_code=403)
    path = request.url.path
    if path.startswith("/panel/assets/") and path.rsplit("/", 1)[-1] in _PUBLIC_PANEL_FILES or path == "/panel/manifest.json":
        return await call_next(request)
    query_token = request.query_params.get("token")
    if query_token and lan.check_token(query_token) and path == "/panel":
        response = RedirectResponse("/panel", status_code=303)
        response.set_cookie(lan.COOKIE, query_token, max_age=365 * 24 * 3600, httponly=True, samesite="lax")
        return response
    if not lan.check_token(_request_token(request)):
        return HTMLResponse(_panel_denied(), status_code=403)
    return await call_next(request)


def _socket_allowed(websocket: WebSocket) -> bool:
    host = websocket.client.host if websocket.client else None
    if lan.is_local(host):
        return True
    return lan.enabled() and lan.check_token(websocket.cookies.get(lan.COOKIE) or websocket.query_params.get("token"))


def _panel_strings() -> Dict[str, str]:
    from app.ui import i18n

    keys = ("live", "stopped", "reactions", "toggles", "sliders", "avatar", "sound", "chat", "controls", "sequence",
            "reaction", "toggle", "simple_hint", "awake", "tap_awake", "offline", "failed", "denied", "page", "mic", "fullscreen", "exit_fullscreen",
            "avatar_live")
    if features.STUDIO:
        keys += ("no_params",)
    return {key: i18n.t(f"panel.{key}") for key in keys}


def _panel_denied() -> str:
    text = _panel_strings()["denied"]
    return (
        "<!doctype html><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
        "<body style='background:#0D0E12;color:#E8EAF0;font:16px system-ui;display:grid;place-items:center;"
        f"height:100vh;margin:0;padding:24px;text-align:center'><p>{text}</p></body>"
    )


class _Feed:
    """An accepted socket the server pushes to. Watches for the client closing
    (reads in the background) and drops clients that stop taking data, e.g. a
    phone that went to sleep without closing the connection."""

    SEND_TIMEOUT = 5.0
    active = 0

    def __init__(self, websocket: WebSocket):
        self.websocket = websocket
        self.last_seen = time.monotonic()
        self._reader = asyncio.ensure_future(self._read())
        _Feed.active += 1

    async def _read(self) -> None:
        try:
            while (await self.websocket.receive())["type"] != "websocket.disconnect":
                self.last_seen = time.monotonic()
        except Exception:
            pass

    @property
    def open(self) -> bool:
        return not self._reader.done()

    def silent_for(self) -> float:
        return time.monotonic() - self.last_seen

    async def send(self, data: Any) -> None:
        await asyncio.wait_for(self.websocket.send_json(data), self.SEND_TIMEOUT)

    async def wait(self, seconds: float) -> None:
        await asyncio.wait({self._reader}, timeout=seconds)

    def close(self) -> None:
        self._reader.cancel()
        _Feed.active -= 1


_FEED_ERRORS = (WebSocketDisconnect, RuntimeError, OSError, asyncio.TimeoutError)
_PANEL_HEARTBEAT_TIMEOUT = 30.0


@_APP.get("/panel", response_class=HTMLResponse)
def panel_page() -> str:
    import json as _json

    from app.ui import i18n

    html = (_PANEL_ASSETS / "panel.html").read_text(encoding="utf-8")
    return html.replace("__STRINGS__", _json.dumps(_panel_strings(), ensure_ascii=False)).replace("__LANG__", i18n.get_language())


@_APP.get("/panel/manifest.json")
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


@_APP.get("/panel/assets/{name}")
def panel_asset(name: str) -> Response:
    path = (_PANEL_ASSETS / Path(name).name)
    if not path.is_file() or path.suffix not in (".png", ".webm", ".mp4"):
        return Response(status_code=404)
    return FileResponse(path, headers={"Cache-Control": "max-age=3600"})


def panel_state() -> Dict[str, Any]:
    from app.ui import i18n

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


@_APP.websocket("/panel/ws")
async def panel_socket(websocket: WebSocket) -> None:
    if not _socket_allowed(websocket):
        await websocket.close(code=4403)
        return
    await websocket.accept()
    feed = _Feed(websocket)
    last_state = None
    last_chat = None
    try:
        while feed.open and feed.silent_for() < _PANEL_HEARTBEAT_TIMEOUT:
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
    except _FEED_ERRORS:
        pass
    finally:
        feed.close()


@_APP.get("/chat", response_class=HTMLResponse)
def chat_page() -> str:
    html = (_PANEL_ASSETS / "chat.html").read_text(encoding="utf-8")
    return html.replace("__STYLE__", json.dumps(_chat_style()))


_CHAT_FONTS = {"Inter-Regular.ttf", "Inter-Medium.ttf", "Inter-SemiBold.ttf"}


@_APP.get("/chat/fonts/{name}")
def chat_font(name: str) -> Response:
    """The app's Inter for the overlay: OBS shows the chat in the same font as the preview."""
    path = paths.RESOURCES_DIR / "assets" / "fonts" / Path(name).name
    if path.name not in _CHAT_FONTS or not path.is_file():
        return Response(status_code=404)
    return FileResponse(path, media_type="font/ttf", headers={"Cache-Control": "max-age=86400"})


def _chat_style() -> Dict[str, Any]:
    from app.modules import chat_style

    look = chat_style.style(sm.load_settings()["settings"])
    return {"type": "style", **look, "bg_css": chat_style.rgba(look["bg_color"], look["bg"])}


def _chat_messages(limit: int) -> List[Dict[str, Any]]:
    from app.modules.twitch_chat import visible

    return visible(twitch_chat.snapshot(limit * 2), sm.load_settings()["settings"])[-limit:]


@_APP.websocket("/chat/ws")
async def chat_socket(websocket: WebSocket) -> None:
    if not _socket_allowed(websocket):
        await websocket.close(code=4403)
        return
    await websocket.accept()
    feed = _Feed(websocket)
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
    except _FEED_ERRORS:
        pass
    finally:
        feed.close()


@_APP.get("/", response_class=HTMLResponse)
def widget_root() -> str:
    return _WIDGET_HTML


@_APP.get("/widget", response_class=HTMLResponse)
def widget_page() -> str:
    return _WIDGET_HTML


@_APP.get("/widget/{slot_id}", response_class=HTMLResponse)
def widget_slot_page(slot_id: int) -> Response:
    if slots.get(slot_id) is None:
        return Response(status_code=404)
    return HTMLResponse(_WIDGET_HTML)


def _slot_of(request: Any) -> Optional[int]:
    """?slot=N of a request; None when it names no slot."""
    raw = request.query_params.get("slot")
    if raw is None:
        return slots.MAIN
    try:
        slot_id = int(raw)
    except ValueError:
        return None
    return slot_id if slots.get(slot_id) is not None else None


def _slot_profile(slot_id: int) -> Optional[Dict[str, Any]]:
    return lm.get_active_image_profile() if slot_id == slots.MAIN else slots.image_profile(slot_id)


def _output(profile: Dict[str, Any]) -> Dict[str, Any]:
    return normalize_output(profile.get("output"))


def _file_version(path: Optional[Path]) -> int:
    try:
        return path.stat().st_mtime_ns if path is not None else 0
    except OSError:
        return 0


def _simple_message(profile: Dict[str, Any]) -> Dict[str, Any]:
    images = []
    for name in lm.referenced_images(profile):
        path = lm.resolve_image_path(name)
        if path is not None:
            images.append({"name": name, "url": "/images/" + quote(name, safe=""), "v": _file_version(path)})
    return {"type": "simple", "output": _output(profile), "images": images}


def _scene_revision(avatar_id: Optional[str]) -> int:
    if not avatar_id:
        return 0
    from app.studio import project as pj

    return pj.revision(avatar_id)


def _avatar_message(avatar_id: str) -> Optional[Dict[str, Any]]:
    from app.studio import project as pj

    doc = pj.load(avatar_id)
    if doc is None:
        return None
    folder = pj.assets_dir(avatar_id)
    return {
        "type": "avatar",
        "canvas": doc["canvas"],
        "assets": [
            {
                "id": a["id"],
                "url": f"/avatar/{avatar_id}/assets/{quote(a['file'], safe='')}",
                "w": a["w"],
                "h": a["h"],
                "v": _file_version(folder / Path(str(a["file"])).name),
            }
            for a in doc["assets"]
        ],
    }


@_APP.websocket("/ws")
async def widget_socket(websocket: WebSocket) -> None:
    """Sends what to preload whenever the avatar changes, then frames: the
    current image for simple profiles (30/s) or the Studio render list (60/s)."""
    if not _socket_allowed(websocket):
        await websocket.close(code=4403)
        return
    slot_id = _slot_of(websocket)
    if slot_id is None:
        await websocket.close(code=4404)
        return
    service = avatar_service_for(slot_id)
    await websocket.accept()
    feed = _Feed(websocket)
    last_revision = None
    try:
        while feed.open:
            profile = _slot_profile(slot_id) or {}
            advanced = lm.is_advanced(profile)
            avatar_id = profile.get("avatar") if advanced else None
            revision = (sm.data_revision(), profile.get("id"), _scene_revision(avatar_id))
            if revision != last_revision:
                message = _avatar_message(avatar_id) if advanced else _simple_message(profile)
                if message is not None:
                    message["output"] = _output(profile)
                if message is not None:
                    await feed.send(message)
                last_revision = revision
            if advanced:
                frame = service.frame()
                if frame is not None:
                    await feed.send({"type": "frame", "t": frame["t"], "items": frame["items"]})
                await feed.wait(1 / _AVATAR_FPS)
            else:
                await feed.send({"type": "state", **lm.compute_state(profile=profile, slot=slot_id)})
                await feed.wait(1 / _SIMPLE_FPS)
    except _FEED_ERRORS:
        pass
    finally:
        feed.close()


def _allowed_image(name: str) -> Optional[Path]:
    """Only files from the images folder or referenced by a profile are served."""
    path = lm.resolve_image_path(name)
    if path is None:
        return None
    try:
        if path.resolve().is_relative_to(paths.IMAGES_DIR.resolve()):
            return path
    except OSError:
        return None
    if any(name in lm.referenced_images(profile) for profile in sm.list_profiles()):
        return path
    return None


@_APP.get("/images/{name:path}")
def widget_asset(name: str) -> Response:
    path = _allowed_image(name)
    if path is None:
        return Response(status_code=404)
    return FileResponse(path, headers={"Cache-Control": "no-cache"})


@_APP.get("/avatar/{avatar_id}/assets/{name}")
def avatar_asset(avatar_id: str, name: str) -> Response:
    try:
        if not features.STUDIO:
            return Response(status_code=404)
        from app.studio import project as pj

        folder = pj.assets_dir(avatar_id).resolve()
    except ValueError:
        return Response(status_code=404)
    path = (folder / Path(name).name).resolve()
    if not path.is_file() or path.parent != folder:
        return Response(status_code=404)
    return FileResponse(path, headers={"Cache-Control": "no-cache"})


@_APP.get("/image.png")
def widget_image() -> Response:
    path, _ = lm.get_current_image_state()
    if path is None:
        return Response(content=_TRANSPARENT_PNG, media_type="image/png")
    return FileResponse(path)


@_APP.get("/state")
def widget_state() -> dict:
    _, shake_level = lm.get_current_image_state()
    return {"shake": shake_level}


@_APP.get("/health")
def health() -> dict:
    return {"status": "ok"}


def _ok(**payload: Any) -> Dict[str, Any]:
    return {"ok": True, **payload}


def _error(text: str, status: int = 404) -> JSONResponse:
    return JSONResponse({"ok": False, "error": text}, status_code=status)


def _brief(item: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    return {"id": item.get("id"), "name": item.get("name")} if item else None


def _announce(request: Request, kind: str, target: Any, value: Any = None, slot_id: int = 1) -> None:
    """Remote presses go on the event bus too, so the event canvas can react to them."""
    from_panel = request.headers.get("x-pngs-source") == "panel"
    data = {"kind": kind, "target": str(target), "slot": slot_id}
    if value is not None:
        data["value"] = value
    bus.publish(make_event("panel" if from_panel else "api", "panel.button" if from_panel else "api.call", data=data))


_NO_SLOT = "slot not found"


@_APP.get("/api/status")
def api_status(request: Request):
    slot_id = _slot_of(request)
    if slot_id is None:
        return _error(_NO_SLOT)
    profile = _slot_profile(slot_id)
    state = lm.compute_state(profile=profile, slot=slot_id)
    sound = lm.get_active_sound_profile() if slot_id == slots.MAIN else slots.sound_profile(slot_id)
    return _ok(
        version=__version__,
        slot=slot_id,
        profile={**_brief(profile), "mode": profile.get("mode")} if profile else None,
        sound_profile=_brief(sound),
        volume=state["volume"],
        avatar=avatar_service_for(slot_id).debug(),
        slots=[{"id": s["id"], "name": s["name"], "enabled": s["enabled"], "image_profile": s["image-profile"],
                "sound_profile": s["sound-profile"]} for s in slots.list_slots()],
    )


@_APP.get("/api/profiles")
def api_profiles() -> dict:
    return _ok(
        profiles=[{**_brief(p), "mode": p.get("mode")} for p in sm.list_profiles()],
        sound_profiles=[_brief(p) for p in sm.list_sound_profiles()],
        params=[
            {"id": p["id"], "name": p["name"], "type": p["type"], "value": p.get("value")}
            for p in avatar_service.params()
        ],
    )


@_APP.api_route("/api/param/{key}", methods=["GET", "POST"])
async def api_param(key: str, request: Request):
    """No value: fire a trigger / toggle a bool. ?value=… sets numbers and bools."""
    value = request.query_params.get("value")
    if value is None and request.method == "POST":
        try:
            body = await request.json()
            value = body.get("value") if isinstance(body, dict) else None
        except Exception:
            value = None
    slot_id = _slot_of(request)
    if slot_id is None:
        return _error(_NO_SLOT)
    if not lm.is_advanced(_slot_profile(slot_id)):
        return _error("the active profile is not a Studio avatar", 409)
    service = avatar_service_for(slot_id)
    done = service.fire(key) if value is None else service.set_param(key, value)
    if done:
        _announce(request, "param", key, value, slot_id)
    return _ok(param=key) if done else _error("parameter not found")


@_APP.api_route("/api/sequence/{key}", methods=["GET", "POST"])
def api_sequence(key: str, request: Request):
    slot_id = _slot_of(request)
    if slot_id is None:
        return _error(_NO_SLOT)
    if not lm.is_advanced(_slot_profile(slot_id)):
        return _error("the active profile is not a Studio avatar", 409)
    if not avatar_service_for(slot_id).play_sequence(key):
        return _error("sequence not found")
    _announce(request, "sequence", key, slot_id=slot_id)
    return _ok(sequence=key)


@_APP.get("/w/{widget_id}", response_class=HTMLResponse)
def widget_runtime(widget_id: str) -> Response:
    from app.modules.widgets import store

    if store.find(widget_id) is None:
        return Response(status_code=404)
    return HTMLResponse((_PANEL_ASSETS / "widget.html").read_text(encoding="utf-8"))


@_APP.get("/w/{widget_id}/assets/{name}")
def widget_asset_file(widget_id: str, name: str) -> Response:
    from app.modules.widgets import store

    try:
        path = store.asset_path(store.find(widget_id) or widget_id, name)
    except ValueError:
        path = None
    if path is None:
        return Response(status_code=404)
    return FileResponse(path, headers={"Cache-Control": "no-cache"})


@_APP.websocket("/w/{widget_id}/ws")
async def widget_runtime_socket(websocket: WebSocket, widget_id: str) -> None:
    from app.modules.widgets import store
    from app.modules.widgets.runtime import widgets

    widget_id = store.find(widget_id) or widget_id
    try:
        known = store.load(widget_id) is not None
    except ValueError:
        known = False
    if not _socket_allowed(websocket) or not known:
        await websocket.close(code=4403 if known else 4404)
        return
    await websocket.accept()
    loop = asyncio.get_running_loop()
    queue: "asyncio.Queue[Dict[str, Any]]" = asyncio.Queue(maxsize=100)

    def push(message: Dict[str, Any]) -> None:
        loop.call_soon_threadsafe(lambda: queue.full() or queue.put_nowait(message))

    widgets.attach(widget_id, push)
    try:
        while True:
            try:
                message = await asyncio.wait_for(queue.get(), timeout=20)
            except asyncio.TimeoutError:
                message = {"type": "ping"}
            await websocket.send_text(json.dumps(message))
    except Exception:
        pass
    finally:
        widgets.detach(widget_id, push)


@_APP.api_route("/api/widget/{widget_id}", methods=["GET", "POST"])
async def api_widget(widget_id: str, request: Request):
    """Show an alert widget; query or JSON body fields (name, amount, text…) fill its templates."""
    from app.modules.widgets.runtime import widgets

    data: Dict[str, Any] = dict(request.query_params)
    if request.method == "POST":
        try:
            body = await request.json()
            if isinstance(body, dict):
                data.update(body)
        except Exception:
            pass
    try:
        shown = widgets.show(widget_id, data)
    except ValueError:
        shown = False
    return _ok(widget=widget_id) if shown else _error("widget not found or its queue is full")


@_APP.api_route("/api/tts/{command}", methods=["GET", "POST"])
async def api_tts(command: str, request: Request):
    """say?text=…, skip, clear, pause."""
    from app.modules.tts.service import speaker

    if command == "say":
        text = request.query_params.get("text")
        if text is None and request.method == "POST":
            try:
                body = await request.json()
                text = body.get("text") if isinstance(body, dict) else None
            except Exception:
                text = None
        if not text:
            return _error("text is missing", 400)
        return _ok(queued=speaker.say(str(text)[:1000]))
    if command == "skip":
        speaker.skip()
    elif command == "clear":
        speaker.clear()
    elif command == "pause":
        speaker.pause()
    else:
        return _error("unknown command")
    return _ok(**speaker.status())


@_APP.get("/tts", response_class=HTMLResponse)
def tts_page() -> str:
    return _TTS_HTML


@_APP.websocket("/tts/ws")
async def tts_socket(websocket: WebSocket) -> None:
    """The voice for an OBS browser source, when the voice output is set to the browser."""
    from app.modules.tts.service import speaker

    if not _socket_allowed(websocket):
        await websocket.close(code=4403)
        return
    await websocket.accept()
    loop = asyncio.get_running_loop()
    queue: "asyncio.Queue[Dict[str, Any]]" = asyncio.Queue(maxsize=200)

    def push(message: Dict[str, Any]) -> None:
        loop.call_soon_threadsafe(lambda: queue.full() or queue.put_nowait(message))

    speaker.browsers.add(push)
    try:
        while True:
            try:
                message = await asyncio.wait_for(queue.get(), timeout=20)
            except asyncio.TimeoutError:
                message = {"type": "ping"}
            await websocket.send_text(json.dumps(message))
    except _FEED_ERRORS:
        pass
    except Exception:
        pass
    finally:
        speaker.browsers.discard(push)


_TTS_HTML = """<!doctype html>
<html><head><meta charset="utf-8"><title>PNG Streamer voice</title>
<style>html,body{margin:0;background:transparent;font:600 28px Inter,Segoe UI,sans-serif;color:#fff;
text-shadow:0 2px 6px #000}#t{padding:12px;display:none}</style></head>
<body><div id="t"></div><script>
const show = new URLSearchParams(location.search).has("text");
let ctx = null, at = 0;
function play(m) {
  ctx = ctx || new AudioContext();
  const raw = atob(m.pcm), n = raw.length / 2, buf = ctx.createBuffer(1, n, m.rate), ch = buf.getChannelData(0);
  for (let i = 0; i < n; i++) { let v = raw.charCodeAt(2 * i) | (raw.charCodeAt(2 * i + 1) << 8); if (v > 32767) v -= 65536; ch[i] = v / 32768; }
  const src = ctx.createBufferSource(); src.buffer = buf; src.connect(ctx.destination);
  at = Math.max(at, ctx.currentTime); src.start(at); at += buf.duration;
  if (show) { const t = document.getElementById("t"); t.textContent = m.text; t.style.display = "block";
    clearTimeout(t._h); t._h = setTimeout(() => t.style.display = "none", (at - ctx.currentTime) * 1000 + 800); }
}
function connect() {
  const ws = new WebSocket(`ws://${location.host}/tts/ws`);
  ws.onmessage = (e) => { const m = JSON.parse(e.data); if (m.type === "audio") play(m); };
  ws.onclose = () => setTimeout(connect, 2000);
}
connect();
</script></body></html>
"""


@_APP.api_route("/api/event/{name}", methods=["GET", "POST"])
async def api_event(name: str, request: Request):
    """Starts whatever the event canvas does on "API: <name>". Query and JSON body become its data."""
    name = name.strip()
    if not name or len(name) > 64:
        return _error("bad event name", 400)
    data: Dict[str, Any] = {k: v for k, v in request.query_params.items()}
    if request.method == "POST":
        try:
            body = await request.json()
            if isinstance(body, dict):
                data.update(body)
        except Exception:
            pass
    data["name"] = name
    if not bus.publish(make_event("api", "api.event", data=data)):
        return _error("too many events", 429)
    return _ok(event=name)


@_APP.get("/api/state")
def api_state(request: Request):
    slot_id = _slot_of(request)
    if slot_id is None:
        return _error(_NO_SLOT)
    debug = avatar_service_for(slot_id).debug() if lm.is_advanced(_slot_profile(slot_id)) else None
    return _ok(**debug) if debug is not None else _error("the active profile is not a Studio avatar", 409)


@_APP.api_route("/api/profile/{key}", methods=["GET", "POST"])
def api_set_profile(key: str, request: Request):
    slot_id = _slot_of(request)
    if slot_id is None:
        return _error(_NO_SLOT)
    profile = lm.find_image_profile(key)
    if profile is None or not slots.set_profiles(slot_id, image=profile["id"]):
        return _error("profile not found")
    _announce(request, "profile", profile["id"], slot_id=slot_id)
    return _ok(profile=_brief(profile), slot=slot_id)


@_APP.api_route("/api/sound-profile/{key}", methods=["GET", "POST"])
def api_set_sound_profile(key: str, request: Request):
    slot_id = _slot_of(request)
    if slot_id is None:
        return _error(_NO_SLOT)
    text = key.strip()
    profiles = sm.list_sound_profiles()
    profile = next((p for p in profiles if str(p.get("id")) == text), None) or next(
        (p for p in profiles if str(p.get("name", "")).casefold() == text.casefold()), None
    )
    if profile is None:
        return _error("sound profile not found")
    slots.set_profiles(slot_id, sound=profile["id"])
    lm.notify_changed()
    _announce(request, "sound", profile["id"], slot_id=slot_id)
    return _ok(sound_profile=_brief(profile), slot=slot_id)


_WIDGET_HTML = """<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>PNG Streamer</title>
    <style>
      html, body { margin: 0; padding: 0; background: transparent; overflow: hidden; width: 100vw; height: 100vh; }
      #simple { position: absolute; inset: 0; }
      #simple img { position: absolute; opacity: 0; transform-origin: center; }
      #simple img.on { opacity: 1; }
      #canvas { position: absolute; inset: 0; width: 100%; height: 100%; display: none; }
</style>
  </head>
  <body>
    <div id="simple"></div>
    <canvas id="canvas"></canvas>
    <script>
      const simple = document.getElementById("simple");
      const canvas = document.getElementById("canvas");
      const ctx = canvas.getContext("2d");
      const images = new Map();
      let mode = null, current = null, shake = 0, avatar = null;
      let output = { anchor: "bottom", scale: 1, x: 0, y: 0, flip: false };
      const ANCHORS = { center: [0.5, 0.5], bottom: [0.5, 1], "bottom-left": [0, 1], "bottom-right": [1, 1], top: [0.5, 0],
        "top-left": [0, 0], "top-right": [1, 0], left: [0, 0.5], right: [1, 0.5] };

      function place(cw, ch, bw, bh) {
        cw = Math.max(1, cw); ch = Math.max(1, ch);
        const fit = Math.min(bw / cw, bh / ch) * output.scale;
        const w = cw * fit, h = ch * fit, [ax, ay] = ANCHORS[output.anchor] || ANCHORS.bottom;
        return { x: ax * (bw - w) + output.x / 100 * bw, y: ay * (bh - h) + output.y / 100 * bh, w, h };
      }
      function layoutSimple() {
        for (const img of images.values()) {
          if (!img.naturalWidth) { img.onload = layoutSimple; continue; }
          const r = place(img.naturalWidth, img.naturalHeight, window.innerWidth, window.innerHeight);
          Object.assign(img.style, { left: r.x + "px", top: r.y + "px", width: r.w + "px", height: r.h + "px" });
        }
      }
      window.addEventListener("resize", () => { if (mode === "simple") layoutSimple(); });
      let frames = [];
      const noise = (t, a, b) => Math.sin(t * a) * 0.65 + Math.sin(t * b + 1.7) * 0.35;

      function loadImages(list, key) {
        const wanted = new Set(list.map((i) => i[key]));
        for (const [name, img] of images) if (!wanted.has(name)) { img.remove(); images.delete(name); }
        for (const item of list) {
          const name = item[key], url = item.url + "?v=" + (item.v || 0), old = images.get(name);
          if (old && old.dataset.url === url) continue;
          const fresh = new Image();
          fresh.decoding = "sync";
          fresh.dataset.url = url;
          if (!old) {
            images.set(name, fresh);
            fresh.onload = () => { if (mode === "simple") layoutSimple(); };
          } else {
            fresh.onload = () => {
              if (images.get(name) !== old) return;
              if (old.classList.contains("on")) fresh.classList.add("on");
              if (old.parentNode) old.replaceWith(fresh);
              images.set(name, fresh);
              if (mode === "simple") layoutSimple();
            };
          }
          fresh.src = url;
        }
      }

      function attachImages() {
        for (const img of images.values()) if (img.parentNode !== simple) simple.appendChild(img);
      }

      function setMode(next) {
        mode = next;
        simple.style.display = mode === "simple" ? "block" : "none";
        canvas.style.display = mode === "avatar" ? "block" : "none";
      }

      function showSimple(name) {
        if (name === current) return;
        const next = images.get(name), prev = images.get(current);
        if (next) next.classList.add("on");
        if (prev && prev !== next) prev.classList.remove("on");
        current = name;
      }

      function resize() {
        const dpr = window.devicePixelRatio || 1;
        canvas.width = Math.round(canvas.clientWidth * dpr);
        canvas.height = Math.round(canvas.clientHeight * dpr);
      }
      window.addEventListener("resize", resize);

      const tintCache = new Map();
      function tinted(img, tint) {
        const key = img.src + tint.join(",");
        let c = tintCache.get(key);
        if (!c) {
          c = document.createElement("canvas");
          c.width = img.naturalWidth; c.height = img.naturalHeight;
          const g = c.getContext("2d");
          g.drawImage(img, 0, 0);
          g.globalCompositeOperation = "source-atop";
          g.globalAlpha = tint[3];
          g.fillStyle = `rgb(${tint[0]},${tint[1]},${tint[2]})`;
          g.fillRect(0, 0, c.width, c.height);
          if (tintCache.size > 64) tintCache.clear();
          tintCache.set(key, c);
        }
        return c;
      }

      function drawTriangle(img, s0, s1, s2, d0, d1, d2) {

        const den = (s1[0] - s0[0]) * (s2[1] - s0[1]) - (s2[0] - s0[0]) * (s1[1] - s0[1]);
        if (Math.abs(den) < 1e-9) return;
        const a = ((d1[0] - d0[0]) * (s2[1] - s0[1]) - (d2[0] - d0[0]) * (s1[1] - s0[1])) / den;
        const b = ((d1[1] - d0[1]) * (s2[1] - s0[1]) - (d2[1] - d0[1]) * (s1[1] - s0[1])) / den;
        const c = ((d2[0] - d0[0]) * (s1[0] - s0[0]) - (d1[0] - d0[0]) * (s2[0] - s0[0])) / den;
        const d = ((d2[1] - d0[1]) * (s1[0] - s0[0]) - (d1[1] - d0[1]) * (s2[0] - s0[0])) / den;
        const e = d0[0] - a * s0[0] - c * s0[1];
        const f = d0[1] - b * s0[0] - d * s0[1];

        const cx = (d0[0] + d1[0] + d2[0]) / 3, cy = (d0[1] + d1[1] + d2[1]) / 3;
        const grow = (p) => [p[0] + (p[0] - cx) * 0.02, p[1] + (p[1] - cy) * 0.02];
        const [g0, g1, g2] = [grow(d0), grow(d1), grow(d2)];
        ctx.save();
        ctx.beginPath(); ctx.moveTo(g0[0], g0[1]); ctx.lineTo(g1[0], g1[1]); ctx.lineTo(g2[0], g2[1]); ctx.closePath();
        ctx.clip();
        ctx.transform(a, b, c, d, e, f);
        ctx.drawImage(img, 0, 0);
        ctx.restore();
      }

      function drawMesh(img, item) {
        const { src, pts, tris } = item.mesh;
        const at = (list, i) => [list[i * 2], list[i * 2 + 1]];
        for (let k = 0; k + 2 < tris.length; k += 3) {
          const a = tris[k], b = tris[k + 1], c = tris[k + 2];
          drawTriangle(img, at(src, a), at(src, b), at(src, c), at(pts, a), at(pts, b), at(pts, c));
        }
      }

      const BLEND = { normal: "source-over", add: "lighter", multiply: "multiply", screen: "screen" };

      function interpolated(now) {
        if (frames.length < 2) return frames.length ? frames[frames.length - 1].items : [];
        const [a, b] = frames.slice(-2);
        const span = b.t - a.t, k = span > 0 ? Math.min(Math.max((now - b.at) / span, 0), 1) : 1;
        const before = new Map(a.items.map((i) => [i.node + "|" + i.asset, i]));
        return b.items.map((item) => {
          const prev = before.get(item.node + "|" + item.asset);
          if (!prev || k >= 1) return item;

          const m = prev.m.map((v, n) => v + (item.m[n] - v) * k);
          return { ...item, m };
        });
      }

      function drawAvatar(now) {
        if (!avatar) return;
        const { w, h } = avatar.canvas;
        const r = place(w, h, canvas.width, canvas.height);
        const scale = r.w / w;
        let ox = r.x, oy = r.y;
        ctx.setTransform(1, 0, 0, 1, 0, 0);
        ctx.clearRect(0, 0, canvas.width, canvas.height);
        const flip = output.flip ? -1 : 1;
        if (output.flip) ox = r.x + r.w;
        for (const item of interpolated(now)) {
          let img = images.get(item.asset);
          if (!img || !img.complete || !img.naturalWidth) continue;
          if (item.tint) img = tinted(img, item.tint);
          const m = item.m;
          ctx.setTransform(flip * scale * m[0], scale * m[1], flip * scale * m[2], scale * m[3], flip * scale * m[4] + ox, scale * m[5] + oy);
          ctx.globalAlpha = item.o;
          ctx.globalCompositeOperation = BLEND[item.blend] || "source-over";
          if (item.mesh) drawMesh(img, item); else ctx.drawImage(img, 0, 0, item.w, item.h);
        }
        ctx.globalAlpha = 1;
        ctx.globalCompositeOperation = "source-over";
      }

      function tick(ms) {
        if (mode === "simple") {
          const img = images.get(current);
          if (img) {
            if (shake > 0) {
              const t = ms / 1000 * 2.2;
              img.style.transform = `translate(${(noise(t, 12, 23) * shake).toFixed(2)}px, ${(noise(t + 3.1, 15, 27) * shake).toFixed(2)}px)` + (output.flip ? " scaleX(-1)" : "");
            } else img.style.transform = output.flip ? "scaleX(-1)" : "none";
          }
        } else if (mode === "avatar") drawAvatar(performance.now());
        requestAnimationFrame(tick);
      }

      function connect() {
        const slot = Number(location.pathname.split("/")[2]) || 1;
        const ws = new WebSocket(`ws://${location.host}/ws?slot=${slot}`);
        ws.onmessage = (event) => {
          const message = JSON.parse(event.data);
          if (message.output) output = message.output;
          if (message.type === "simple") {
            setMode("simple"); avatar = null; frames = [];
            loadImages(message.images, "name");
            attachImages();
            layoutSimple();
            const name = current; current = null; showSimple(name);
          } else if (message.type === "state") {
            shake = message.shake || 0;
            showSimple(message.image);
          } else if (message.type === "avatar") {
            setMode("avatar"); resize();
            avatar = message; frames = [];
            loadImages(message.assets, "id");
          } else if (message.type === "frame") {
            frames.push({ t: message.t, at: performance.now(), items: message.items });
            if (frames.length > 2) frames.shift();
          }
        };
        ws.onclose = () => setTimeout(connect, 1000);
      }

      resize();
      connect();
      requestAnimationFrame(tick);
</script>
  </body>
</html>"""


_START_TIMEOUT_SECONDS = 5.0
_STOP_TIMEOUT_SECONDS = 3.0


def start_server(host: str, port: int) -> Tuple[bool, str]:
    global _server_thread, _server, _current_port
    with _server_lock:
        if _server_thread and _server_thread.is_alive():
            return False, "already_running"
        config = uvicorn.Config(
            _APP,
            host=host,
            port=port,
            log_level="info",
            log_config=None,
            access_log=False,
            ws="websockets-sansio",
            lifespan="off",
            timeout_graceful_shutdown=1,
        )
        server = uvicorn.Server(config=config)
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()

        deadline = time.monotonic() + _START_TIMEOUT_SECONDS
        while not server.started and thread.is_alive() and time.monotonic() < deadline:
            time.sleep(0.02)
        if not server.started:
            server.should_exit = True
            _LOGGER.error("Server failed to start: host=%s port=%s", host, port)
            return False, "failed"

        _server, _server_thread, _current_port = server, thread, port
        _LOGGER.info("Server started: host=%s port=%s", host, port)
        return True, "started"


def stop_server() -> bool:
    global _server_thread, _server, _current_port
    with _server_lock:
        if _server is None:
            return False
        _server.should_exit = True
        if _server_thread is not None:
            _server_thread.join(_STOP_TIMEOUT_SECONDS)
        _server = None
        _server_thread = None
        _current_port = None
        _LOGGER.info("Server stopped")
        return True


def is_running() -> bool:
    return _server_thread is not None and _server_thread.is_alive()


def current_port() -> Optional[int]:
    return _current_port
