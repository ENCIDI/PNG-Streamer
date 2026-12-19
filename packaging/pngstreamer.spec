import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = Path(SPECPATH).parent
sys.path.insert(0, str(ROOT))

datas = [
    (str(ROOT / "app" / "assets"), "app/assets"),
    (str(ROOT / "app" / "defaults"), "app/defaults"),
    (str(ROOT / "app" / "studio" / "locales"), "app/studio/locales"),
    (str(ROOT / "app" / "plugins"), "app/plugins"),
    (str(ROOT / "licenses"), "licenses"),
    (str(ROOT / "LICENSE"), "licenses"),
]

binaries = []
if sys.platform.startswith("linux"):
    for candidate in ("/usr/lib/x86_64-linux-gnu/libportaudio.so.2", "/usr/lib64/libportaudio.so.2"):
        if Path(candidate).exists():
            binaries.append((candidate, "."))
            break
    else:
        raise SystemExit("libportaudio.so.2 not found, install libportaudio2")

sherpa_datas, sherpa_binaries, sherpa_hidden = collect_all("sherpa_onnx")
datas += sherpa_datas
binaries += sherpa_binaries

excludes = [
    "tkinter",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtQuickControls2",
    "PySide6.QtQuickTest",
    "PySide6.QtOpenGL",
    "PySide6.QtOpenGLWidgets",
    "PySide6.QtPdf",
    "PySide6.QtSql",
    "PySide6.QtTest",
    "PySide6.QtXml",
    "PySide6.QtDesigner",
    "PySide6.QtHelp",
    "PySide6.QtUiTools",
    "PySide6.QtConcurrent",
    "PySide6.QtPrintSupport",
    "PySide6.QtSvgWidgets",
    "PySide6.QtLabsStyleKit",
]

PLUGIN_STDLIB = ["http.server", "http.client", "webbrowser", "wave", "hashlib", "hmac", "base64", "runpy", "csv",
                 "uuid", "zipfile", "urllib.request", "urllib.parse", "xml.etree.ElementTree", "secrets"]
studio_modules = collect_submodules("app.studio") + collect_submodules("app.ui.studio") + ["app.ui.i18n_studio"]
if "app.studio.engine_marker" not in studio_modules or "app.ui.studio.window" not in studio_modules:
    raise SystemExit("The Studio modules were not found: run from the repository root")

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=collect_submodules("uvicorn") + collect_submodules("websockets")
    + studio_modules + collect_submodules("app.modules.plugins") + PLUGIN_STDLIB + sherpa_hidden,
    excludes=excludes,
    noarchive=False,
)
a.binaries = [entry for entry in a.binaries if "opengl32sw" not in entry[0]]
a.binaries = [entry for entry in a.binaries if not Path(entry[0]).name.startswith("libasound.so")]
a.datas = [entry for entry in a.datas if "PySide6/translations" not in entry[0].replace("\\", "/")
           or Path(entry[0]).name.startswith("qtbase_")]

pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="PNGStreamer",
    console=False,
    icon=str(ROOT / "app" / "assets" / "icon.ico"),
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="PNGStreamer", upx=False)
