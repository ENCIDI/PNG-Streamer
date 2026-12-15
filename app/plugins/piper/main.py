"""Piper neural voices: the Piper program runs as a separate process (it is GPL-3 and is
never part of the app); voices are downloaded from the rhasspy/piper-voices catalog."""
import os
import subprocess
import tempfile
import urllib.request
from pathlib import Path

from pngstreamer import Plugin

plugin = Plugin()
CATALOG = "https://huggingface.co/rhasspy/piper-voices/resolve/main"


def voice_url(name: str, suffix: str) -> str:
    """ru_RU-ruslan-medium -> .../ru/ru_RU/ruslan/medium/ru_RU-ruslan-medium.onnx"""
    locale, speaker, quality = name.split("-", 2)
    language = locale.split("_")[0]
    return f"{CATALOG}/{language}/{locale}/{speaker}/{quality}/{name}{suffix}"


def voices_dir() -> Path:
    folder = plugin.data_dir / "voices"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def wanted() -> list:
    return [v.strip() for v in str(plugin.settings.get("voices") or "").split(",") if v.strip().count("-") >= 2]


def download(name: str) -> bool:
    for suffix in (".onnx", ".onnx.json", "MODEL_CARD"):
        target = voices_dir() / (name + (suffix if suffix != "MODEL_CARD" else ".MODEL_CARD.txt"))
        if target.exists():
            continue
        url = voice_url(name, suffix) if suffix != "MODEL_CARD" else voice_url(name, "").rsplit("/", 1)[0] + "/MODEL_CARD"
        try:
            with urllib.request.urlopen(url, timeout=120) as response, open(str(target) + ".part", "wb") as out:
                while True:
                    chunk = response.read(1 << 16)
                    if not chunk:
                        break
                    out.write(chunk)
            os.replace(str(target) + ".part", target)
        except Exception as error:
            if suffix != "MODEL_CARD":
                plugin.log("error", f"{name}: {error}")
                return False
    return True


@plugin.voices
def voices():
    found = []
    for model in sorted(voices_dir().glob("*.onnx")):
        name = model.name[:-5]
        found.append({"id": name, "name": name, "language": name.split("-")[0].replace("_", "-")})
    return found


@plugin.speak
def speak(text, voice, rate, pitch):
    executable = str(plugin.settings.get("executable") or "piper")
    model = voices_dir() / f"{voice}.onnx"
    handle, path = tempfile.mkstemp(suffix=".wav")
    os.close(handle)
    try:
        subprocess.run([executable, "--model", str(model), "--output_file", path,
                        "--length_scale", f"{1.0 / max(0.3, rate):.2f}"], input=text.encode("utf-8"),
                       capture_output=True, timeout=60, check=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return Path(path).read_bytes()
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


@plugin.on_start
def start(settings):
    executable = str(settings.get("executable") or "")
    if not executable or not Path(executable).exists():
        plugin.status("error", "set the path to piper")
    missing = [name for name in wanted() if not (voices_dir() / f"{name}.onnx").exists()]
    for name in missing:
        plugin.status("running", f"downloading {name}")
        download(name)
    plugin.status("running" if executable and Path(executable).exists() else "error",
                  f"{len(voices())} voices")


if __name__ == "__main__":
    plugin.run()
