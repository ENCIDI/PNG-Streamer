import os
import sys
from pathlib import Path


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def _app_root() -> Path:
    if is_frozen():
        appimage = os.environ.get("APPIMAGE")
        if appimage:
            return Path(appimage).resolve().parent
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


APP_ROOT = _app_root()

RESOURCES_DIR = Path(getattr(sys, "_MEIPASS", APP_ROOT)) / "app"
DEFAULTS_DIR = RESOURCES_DIR / "defaults"



def data_root(root: Path = APP_ROOT, frozen: bool = is_frozen()) -> Path:
    """Where the data lives: PNGSTREAMER_DATA if set; for a build run from a source checkout's dist folder, the
    checkout's own data folder, so rebuilding never wipes the settings; otherwise next to the program."""
    chosen = os.environ.get("PNGSTREAMER_DATA")
    if chosen:
        return Path(chosen).expanduser().resolve()
    checkout = root.parent.parent
    if frozen and root.parent.name == "dist" and (checkout / "main.py").is_file() and (checkout / "app").is_dir():
        return checkout / "data"
    return root / "data"


DATA_DIR = data_root()
IMAGES_DIR = DATA_DIR / "images"
LOGS_DIR = DATA_DIR / "logs"
BACKUPS_DIR = DATA_DIR / "backups"

LEGACY_STORAGE_DIR = APP_ROOT / "app" / "storage"
LEGACY_IMAGES_DIR = APP_ROOT / "images"
