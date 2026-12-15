"""WASAPI loopback (a playback device) and process loopback (one program and its children)."""
import ctypes
import os
import sys
import threading
import time
from ctypes import POINTER, byref, c_int, c_uint32, c_uint64, c_void_p, wintypes
from typing import Any, Callable, Dict, List, Optional

import numpy

from app.modules import logging_manager as logm

_LOGGER = logm.get_logger(__name__)

try:
    import comtypes
    from comtypes import COMMETHOD, GUID, HRESULT, IUnknown
    from pycaw.api.mmdeviceapi import IMMDeviceEnumerator
    from pycaw.constants import CLSID_MMDeviceEnumerator
    from pycaw.utils import AudioUtilities
except Exception:
    comtypes = None
    _LOGGER.exception("Windows audio capture is unavailable")

_LOOPBACK = 0x00020000
_SILENT = 0x2
_BUFFER = 2_000_000
_RENDER, _ACTIVE = 0, 1
_PROCESS_LOOPBACK_BUILD = 19041
_RATE, _CHANNELS = 48000, 2


def _windows_build() -> int:
    try:
        return sys.getwindowsversion().build
    except Exception:
        return 0


def supported() -> Dict[str, bool]:
    ready = comtypes is not None
    return {"system": ready, "app": ready and _windows_build() >= _PROCESS_LOOPBACK_BUILD}


if comtypes is not None:
    class WAVEFORMATEX(ctypes.Structure):
        _fields_ = [("wFormatTag", wintypes.WORD), ("nChannels", wintypes.WORD), ("nSamplesPerSec", wintypes.DWORD),
                    ("nAvgBytesPerSec", wintypes.DWORD), ("nBlockAlign", wintypes.WORD),
                    ("wBitsPerSample", wintypes.WORD), ("cbSize", wintypes.WORD)]

    class IAudioCaptureClient(IUnknown):
        _iid_ = GUID("{C8ADBD64-E71E-48a0-A4DE-185C395CD317}")
        _methods_ = [
            COMMETHOD([], HRESULT, "GetBuffer", (["out"], POINTER(c_void_p), "data"),
                      (["out"], POINTER(c_uint32), "frames"), (["out"], POINTER(wintypes.DWORD), "flags"),
                      (["out"], POINTER(c_uint64), "position"), (["out"], POINTER(c_uint64), "counter")),
            COMMETHOD([], HRESULT, "ReleaseBuffer", (["in"], c_uint32, "frames")),
            COMMETHOD([], HRESULT, "GetNextPacketSize", (["out"], POINTER(c_uint32), "frames")),
        ]

    class IAudioClient(IUnknown):
        _iid_ = GUID("{1CB9AD4C-DBFA-4c32-B178-C2F568A703B2}")
        _methods_ = [
            COMMETHOD([], HRESULT, "Initialize", (["in"], c_int, "mode"), (["in"], wintypes.DWORD, "flags"),
                      (["in"], ctypes.c_longlong, "buffer"), (["in"], ctypes.c_longlong, "period"),
                      (["in"], c_void_p, "format"), (["in"], c_void_p, "session")),
            COMMETHOD([], HRESULT, "GetBufferSize", (["out"], POINTER(c_uint32), "frames")),
            COMMETHOD([], HRESULT, "GetStreamLatency", (["out"], POINTER(ctypes.c_longlong), "latency")),
            COMMETHOD([], HRESULT, "GetCurrentPadding", (["out"], POINTER(c_uint32), "padding")),
            COMMETHOD([], HRESULT, "IsFormatSupported", (["in"], c_int, "mode"), (["in"], c_void_p, "format"),
                      (["out"], POINTER(c_void_p), "closest")),
            COMMETHOD([], HRESULT, "GetMixFormat", (["out"], POINTER(c_void_p), "format")),
            COMMETHOD([], HRESULT, "GetDevicePeriod", (["out"], POINTER(ctypes.c_longlong), "default"),
                      (["out"], POINTER(ctypes.c_longlong), "minimum")),
            COMMETHOD([], HRESULT, "Start"),
            COMMETHOD([], HRESULT, "Stop"),
            COMMETHOD([], HRESULT, "Reset"),
            COMMETHOD([], HRESULT, "SetEventHandle", (["in"], wintypes.HANDLE, "event")),
            COMMETHOD([], HRESULT, "GetService", (["in"], POINTER(GUID), "iid"),
                      (["out"], POINTER(POINTER(IUnknown)), "service")),
        ]

    class IActivateAudioInterfaceAsyncOperation(IUnknown):
        _iid_ = GUID("{72A22D78-CDE4-431D-B8CC-843A71199B6D}")
        _methods_ = [
            COMMETHOD([], HRESULT, "GetActivateResult", (["out"], POINTER(HRESULT), "result"),
                      (["out"], POINTER(POINTER(IUnknown)), "interface")),
        ]

    class IActivateAudioInterfaceCompletionHandler(IUnknown):
        _iid_ = GUID("{41D949AB-9862-444A-80F6-C261334DA5EB}")
        _methods_ = [COMMETHOD([], HRESULT, "ActivateCompleted",
                               (["in"], POINTER(IActivateAudioInterfaceAsyncOperation), "operation"))]

    class IAgileObject(IUnknown):
        _iid_ = GUID("{94ea2b94-e9cc-49e0-c0ff-ee64ca8f5b90}")
        _methods_ = []

    class _Completed(comtypes.COMObject):
        _com_interfaces_ = [IActivateAudioInterfaceCompletionHandler, IAgileObject]

        def __init__(self) -> None:
            super().__init__()
            self.done = threading.Event()

        def IActivateAudioInterfaceCompletionHandler_ActivateCompleted(self, this, operation):
            self.done.set()
            return 0

    class _ProcessLoopback(ctypes.Structure):
        _fields_ = [("TargetProcessId", wintypes.DWORD), ("ProcessLoopbackMode", c_int)]

    class _ActivationParams(ctypes.Structure):
        _fields_ = [("ActivationType", c_int), ("ProcessLoopbackParams", _ProcessLoopback)]

    class _Blob(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.ULONG), ("pBlobData", c_void_p)]

    class _PropVariant(ctypes.Structure):
        _fields_ = [("vt", wintypes.USHORT), ("r1", wintypes.WORD), ("r2", wintypes.WORD), ("r3", wintypes.WORD),
                    ("blob", _Blob)]


