import faulthandler
import logging
import sys
import threading
from logging.handlers import RotatingFileHandler

from app import paths

_CONFIGURED = False


def init_logging(level: int = logging.INFO) -> None:
    global _CONFIGURED
    if _CONFIGURED:
        return
    paths.LOGS_DIR.mkdir(parents=True, exist_ok=True)
    root_logger = logging.getLogger()
    root_logger.setLevel(level)

    formatter = logging.Formatter("%(asctime)s %(levelname)s %(name)s - %(message)s")
    file_handler = RotatingFileHandler(
        paths.LOGS_DIR / "app.log",
        maxBytes=1_000_000,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    root_logger.addHandler(file_handler)

    if sys.stdout is not None:
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setFormatter(formatter)
        root_logger.addHandler(console_handler)

    _CONFIGURED = True
    _install_crash_capture()


_FAULT_FILE = None


def _install_crash_capture() -> None:
    """A native crash (access violation inside Qt) leaves the Python stack of every thread in logs/fault.log;
    an exception that escapes a thread or a slot is logged with its traceback instead of disappearing."""
    global _FAULT_FILE
    try:
        _FAULT_FILE = open(paths.LOGS_DIR / "fault.log", "a", encoding="utf-8")
        faulthandler.enable(file=_FAULT_FILE, all_threads=True)
    except (OSError, ValueError, RuntimeError):
        _FAULT_FILE = None
    log = logging.getLogger("app.crash")

    def hook(kind, value, trace):
        log.critical("Unhandled exception", exc_info=(kind, value, trace))

    def thread_hook(args):
        if args.exc_type is SystemExit:
            return
        log.critical("Unhandled exception in thread %s", args.thread.name if args.thread else "?",
                     exc_info=(args.exc_type, args.exc_value, args.exc_traceback))

    sys.excepthook = hook
    threading.excepthook = thread_hook


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
