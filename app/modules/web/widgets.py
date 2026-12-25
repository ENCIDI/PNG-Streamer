import asyncio
import base64
import json
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import quote

from fastapi import WebSocket
from fastapi.responses import FileResponse, HTMLResponse, Response

from app import features, paths
from app.modules import logic_manager as lm, slots, storage_manager as sm
from app.modules.output import normalize_output
from app.modules.studio_bridge import service_for as avatar_service_for
from app.modules.web.core import APP, PANEL_ASSETS, load_page
from app.modules.web.guard import socket_allowed
from app.modules.web.helpers import FEED_ERRORS, Feed, file_version, slot_of, slot_profile
from app.modules.widgets import store
from app.modules.widgets.runtime import widgets
from app.studio import project as pj

SIMPLE_FPS = 30
AVATAR_FPS = 60

_TRANSPARENT_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADElEQVR4nGNgAAAAAgAB5SfUoAAAAABJRU5ErkJggg=="
)
_WIDGET_HTML = load_page("avatar.html")


@APP.get("/", response_class=HTMLResponse)
def widget_root() -> str:
    return _WIDGET_HTML


@APP.get("/widget", response_class=HTMLResponse)
def widget_page() -> str:
    return _WIDGET_HTML


@APP.get("/widget/{slot_id}", response_class=HTMLResponse)
def widget_slot_page(slot_id: int) -> Response:
    if slots.get(slot_id) is None:
        return Response(status_code=404)
    return HTMLResponse(_WIDGET_HTML)


def _output(profile: Dict[str, Any]) -> Dict[str, Any]:
    return normalize_output(profile.get("output"))


def _simple_message(profile: Dict[str, Any]) -> Dict[str, Any]:
    images = []
    for name in lm.referenced_images(profile):
        path = lm.resolve_image_path(name)
        if path is not None:
            images.append({"name": name, "url": "/images/" + quote(name, safe=""), "v": file_version(path)})
    return {"type": "simple", "output": _output(profile), "images": images}


def _scene_revision(avatar_id: Optional[str]) -> int:
    if not avatar_id:
        return 0
    return pj.revision(avatar_id)


def _avatar_message(avatar_id: str) -> Optional[Dict[str, Any]]:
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
                "v": file_version(folder / Path(str(a["file"])).name),
            }
            for a in doc["assets"]
        ],
    }


@APP.websocket("/ws")
async def widget_socket(websocket: WebSocket) -> None:
    """Sends what to preload whenever the avatar changes, then frames: the
    current image for simple profiles (30/s) or the Studio render list (60/s)."""
    if not socket_allowed(websocket):
        await websocket.close(code=4403)
        return
    slot_id = slot_of(websocket)
    if slot_id is None:
        await websocket.close(code=4404)
        return
    service = avatar_service_for(slot_id)
    await websocket.accept()
    feed = Feed(websocket)
    last_revision = None
    try:
        while feed.open:
            profile = slot_profile(slot_id) or {}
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
                await feed.wait(1 / AVATAR_FPS)
            else:
                await feed.send({"type": "state", **lm.compute_state(profile=profile, slot=slot_id)})
                await feed.wait(1 / SIMPLE_FPS)
    except FEED_ERRORS:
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


@APP.get("/images/{name:path}")
def widget_asset(name: str) -> Response:
    path = _allowed_image(name)
    if path is None:
        return Response(status_code=404)
    return FileResponse(path, headers={"Cache-Control": "no-cache"})


@APP.get("/avatar/{avatar_id}/assets/{name}")
def avatar_asset(avatar_id: str, name: str) -> Response:
    try:
        if not features.STUDIO:
            return Response(status_code=404)
        folder = pj.assets_dir(avatar_id).resolve()
    except ValueError:
        return Response(status_code=404)
    path = (folder / Path(name).name).resolve()
    if not path.is_file() or path.parent != folder:
        return Response(status_code=404)
    return FileResponse(path, headers={"Cache-Control": "no-cache"})


@APP.get("/image.png")
def widget_image() -> Response:
    path, _ = lm.get_current_image_state()
    if path is None:
        return Response(content=_TRANSPARENT_PNG, media_type="image/png")
    return FileResponse(path)


@APP.get("/state")
def widget_state() -> dict:
    _, shake_level = lm.get_current_image_state()
    return {"shake": shake_level}


@APP.get("/w/{widget_id}", response_class=HTMLResponse)
def widget_runtime(widget_id: str) -> Response:
    if store.find(widget_id) is None:
        return Response(status_code=404)
    return HTMLResponse((PANEL_ASSETS / "widget.html").read_text(encoding="utf-8"))


@APP.get("/w/{widget_id}/assets/{name}")
def widget_asset_file(widget_id: str, name: str) -> Response:
    try:
        path = store.asset_path(store.find(widget_id) or widget_id, name)
    except ValueError:
        path = None
    if path is None:
        return Response(status_code=404)
    return FileResponse(path, headers={"Cache-Control": "no-cache"})


@APP.websocket("/w/{widget_id}/ws")
async def widget_runtime_socket(websocket: WebSocket, widget_id: str) -> None:
    widget_id = store.find(widget_id) or widget_id
    try:
        known = store.load(widget_id) is not None
    except ValueError:
        known = False
    if not socket_allowed(websocket) or not known:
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
