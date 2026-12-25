import asyncio
import time
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse

from app.modules import logging_manager as logm, logic_manager as lm, slots
from app.modules.events.bus import bus
from app.modules.events.event import make_event

_LOGGER = logm.get_logger(__name__)

FEED_ERRORS = (WebSocketDisconnect, RuntimeError, OSError, asyncio.TimeoutError)
NO_SLOT = "slot not found"
NOT_STUDIO = "the active profile is not a Studio avatar"


class Feed:
    """An accepted socket the server pushes to. Watches for the client closing
    (reads in the background) and drops clients that stop taking data, e.g. a
    phone that went to sleep without closing the connection."""

    SEND_TIMEOUT = 5.0
    active = 0

    def __init__(self, websocket: WebSocket):
        self.websocket = websocket
        self.last_seen = time.monotonic()
        self._reader = asyncio.ensure_future(self._read())
        Feed.active += 1

    async def _read(self) -> None:
        try:
            while (await self.websocket.receive())["type"] != "websocket.disconnect":
                self.last_seen = time.monotonic()
        except Exception as error:
            _LOGGER.debug("Socket reader stopped: %r", error)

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
        Feed.active -= 1


async def json_body(request: Request) -> Dict[str, Any]:
    """The JSON object of a request body; no body, bad JSON or a non-object give {}."""
    raw = await request.body()
    if not raw:
        return {}
    try:
        body = await request.json()
    except Exception as error:
        _LOGGER.debug("Request body is not JSON: %r", error)
        return {}
    return body if isinstance(body, dict) else {}


def ok(**payload: Any) -> Dict[str, Any]:
    return {"ok": True, **payload}


def error(text: str, status: int = 404) -> JSONResponse:
    return JSONResponse({"ok": False, "error": text}, status_code=status)


def brief(item: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    return {"id": item.get("id"), "name": item.get("name")} if item else None


def slot_of(request: Any) -> Optional[int]:
    """?slot=N of a request; None when it names no slot."""
    raw = request.query_params.get("slot")
    if raw is None:
        return slots.MAIN
    try:
        slot_id = int(raw)
    except ValueError:
        return None
    return slot_id if slots.get(slot_id) is not None else None


def slot_profile(slot_id: int) -> Optional[Dict[str, Any]]:
    return lm.get_active_image_profile() if slot_id == slots.MAIN else slots.image_profile(slot_id)


def file_version(path: Optional[Path]) -> int:
    try:
        return path.stat().st_mtime_ns if path is not None else 0
    except OSError:
        return 0


def announce(request: Request, kind: str, target: Any, value: Any = None, slot_id: int = 1) -> None:
    """Remote presses go on the event bus too, so the event canvas can react to them."""
    from_panel = request.headers.get("x-pngs-source") == "panel"
    data = {"kind": kind, "target": str(target), "slot": slot_id}
    if value is not None:
        data["value"] = value
    bus.publish(make_event("panel" if from_panel else "api", "panel.button" if from_panel else "api.call", data=data))