def _render_devices():
    enumerator = comtypes.CoCreateInstance(CLSID_MMDeviceEnumerator, IMMDeviceEnumerator,
                                           comtypes.CLSCTX_INPROC_SERVER)
    collection = enumerator.EnumAudioEndpoints(_RENDER, _ACTIVE)
    found = []
    for index in range(collection.GetCount()):
        device = collection.Item(index)
        try:
            found.append((device, AudioUtilities.CreateDevice(device)))
        except Exception:
            continue
    return enumerator, found


def list_outputs() -> List[Dict[str, str]]:
    if comtypes is None:
        return []
    try:
        _, devices = _render_devices()
        return [{"id": info.id, "name": info.FriendlyName} for _, info in devices]
    except Exception:
        _LOGGER.exception("Listing playback devices failed")
        return []


def list_apps() -> List[Dict[str, Any]]:
    if comtypes is None:
        return []
    seen: Dict[str, Dict[str, Any]] = {}
    try:
        for session in AudioUtilities.GetAllSessions():
            process = session.Process
            if process is None or session.ProcessId in (0, os.getpid()):
                continue
            try:
                exe = process.name()
            except Exception:
                continue
            seen.setdefault(exe.casefold(), {"app": exe, "name": os.path.splitext(exe)[0]})
    except Exception:
        _LOGGER.exception("Listing programs with sound failed")
    return sorted(seen.values(), key=lambda a: a["name"].casefold())


def _root_process(exe: str) -> Optional[int]:
    """The topmost running process with this file name (Discord, browsers: the parent of the rest)."""
    import psutil

    wanted = exe.casefold()
    matches = {}
    for process in psutil.process_iter(["pid", "ppid", "name", "create_time"]):
        info = process.info
        if (info.get("name") or "").casefold() == wanted:
            matches[info["pid"]] = info
    roots = [info for info in matches.values() if info.get("ppid") not in matches]
    if not roots:
        return None
    return min(roots, key=lambda info: info.get("create_time") or 0)["pid"]


def _alive(pid: int) -> bool:
    import psutil

    return psutil.pid_exists(pid)


