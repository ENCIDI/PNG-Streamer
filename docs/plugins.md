# Writing plugins

A plugin is a small program that PNG Streamer starts as its own child process. It can:

- add **events**. An event becomes a trigger on the event canvas, or it arrives as one of the program's own events (a donation, a follow…);
- add **actions**: they become action nodes on the event canvas;
- add **voices** for the chat voice.

If a plugin crashes or stops answering, the program restarts it after a pause. The pause is 1 s, 2 s, 4 s, and so on, up to one minute. After 5 crashes in 10 minutes it stays off until it is turned on again. The app itself keeps running.

Plugins are listed in **Settings → Plugins**. They come from three places:

| Where | What |
|---|---|
| `app/plugins/` | built into the app |
| `data/plugins/` | installed from a `.pgx` file |
| any folder | **Load from a folder**, for development |

A plugin is a program with the same rights as the app. Install plugins only from sources you trust.

## A plugin folder

```
my-plugin/
  plugin.json
  main.py
  lib/          (optional: libraries your plugin brings along)
```

### plugin.json

```json
{
  "id": "my-plugin",
  "name": {"en": "My plugin", "ru": "Мой плагин"},
  "description": {"en": "What it does."},
  "version": "1.0.0",
  "api": 1,
  "author": "You",
  "homepage": "https://example.com",
  "run": {"python": "main.py"},
  "permissions": ["network:api.example.com"],
  "settings": [
    {"id": "token", "type": "secret", "label": {"en": "Token"}},
    {"id": "room", "type": "text", "label": {"en": "Room"}, "default": "main"},
    {"id": "volume", "type": "number", "default": 50},
    {"id": "loud", "type": "bool", "default": false},
    {"id": "mode", "type": "choice", "choices": ["fast", "slow"], "default": "fast"}
  ]
}
```

- `id`: lowercase letters, digits, `-` and `_`, 2–41 characters. It must be unique.
- `name`, `description` and every `label` are either a string or a map from language code to text. English (`en`) is the fallback.
- `run`: use `{"python": "main.py"}` to run the plugin in the program's own Python (no Python install is needed). Use `{"command": ["program", "arg"]}` for any executable that uses the protocol below.
- `permissions`: plain words shown to the user before a plugin that is not built in is turned on. They are not enforced; they tell the user what the plugin does.
- `settings`: types are `text`, `secret`, `number`, `bool` and `choice`. The program keeps `secret` values in the secret store of the system, never in `settings.json`. On Windows this is DPAPI. On Linux this is the keyring, or a file that only your user can read. The plugin receives all values when it starts, and is restarted when the user saves them.

## A Python plugin

```python
from pngstreamer import Plugin

plugin = Plugin()

plugin.event_type("hit", title={"en": "Something was hit"})
plugin.event_type("tip", standard="donation")


@plugin.action("hello", title={"en": "Say hello"},
               props=[{"id": "text", "type": "text", "default": "hi", "label": {"en": "Text"}}])
def hello(props, event):
    plugin.log("info", props["text"])
    return True


@plugin.on_start
def start(settings):
    while not plugin.stopping.wait(30):
        plugin.emit("tip", user={"name": "Ann"}, amount=5, currency="USD", text="Thanks!")


if __name__ == "__main__":
    plugin.run()
```

- `plugin.event_type(id, title=…, standard="")`: declares an event. With `standard`, the program publishes the event as that program event. The types are `donation`, `follow`, `sub`, `resub`, `gift`, `cheer`, `raid`, `reward`, `chat.message`, `chat.command`, `stream.online`, and `stream.offline`. Every trigger that knows the type reacts to the event. Without it, the event gets its own trigger node, `plugin.<id>.<event>`.
- `plugin.emit(event, user=…, text=…, amount=…, currency=…, **data)`: sends an event. `user` is `{"id", "login", "name", "roles"}`; every field is optional. Extra keyword arguments land in the event's `data`.
- `@plugin.action(id, title=…, props=[…])`: an action node. Props types are `text`, `number`, `bool` and `choice`. The function receives the node's values and the event that started the run, and returns `True` or `False`. It runs in its own thread and has 5 seconds to finish.
- `@plugin.voices` and `@plugin.speak`: voices for the chat voice. `voices()` returns `[{"id", "name", "language"}]`; `speak(text, voice, rate, pitch)` returns the bytes of a WAV file.
- `@plugin.on_start`: runs in its own thread with the settings. Loop on `plugin.stopping` to stop in time.
- `@plugin.on_stop`: runs when the app stops the plugin.
- `plugin.status("running" | "error", detail)`: what Settings shows next to the plugin.
- `plugin.log(level, text)`: a line in the plugin's log. `print()` and errors also go there.
- `plugin.settings` holds the current settings.
- `plugin.data_dir` is the own folder of the plugin in the data of the program. Use it for tokens, downloads, and caches.

The app's Python includes the standard library and `websockets`. Put anything else in `lib/`.

## The protocol

Any program can be a plugin. The program must read and write one JSON object per line, in UTF-8, on stdin and stdout. Anything written to stderr goes to the plugin's log.

The plugin speaks first:

```
→ {"type": "hello", "api": 1}
```

The app then sends the settings:

```
← {"type": "start", "plugin": "my-plugin", "api": 1, "settings": {"token": "…"}}
```

and the plugin says what it offers:

```
→ {"type": "register", "events": [{"id": "hit", "title": {"en": "Hit"}, "standard": ""}],
   "actions": [{"id": "hello", "title": {"en": "Say hello"}, "props": [{"id": "text", "type": "text"}]}],
   "tts": false}
```

After that:

| Direction | Message |
|---|---|
| plugin → app | `{"type": "event", "id": "hit", "user": {…}, "text": "…", "amount": 1, "currency": "USD", "data": {…}}` |
| plugin → app | `{"type": "status", "state": "running" \| "error", "detail": "…"}` |
| plugin → app | `{"type": "log", "level": "info", "text": "…"}` |
| app → plugin | `{"type": "action", "call": 7, "id": "hello", "props": {…}, "event": {…}}` |
| app → plugin | `{"type": "voices", "call": 8}` |
| app → plugin | `{"type": "speak", "call": 9, "text": "…", "voice": "…", "rate": 1.0, "pitch": 1.0}` |
| plugin → app | `{"type": "result", "call": 7, "ok": true, "value": …, "error": "…"}` (WAV bytes from `speak` as base64 in `value`) |
| app → plugin | `{"type": "ping"}`, answered with `{"type": "pong"}` (every 5 s; no answer for 15 s restarts the plugin) |
| app → plugin | `{"type": "stop"}`: exit within 3 seconds |

## Packing

A `.pgx` file is a zip of the plugin folder. The files are at the root of the zip, or they are in one folder in the zip. **Settings → Plugins → Install plugin** unpacks it into `data/plugins/<id>/`, replacing an older version. Paths that would leave that folder are skipped. A new plugin stays off until the user turns it on.

## Built-in plugins

| Plugin | What it adds |
|---|---|
| OBS Studio | switch scenes, show or hide sources, start and stop recording or streaming; scene and output changes as events (obs-websocket 5) |
| StreamElements | tips as donations (Astro WebSocket, JWT token) |
| Streamlabs | donations (Socket API token) |
| HTTP request | an action that calls an address on a list of allowed hosts |
| ElevenLabs voices | cloud voices for the chat voice (API key; message texts are sent to ElevenLabs) |
| Piper neural voices | optional: your own voices through the separate Piper program (the app already has built-in neural voices on the Speech tab) |
