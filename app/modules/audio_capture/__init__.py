"""Capturing what the computer plays: the whole output of a device, or one program.

Windows: WASAPI loopback and the process loopback API (Windows 10 2004+).
Linux: PipeWire / PulseAudio monitors and stream nodes, read through pw-record or parec.
A capture calls feed(block) with float32 samples and has stop() and a `waiting` flag
(the chosen program is not running yet)."""
import sys
from typing import Any, Callable, Dict, List

Feed = Callable[[Any], None]

if sys.platform == "win32":
    from app.modules.audio_capture import windows as _backend
elif sys.platform.startswith("linux"):
    from app.modules.audio_capture import linux as _backend
else:
    _backend = None


def supported() -> Dict[str, bool]:
    if _backend is None:
        return {"system": False, "app": False}
    return _backend.supported()


def list_outputs() -> List[Dict[str, str]]:
    """Playback devices whose sound can be captured: [{"id", "name"}]."""
    return _backend.list_outputs() if _backend is not None else []


def list_apps() -> List[Dict[str, Any]]:
    """Programs playing sound right now: [{"app", "name"}]; "app" is what a profile stores."""
    return _backend.list_apps() if _backend is not None else []


def open_system(target: str, feed: Feed):
    if _backend is None:
        raise OSError("capturing the system sound is not supported here")
    return _backend.SystemCapture(target, feed)


def open_app(target: str, feed: Feed):
    if _backend is None:
        raise OSError("capturing a program is not supported here")
    if not target:
        raise OSError("no program chosen")
    return _backend.AppCapture(target, feed)