class _Capture:
    """Reads one IAudioClient on its own thread and feeds float32 blocks."""

    def __init__(self, feed: Callable[[Any], None], name: str) -> None:
        self._feed = feed
        self._stop = threading.Event()
        self.waiting = False
        self.error: Optional[str] = None
        self._thread = threading.Thread(target=self._run, name=name, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(2.0)

    def _run(self) -> None:
        comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
        try:
            while not self._stop.is_set():
                try:
                    self._session()
                except Exception as error:
                    if self._stop.is_set():
                        break
                    _LOGGER.warning("Sound capture stopped: %s", error)
                    self.error = str(error)
                self._stop.wait(2.0)
        finally:
            comtypes.CoUninitialize()

    def _session(self) -> None:
        raise NotImplementedError

    def _pump(self, client, channels: int, sample, keep_going: Callable[[], bool]) -> None:
        capture = client.GetService(byref(IAudioCaptureClient._iid_)).QueryInterface(IAudioCaptureClient)
        client.Start()
        self.waiting = False
        self.error = None
        checked = time.monotonic()
        try:
            while not self._stop.is_set():
                self._stop.wait(0.01)
                while capture.GetNextPacketSize():
                    data, frames, flags, _, _ = capture.GetBuffer()
                    if frames:
                        if flags & _SILENT or not data:
                            block = numpy.zeros(frames * channels, dtype=numpy.float32)
                        else:
                            raw = numpy.ctypeslib.as_array(ctypes.cast(data, POINTER(sample)), shape=(frames * channels,))
                            block = raw.astype(numpy.float32)
                            if sample is ctypes.c_int16:
                                block /= 32768.0
                            elif sample is ctypes.c_int32:
                                block /= 2147483648.0
                        self._feed(block)
                    capture.ReleaseBuffer(frames)
                if time.monotonic() - checked > 3.0:
                    checked = time.monotonic()
                    if not keep_going():
                        return
        finally:
            client.Stop()


class SystemCapture(_Capture):
    def __init__(self, target: str, feed: Callable[[Any], None]) -> None:
        self.target = target
        self._device_id: Optional[str] = None
        super().__init__(feed, "capture-system")

    def _find(self):
        enumerator, devices = _render_devices()
        if self.target:
            for device, info in devices:
                if info.FriendlyName == self.target or info.id == self.target:
                    return device, info.id
            for device, info in devices:
                if info.FriendlyName.startswith(self.target) or self.target.startswith(info.FriendlyName):
                    return device, info.id
            return None, None
        device = enumerator.GetDefaultAudioEndpoint(_RENDER, 0)
        return device, device.GetId()

    def _session(self) -> None:
        device, device_id = self._find()
        if device is None:
            self.waiting = True
            return
        client = device.Activate(byref(IAudioClient._iid_), comtypes.CLSCTX_ALL, None).QueryInterface(IAudioClient)
        mix = client.GetMixFormat()
        mix = mix if isinstance(mix, int) else mix.value
        fmt = ctypes.cast(mix, POINTER(WAVEFORMATEX)).contents
        sample = ctypes.c_int16
        if fmt.wBitsPerSample == 32:
            subformat = ctypes.cast(mix + 24, POINTER(wintypes.DWORD)).contents.value if fmt.wFormatTag == 0xFFFE else 0
            sample = ctypes.c_float if fmt.wFormatTag == 3 or subformat == 3 else ctypes.c_int32
        channels = fmt.nChannels
        client.Initialize(0, _LOOPBACK, _BUFFER, 0, mix, None)
        ctypes.windll.ole32.CoTaskMemFree(c_void_p(mix))

        def same_device() -> bool:
            if self.target:
                return True
            try:
                return _render_devices()[0].GetDefaultAudioEndpoint(_RENDER, 0).GetId() == device_id
            except Exception:
                return False

        self._pump(client, channels, sample, same_device)


class AppCapture(_Capture):
    def __init__(self, target: str, feed: Callable[[Any], None]) -> None:
        self.target = target
        super().__init__(feed, "capture-app")

    def _session(self) -> None:
        pid = _root_process(self.target)
        if pid is None:
            self.waiting = True
            return
        params = _ActivationParams(1, _ProcessLoopback(pid, 0))
        variant = _PropVariant(65, 0, 0, 0, _Blob(ctypes.sizeof(params), ctypes.cast(byref(params), c_void_p)))
        handler = _Completed()
        operation = POINTER(IActivateAudioInterfaceAsyncOperation)()
        activate = ctypes.WinDLL("Mmdevapi.dll").ActivateAudioInterfaceAsync
        activate.argtypes = [wintypes.LPCWSTR, POINTER(GUID), c_void_p, c_void_p,
                             POINTER(POINTER(IActivateAudioInterfaceAsyncOperation))]
        activate.restype = HRESULT
        iid = IAudioClient._iid_
        activate("VAD\\Process_Loopback", byref(iid), byref(variant),
                 handler.QueryInterface(IActivateAudioInterfaceCompletionHandler), byref(operation))
        if not handler.done.wait(5):
            raise OSError("process loopback did not start")
        result, unknown = operation.GetActivateResult()
        if result != 0:
            raise OSError(f"process loopback failed: {result & 0xFFFFFFFF:#x}")
        client = unknown.QueryInterface(IAudioClient)
        fmt = WAVEFORMATEX(1, _CHANNELS, _RATE, _RATE * _CHANNELS * 2, _CHANNELS * 2, 16, 0)
        client.Initialize(0, _LOOPBACK, _BUFFER, 0, ctypes.addressof(fmt), None)
        self._pump(client, _CHANNELS, ctypes.c_int16, lambda: _alive(pid))
