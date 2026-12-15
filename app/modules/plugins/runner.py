"""Starts a Python plugin in its own process: PNGStreamer --plugin-host <folder>.

The plugin's folder and its lib/ come first on the import path, and `pngstreamer`
is the SDK (app/modules/plugins/sdk.py). The plugin's stdout belongs to the
protocol, so print() goes to stderr, which the app keeps in the plugin's log."""
import io
import os
import runpy
import sys
from pathlib import Path
from typing import List


def main(argv: List[str]) -> int:
    folder = Path(argv[argv.index("--plugin-host") + 1]).resolve()
    entry = os.environ.get("PNGS_PLUGIN_ENTRY", "main.py")
    from app.modules.plugins import sdk

    sys.modules["pngstreamer"] = sdk
    protocol = sys.stdout
    sys.stdout = sys.stderr
    stdin = io.TextIOWrapper(sys.stdin.buffer, encoding="utf-8")
    sys.stdin = stdin

    original_init = sdk.Plugin.__init__

    def init(self, *args, **kwargs):
        original_init(self, *args, **kwargs)
        self._out = io.TextIOWrapper(protocol.buffer, encoding="utf-8", write_through=True) \
            if hasattr(protocol, "buffer") else protocol

    sdk.Plugin.__init__ = init
    for path in (folder / "lib", folder):
        if path.is_dir():
            sys.path.insert(0, str(path))
    os.chdir(folder)
    runpy.run_path(str(folder / Path(entry).name), run_name="__main__")
    return 0
