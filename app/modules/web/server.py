import threading
import time
from typing import Optional, Tuple

import uvicorn

from app.modules import lan, logging_manager as logm
from app.modules.web.core import APP

_LOGGER = logm.get_logger(__name__)

_server_lock = threading.Lock()
_server_thread: Optional[threading.Thread] = None
_server: Optional[uvicorn.Server] = None
_current_port: Optional[int] = None

_START_TIMEOUT_SECONDS = 5.0
_STOP_TIMEOUT_SECONDS = 3.0


def start_server(host: str, port: int) -> Tuple[bool, str]:
    global _server_thread, _server, _current_port
    with _server_lock:
        if _server_thread and _server_thread.is_alive():
            return False, "already_running"
        lan.ensure_token()
        config = uvicorn.Config(
            APP,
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
