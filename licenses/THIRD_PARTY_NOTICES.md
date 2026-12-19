# Third-party software

PNG Streamer itself is distributed under the GNU General Public License, version 3 (see `LICENSE`).
Binary builds bundle the following components.

| Component | License | Source |
|---|---|---|
| Qt 6 (QtCore, QtGui, QtWidgets, QtNetwork, QtDBus, QtSvg and platform plugins) | LGPL-3.0 (`LGPL-3.0.txt`, `GPL-3.0.txt`) | https://download.qt.io/official_releases/qt/ |
| PySide6 / Shiboken6 | LGPL-3.0 | https://code.qt.io/cgit/pyside/pyside-setup.git/ |
| Inter font | SIL Open Font License 1.1 (`app/assets/fonts/OFL.txt`) | https://github.com/rsms/inter |
| Python | PSF License | https://www.python.org/ |
| NumPy | BSD-3-Clause | https://github.com/numpy/numpy |
| python-sounddevice | MIT | https://github.com/spatialaudio/python-sounddevice |
| PortAudio | MIT | https://github.com/PortAudio/portaudio |
| FastAPI | MIT | https://github.com/fastapi/fastapi |
| Starlette | BSD-3-Clause | https://github.com/encode/starlette |
| Pydantic | MIT | https://github.com/pydantic/pydantic |
| Uvicorn | BSD-3-Clause | https://github.com/encode/uvicorn |
| AnyIO | MIT | https://github.com/agronholm/anyio |
| h11 | MIT | https://github.com/python-hyper/h11 |
| CFFI | MIT-0 | https://github.com/python-cffi/cffi |
| comtypes (Windows) | MIT | https://github.com/enthought/comtypes |
| pycaw (Windows) | MIT | https://github.com/AndreMiras/pycaw |
| psutil (Windows) | BSD-3-Clause | https://github.com/giampaolo/psutil |
| PyWinRT (Windows) | MIT | https://github.com/pywinrt/pywinrt |
| sherpa-onnx | Apache-2.0 (the wheel also contains eSpeak NG, GPL-3.0) | https://github.com/k2-fsa/sherpa-onnx |
| eSpeak NG | GPL-3.0 (`GPL-3.0.txt`) | https://github.com/espeak-ng/espeak-ng |
| ONNX Runtime | MIT | https://github.com/microsoft/onnxruntime |

## Qt under the LGPL

Qt and PySide6 are used unmodified and are linked dynamically: the Qt libraries
are shipped as separate files next to the program (`Qt6*.dll` on Windows,
`libQt6*.so*` inside the AppImage, which can be unpacked with
`--appimage-extract`). You may replace them with your own compatible build of
the same Qt/PySide6 version. The exact versions are shown in
Settings → About. The corresponding source code is available from the links
above; on request we will also provide it ourselves.

## Voices

Neural voices are not part of the program: the user downloads them from the
`tts-models` release of https://github.com/k2-fsa/sherpa-onnx (Piper voices,
hash-checked). Each voice keeps its own license, shown next to it on the Speech
tab and in its `MODEL_CARD` file. Some voices are for non-commercial or
research use only.
