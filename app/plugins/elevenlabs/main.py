"""ElevenLabs voices for the chat voice (text goes to api.elevenlabs.io)."""
import io
import json
import urllib.request
import wave

from pngstreamer import Plugin

plugin = Plugin()
API = "https://api.elevenlabs.io/v1"
RATE = 16000


def _call(path: str, body=None) -> bytes:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(API + path, data=data, method="POST" if data else "GET", headers={
        "xi-api-key": plugin.settings.get("key", ""), "Content-Type": "application/json", "Accept": "*/*"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read()


def to_wav(pcm: bytes, rate: int = RATE) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(pcm)
    return buffer.getvalue()


@plugin.voices
def voices():
    if not plugin.settings.get("key"):
        return []
    found = json.loads(_call("/voices").decode("utf-8")).get("voices") or []
    return [{"id": v["voice_id"], "name": v.get("name") or v["voice_id"],
             "language": (v.get("labels") or {}).get("language", "")} for v in found]


@plugin.speak
def speak(text, voice, rate, pitch):
    body = {"text": text, "model_id": plugin.settings.get("model") or "eleven_multilingual_v2",
            "voice_settings": {"stability": 0.5, "similarity_boost": 0.75, "speed": max(0.7, min(1.2, rate))}}
    return to_wav(_call(f"/text-to-speech/{voice}?output_format=pcm_{RATE}", body))


@plugin.on_start
def start(settings):
    plugin.status("running" if settings.get("key") else "error", "" if settings.get("key") else "no API key")


if __name__ == "__main__":
    plugin.run()
