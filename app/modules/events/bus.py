"""The event bus: anything may publish from any thread; subscribers run one event
at a time, in order, on the bus thread."""
import collections
import queue
import threading
import time
from typing import Any, Callable, Deque, Dict, Iterable, List, Optional, Tuple

from app.modules import logging_manager as logm
from app.modules.events.event import brief

_LOGGER = logm.get_logger(__name__)

FLOOD_PER_SECOND = 50
MAX_DEPTH = 8
RECENT = 500

Subscriber = Callable[[Dict[str, Any]], None]


class EventBus:
    def __init__(self) -> None:
        self._queue: "queue.Queue[Optional[Dict[str, Any]]]" = queue.Queue()
        self._subscribers: List[Tuple[Subscriber, Optional[frozenset]]] = []
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._idle = threading.Event()
        self._idle.set()
        self._pending = 0
        self._flood: Dict[str, Deque[float]] = collections.defaultdict(collections.deque)
        self._dropped: Dict[str, int] = collections.defaultdict(int)
        self.recent: Deque[Dict[str, Any]] = collections.deque(maxlen=RECENT)

    def subscribe(self, callback: Subscriber, types: Optional[Iterable[str]] = None) -> Callable[[], None]:
        entry = (callback, frozenset(types) if types is not None else None)
        with self._lock:
            self._subscribers.append(entry)

        def unsubscribe() -> None:
            with self._lock:
                if entry in self._subscribers:
                    self._subscribers.remove(entry)

        return unsubscribe

    def publish(self, event: Dict[str, Any], parent: Optional[Dict[str, Any]] = None) -> bool:
        if parent is not None:
            event["depth"] = int(parent.get("depth", 0)) + 1
            event["test"] = bool(event.get("test") or parent.get("test"))
        if event.get("depth", 0) > MAX_DEPTH:
            _LOGGER.warning("Event dropped, chain deeper than %d: %s", MAX_DEPTH, brief(event))
            return False
        if self._flooded(event.get("source", "?")):
            return False
        with self._lock:
            self._pending += 1
            self._idle.clear()
            self._ensure_thread()
        self._queue.put(event)
        return True

    def _flooded(self, source: str) -> bool:
        now = time.monotonic()
        with self._lock:
            times = self._flood[source]
            while times and now - times[0] > 1.0:
                times.popleft()
            if len(times) >= FLOOD_PER_SECOND:
                self._dropped[source] += 1
                if self._dropped[source] == 1:
                    _LOGGER.warning("Too many events from %s, dropping the extra ones", source)
                return True
            if self._dropped.pop(source, 0):
                _LOGGER.info("Events from %s flow again", source)
            times.append(now)
            return False

    def _ensure_thread(self) -> None:
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._run, name="event-bus", daemon=True)
            self._thread.start()

    def _run(self) -> None:
        while True:
            event = self._queue.get()
            if event is None:
                return
            try:
                self._deliver(event)
            finally:
                with self._lock:
                    self._pending -= 1
                    if self._pending <= 0:
                        self._pending = 0
                        self._idle.set()

    def _deliver(self, event: Dict[str, Any]) -> None:
        self.recent.appendleft(event)
        with self._lock:
            subscribers = list(self._subscribers)
        for callback, types in subscribers:
            if types is not None and event.get("type") not in types:
                continue
            try:
                callback(event)
            except Exception:
                _LOGGER.exception("Event subscriber failed on %s", brief(event))

    def drain(self, timeout: float = 5.0) -> bool:
        """Wait until every published event has been delivered (tests, shutdown)."""
        return self._idle.wait(timeout)

    def stop(self) -> None:
        thread = self._thread
        if thread is not None and thread.is_alive():
            self._queue.put(None)
            thread.join(2.0)
        self._thread = None


bus = EventBus()
