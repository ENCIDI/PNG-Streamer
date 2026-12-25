from fastapi import FastAPI

from app import paths

APP = FastAPI()

PANEL_ASSETS = paths.RESOURCES_DIR / "assets" / "panel"
FONTS_DIR = paths.RESOURCES_DIR / "assets" / "fonts"


def load_page(name: str) -> str:
    return (PANEL_ASSETS / name).read_text(encoding="utf-8")
