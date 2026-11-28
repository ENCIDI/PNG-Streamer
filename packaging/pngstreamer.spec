# PyInstaller spec: one-folder build (Qt stays in separate, replaceable
# libraries as required by the LGPL). Run from the repository root:
#   pyinstaller --noconfirm packaging/pngstreamer.spec
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).parent
# collect_submodules("app.…") imports the package before Analysis sets pathex. Run as
# "python -m PyInstaller" the repository is already on sys.path; run as "pyinstaller"
# (CI) it is not, and the Studio would silently be left out of the build.
sys.path.insert(0, str(ROOT))

datas = [
    (str(ROOT / "app" / "assets"), "app/assets"),
    (str(ROOT / "app" / "defaults"), "app/defaults"),
    (str(ROOT / "app" / "studio" / "locales"), "app/studio/locales"),
    (str(ROOT / "licenses"), "licenses"),
    (str(ROOT / "LICENSE"), "licenses"),
]

binaries = []
if sys.platform.startswith("linux"):
    # sounddevice wheels do not ship PortAudio on Linux; bundle the build host's copy.
    for candidate in ("/usr/lib/x86_64-linux-gnu/libportaudio.so.2", "/usr/lib64/libportaudio.so.2"):
        if Path(candidate).exists():
            binaries.append((candidate, "."))
            break
    else:
        raise SystemExit("libportaudio.so.2 not found, install libportaudio2")

# Qt modules the app never imports. Some of them are GPL-only, and all of
# them only add size.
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

# The Studio is imported only when it is used (see app/features.py): list all of it,
# and stop here rather than build an app without it.
studio_modules = collect_submodules("app.studio") + collect_submodules("app.ui.studio") + ["app.ui.i18n_studio"]
if "app.studio.engine_marker" not in studio_modules or "app.ui.studio.window" not in studio_modules:
    raise SystemExit("The Studio modules were not found: run from the repository root")

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    # The Studio is imported only when it is used (see app/features.py): list all of it.
    hiddenimports=collect_submodules("uvicorn") + collect_submodules("websockets")
    + studio_modules,
    excludes=excludes,
    noarchive=False,
)
# The software OpenGL fallback is not used by a widgets app; of Qt's own translations only
# qtbase (colour/file dialogs, standard buttons) is needed.
a.binaries = [entry for entry in a.binaries if "opengl32sw" not in entry[0]]
# alsa-lib must come from the user's system: a bundled copy looks for its plugins
# (pipewire, pulse) at the build distro's paths and then cannot see PipeWire or
# PulseAudio devices on other distributions.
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
