"""OBS Studio through obs-websocket 5: switch scenes, show or hide sources, start and
stop recording or streaming; OBS's own scene and output changes become events."""
import base64
import hashlib
import itertools
import json
import threading

from pngstreamer import Plugin

plugin = Plugin()
plugin.event_type("scene", title={"ru": "OBS: сцена сменилась", "en": "OBS: scene changed"})
plugin.event_type("stream_started", title={"ru": "OBS: стрим начался", "en": "OBS: stream started"})
plugin.event_type("stream_stopped", title={"ru": "OBS: стрим закончился", "en": "OBS: stream stopped"})
plugin.event_type("recording_started", title={"ru": "OBS: запись началась", "en": "OBS: recording started"})

EVENTS_GENERAL, EVENTS_SCENES, EVENTS_OUTPUTS = 1 << 0, 1 << 2, 1 << 6
_socket = None
_lock = threading.Lock()
_ids = itertools.count(1)
_waiting = {}


def auth_string(password: str, salt: str, challenge: str) -> str:
    secret = base64.b64encode(hashlib.sha256((password + salt).encode("utf-8")).digest()).decode("ascii")
    return base64.b64encode(hashlib.sha256((secret + challenge).encode("utf-8")).digest()).decode("ascii")


def request(kind: str, data=None, timeout: float = 5.0):
    sock = _socket
    if sock is None:
        return None
    request_id = str(next(_ids))
    done = threading.Event()
    _waiting[request_id] = {"done": done, "response": None}
    with _lock:
        sock.send(json.dumps({"op": 6, "d": {"requestType": kind, "requestId": request_id, "requestData": data or {}}}))
    done.wait(timeout)
    return _waiting.pop(request_id, {}).get("response")


def _ok(response) -> bool:
    return bool(response and (response.get("requestStatus") or {}).get("result"))


@plugin.action("scene", title={"ru": "OBS: сменить сцену", "en": "OBS: switch scene"},
               props=[{"id": "scene", "type": "text", "default": "", "label": {"ru": "Сцена", "en": "Scene"}}])
def switch_scene(props, event):
    return _ok(request("SetCurrentProgramScene", {"sceneName": props.get("text") or props.get("scene", "")}))


@plugin.action("source", title={"ru": "OBS: показать или скрыть источник", "en": "OBS: show or hide a source"},
               props=[{"id": "scene", "type": "text", "default": "", "label": {"ru": "Сцена", "en": "Scene"}},
                      {"id": "source", "type": "text", "default": "", "label": {"ru": "Источник", "en": "Source"}},
                      {"id": "visible", "type": "choice", "default": "toggle", "choices": ["show", "hide", "toggle"],
                       "label": {"ru": "Сделать", "en": "Make"}}])
def source_visibility(props, event):
    scene, source = props.get("scene", ""), props.get("source", "")
    found = request("GetSceneItemId", {"sceneName": scene, "sourceName": source})
    if not _ok(found):
        return False
    item = found["responseData"]["sceneItemId"]
    wanted = props.get("visible", "toggle")
    if wanted == "toggle":
        state = request("GetSceneItemEnabled", {"sceneName": scene, "sceneItemId": item})
        visible = not (state or {}).get("responseData", {}).get("sceneItemEnabled", False)
    else:
        visible = wanted == "show"
    return _ok(request("SetSceneItemEnabled", {"sceneName": scene, "sceneItemId": item, "sceneItemEnabled": visible}))


@plugin.action("output", title={"ru": "OBS: запись или стрим", "en": "OBS: recording or stream"},
               props=[{"id": "what", "type": "choice", "default": "ToggleRecord",
                       "choices": ["StartRecord", "StopRecord", "ToggleRecord", "StartStream", "StopStream",
                                   "ToggleStream", "SaveReplayBuffer"],
                       "label": {"ru": "Что", "en": "What"}}])
def output(props, event):
    return _ok(request(props.get("what") or "ToggleRecord"))


def _session(settings) -> None:
    global _socket
    from websockets.sync.client import connect

    url = f"ws://{settings.get('host') or '127.0.0.1'}:{int(float(settings.get('port') or 4455))}"
    with connect(url, open_timeout=5, subprotocols=["obswebsocket.json"]) as sock:
        hello = json.loads(sock.recv(timeout=5))
        identify = {"rpcVersion": 1, "eventSubscriptions": EVENTS_GENERAL | EVENTS_SCENES | EVENTS_OUTPUTS}
        auth = (hello.get("d") or {}).get("authentication")
        if auth:
            identify["authentication"] = auth_string(settings.get("password") or "", auth["salt"], auth["challenge"])
        sock.send(json.dumps({"op": 1, "d": identify}))
        identified = json.loads(sock.recv(timeout=5))
        if identified.get("op") != 2:
            raise OSError("OBS did not accept the password")
        _socket = sock
        plugin.status("running", url)
        for raw in sock:
            message = json.loads(raw)
            data = message.get("d") or {}
            if message.get("op") == 7:
                waiter = _waiting.get(data.get("requestId"))
                if waiter is not None:
                    waiter["response"] = data
                    waiter["done"].set()
            elif message.get("op") == 5:
                kind, event = data.get("eventType"), data.get("eventData") or {}
                if kind == "CurrentProgramSceneChanged":
                    plugin.emit("scene", text=event.get("sceneName"), scene=event.get("sceneName"))
                elif kind == "StreamStateChanged" and event.get("outputState") in ("OBS_WEBSOCKET_OUTPUT_STARTED",
                                                                                     "OBS_WEBSOCKET_OUTPUT_STOPPED"):
                    plugin.emit("stream_started" if event["outputState"].endswith("STARTED") else "stream_stopped")
                elif kind == "RecordStateChanged" and event.get("outputState") == "OBS_WEBSOCKET_OUTPUT_STARTED":
                    plugin.emit("recording_started")
    _socket = None


@plugin.on_start
def start(settings):
    delay = 2.0
    while not plugin.stopping.is_set():
        try:
            _session(settings)
            delay = 2.0
        except Exception as error:
            plugin.status("error", str(error))
        if plugin.stopping.wait(delay):
            break
        delay = min(delay * 2, 30.0)


if __name__ == "__main__":
    plugin.run()
