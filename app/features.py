"""Optional parts of the app.

The Studio (app/studio, app/ui/studio and the modules that only serve it) ships with
the app. Everything that needs it checks STUDIO, so the rest of the app also runs
without it: set PNGSTREAMER_STUDIO=0 to hide it (the tests run both ways).
"""
import importlib.util
import os


def _studio_present() -> bool:
    try:
        return importlib.util.find_spec("app.studio.engine_marker") is not None
    except ImportError:
        return False


STUDIO = os.environ.get("PNGSTREAMER_STUDIO", "1") != "0" and _studio_present()
