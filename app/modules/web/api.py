import asyncio
import json
from typing import Any, Dict

from fastapi import Request, WebSocket
from fastapi.responses import HTMLResponse

from app.modules import logic_manager as lm, slots, storage_manager as sm
from app.modules.events.bus import bus
from app.modules.events.event import make_event
from app.modules.studio_bridge import service as avatar_service, service_for as avatar_service_for
from app.modules.tts.service import speaker
from app.modules.web.core import APP, load_page
from app.modules.web.guard import socket_allowed
from app.modules.web.helpers import NO_SLOT, NOT_STUDIO, announce, brief, error, json_body, ok, slot_of, slot_profile
from app.modules.widgets.runtime import widgets
from app.version import __version__

_TTS_HTML = load_page("tts.html")
_METHODS = ["GET", "POST"]


@APP.get("/health")
def health() -> dict:
    return {"status": "ok"}


@APP.get("/api/status")
def api_status(request: Request):
    slot_id = slot_of(request)
    if slot_id is None:
        return error(NO_SLOT)
    profile = slot_profile(slot_id)
    state = lm.compute_state(profile=profile, slot=slot_id)
    sound = lm.get_active_sound_profile() if slot_id == slots.MAIN else slots.sound_profile(slot_id)
    return ok(
        version=__version__,
        slot=slot_id,
        profile={**brief(profile), "mode": profile.get("mode")} if profile else None,
        sound_profile=brief(sound),
        volume=state["volume"],
        avatar=avatar_service_for(slot_id).debug(),
        slots=[{"id": s["id"], "name": s["name"], "enabled": s["enabled"], "image_profile": s["image-profile"],
                "sound_profile": s["sound-profile"]} for s in slots.list_slots()],
    )


@APP.get("/api/profiles")
def api_profiles() -> dict:
    return ok(
        profiles=[{**brief(p), "mode": p.get("mode")} for p in sm.list_profiles()],
        sound_profiles=[brief(p) for p in sm.list_sound_profiles()],
        params=[
            {"id": p["id"], "name": p["name"], "type": p["type"], "value": p.get("value")}
            for p in avatar_service.params()
        ],
    )


@APP.api_route("/api/param/{key}", methods=_METHODS)
async def api_param(key: str, request: Request):
    """No value: fire a trigger / toggle a bool. ?value=… sets numbers and bools."""
    value = request.query_params.get("value")
    if value is None and request.method == "POST":
        value = (await json_body(request)).get("value")
    slot_id = slot_of(request)
    if slot_id is None:
        return error(NO_SLOT)
    if not lm.is_advanced(slot_profile(slot_id)):
        return error(NOT_STUDIO, 409)
    service = avatar_service_for(slot_id)
    done = service.fire(key) if value is None else service.set_param(key, value)
    if done:
        announce(request, "param", key, value, slot_id)
    return ok(param=key) if done else error("parameter not found")


@APP.api_route("/api/sequence/{key}", methods=_METHODS)
def api_sequence(key: str, request: Request):
    slot_id = slot_of(request)
    if slot_id is None:
        return error(NO_SLOT)
    if not lm.is_advanced(slot_profile(slot_id)):
        return error(NOT_STUDIO, 409)
    if not avatar_service_for(slot_id).play_sequence(key):
        return error("sequence not found")
    announce(request, "sequence", key, slot_id=slot_id)
    return ok(sequence=key)


@APP.api_route("/api/widget/{widget_id}", methods=_METHODS)
async def api_widget(widget_id: str, request: Request):
    """Show an alert widget; query or JSON body fields (name, amount, text…) fill its templates."""
    data: Dict[str, Any] = dict(request.query_params)
    if request.method == "POST":
        data.update(await json_body(request))
    try:
        shown = widgets.show(widget_id, data)
    except ValueError:
        shown = False
    return ok(widget=widget_id) if shown else error("widget not found or its queue is full")


@APP.api_route("/api/tts/{command}", methods=_METHODS)
async def api_tts(command: str, request: Request):
    """say?text=…, skip, clear, pause."""
    if command == "say":
        text = request.query_params.get("text")
        if text is None and request.method == "POST":
            text = (await json_body(request)).get("text")
        if not text:
            return error("text is missing", 400)
        return ok(queued=speaker.say(str(text)[:1000]))
    if command == "skip":
        speaker.skip()
    elif command == "clear":
        speaker.clear()
    elif command == "pause":
        speaker.pause()
    else:
        return error("unknown command")
    return ok(**speaker.status())


@APP.get("/tts", response_class=HTMLResponse)
def tts_page() -> str:
    return _TTS_HTML


@APP.websocket("/tts/ws")
async def tts_socket(websocket: WebSocket) -> None:
    """The voice for an OBS browser source, when the voice output is set to the browser."""
    if not socket_allowed(websocket):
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
    except Exception:
        pass
    finally:
        speaker.browsers.discard(push)


@APP.api_route("/api/event/{name}", methods=_METHODS)
async def api_event(name: str, request: Request):
    """Starts whatever the event canvas does on "API: <name>". Query and JSON body become its data."""
    name = name.strip()
    if not name or len(name) > 64:
        return error("bad event name", 400)
    data: Dict[str, Any] = dict(request.query_params.items())
    if request.method == "POST":
        data.update(await json_body(request))
    data["name"] = name
    if not bus.publish(make_event("api", "api.event", data=data)):
        return error("too many events", 429)
    return ok(event=name)


@APP.get("/api/state")
def api_state(request: Request):
    slot_id = slot_of(request)
    if slot_id is None:
        return error(NO_SLOT)
    debug = avatar_service_for(slot_id).debug() if lm.is_advanced(slot_profile(slot_id)) else None
    return ok(**debug) if debug is not None else error(NOT_STUDIO, 409)


@APP.api_route("/api/profile/{key}", methods=_METHODS)
def api_set_profile(key: str, request: Request):
    slot_id = slot_of(request)
    if slot_id is None:
        return error(NO_SLOT)
    profile = lm.find_image_profile(key)
    if profile is None or not slots.set_profiles(slot_id, image=profile["id"]):
        return error("profile not found")
    announce(request, "profile", profile["id"], slot_id=slot_id)
    return ok(profile=brief(profile), slot=slot_id)


@APP.api_route("/api/sound-profile/{key}", methods=_METHODS)
def api_set_sound_profile(key: str, request: Request):
    slot_id = slot_of(request)
    if slot_id is None:
        return error(NO_SLOT)
    text = key.strip()
    profiles = sm.list_sound_profiles()
    profile = next((p for p in profiles if str(p.get("id")) == text), None) or next(
        (p for p in profiles if str(p.get("name", "")).casefold() == text.casefold()), None
    )
    if profile is None:
        return error("sound profile not found")
    slots.set_profiles(slot_id, sound=profile["id"])
    lm.notify_changed()
    announce(request, "sound", profile["id"], slot_id=slot_id)
    return ok(sound_profile=brief(profile), slot=slot_id)
