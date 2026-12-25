import socket
import threading
import time
from functools import lru_cache
from ipaddress import ip_address
from typing import FrozenSet, Mapping, Optional
from urllib.parse import urlsplit

from fastapi import Request, WebSocket
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from app.modules import lan, logging_manager as logm
from app.modules.web.core import APP
from app.modules.web.pages import panel_denied

_LOGGER = logm.get_logger(__name__)

LOCAL_NAMES = frozenset({"127.0.0.1", "localhost", "::1"})
PUBLIC_PANEL_FILES = frozenset({"manifest.json", "icon-192.png", "icon-512.png"})
NO_REFERRER = {"Referrer-Policy": "no-referrer"}
_ADDRESS_TTL = 30.0

_cache_lock = threading.Lock()
_cached_addresses: FrozenSet[str] = frozenset()
_cached_at = -_ADDRESS_TTL


def _host_part(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    try:
        return urlsplit("//" + value.strip()).hostname
    except ValueError:
        return None


def _origin_host(origin: str) -> Optional[str]:
    try:
        return urlsplit(origin.strip()).hostname
    except ValueError:
        return None


def _is_address(host: str) -> bool:
    try:
        ip_address(host)
    except ValueError:
        return False
    return True


@lru_cache(maxsize=1)
def _own_hostnames() -> FrozenSet[str]:
    name = socket.gethostname().strip().lower().rstrip(".")
    short = name.split(".")[0]
    return frozenset(item for item in (name, short, short + ".local" if short else "") if item)


def _own_addresses() -> FrozenSet[str]:
    global _cached_addresses, _cached_at
    with _cache_lock:
        if time.monotonic() - _cached_at > _ADDRESS_TTL:
            _cached_addresses = frozenset(lan.addresses())
            _cached_at = time.monotonic()
        return _cached_addresses


def _is_local(host: Optional[str]) -> bool:
    return bool(host) and (host in LOCAL_NAMES or lan.is_local(host))


def host_allowed(host: Optional[str]) -> bool:
    if host is None:
        return False
    host = host.lower().rstrip(".")
    return _is_local(host) or _is_address(host) or host in _own_hostnames()


def origin_allowed(origin: str, host: Optional[str]) -> bool:
    origin_host = _origin_host(origin)
    if not origin_host:
        return False
    origin_host = origin_host.lower().rstrip(".")
    if _is_local(origin_host) or origin_host == (host or "").lower().rstrip("."):
        return True
    return origin_host in _own_hostnames() or origin_host in _own_addresses()


def browser_violation(headers: Mapping[str, str]) -> Optional[str]:
    """Why a request must be refused as coming from another web page, or None.
    Callers that are not browsers (OBS, curl, a Stream Deck) send no Origin and pass."""
    host = _host_part(headers.get("host"))
    if not host_allowed(host):
        return "host"
    origin = headers.get("origin")
    if origin is not None and not origin_allowed(origin, host):
        return "origin"
    if (headers.get("sec-fetch-site") or "").lower() == "cross-site":
        return "cross-site"
    return None


def _public_panel_path(path: str) -> bool:
    if path == "/panel/manifest.json":
        return True
    return path.startswith("/panel/assets/") and path.rsplit("/", 1)[-1] in PUBLIC_PANEL_FILES


@APP.middleware("http")
async def guard(request: Request, call_next):
    """Refuses requests sent by other web pages or through a rebound host name.
    Then requests from this computer pass; other devices need the pairing token,
    which the QR link on /panel turns into a cookie."""
    reason = browser_violation(request.headers)
    if reason:
        _LOGGER.debug("Refused %s %s: %s", request.method, request.url.path, reason)
        return Response(status_code=403)
    host = request.client.host if request.client else None
    if lan.is_local(host):
        return await call_next(request)
    if not lan.enabled():
        return Response(status_code=403)
    path = request.url.path
    if _public_panel_path(path):
        return await call_next(request)
    query_token = request.query_params.get("token")
    if path == "/panel" and query_token and lan.check_token(query_token):
        response = RedirectResponse("/panel", status_code=303, headers=NO_REFERRER)
        response.set_cookie(lan.COOKIE, query_token, max_age=365 * 24 * 3600, httponly=True, samesite="lax")
        return response
    if not lan.check_token(request.cookies.get(lan.COOKIE)):
        return HTMLResponse(panel_denied(), status_code=403, headers=NO_REFERRER)
    return await call_next(request)


def socket_allowed(websocket: WebSocket) -> bool:
    if browser_violation(websocket.headers):
        return False
    host = websocket.client.host if websocket.client else None
    if lan.is_local(host):
        return True
    return lan.enabled() and lan.check_token(websocket.cookies.get(lan.COOKIE))
