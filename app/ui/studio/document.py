"""The project being edited in the Studio: JSON tree + undo stack + autosave.

Every edit is a patch at a path. Path elements are dict keys, list indices
(ints) or ids (strings, matched against the "id" of list items), so paths
survive reordering: ("nodes", "head", "x"), ("clips", "hop", "tracks", 0, "keys")."""
import copy
from typing import Any, Dict, List, Optional, Sequence, Tuple

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QUndoCommand, QUndoStack

from app.modules import logging_manager as logm
from app.studio import project as pj

_LOGGER = logm.get_logger(__name__)

Path = Tuple[Any, ...]
AUTOSAVE_MS = 1200
SNAPSHOT_EVERY_MS = 5 * 60 * 1000


class PathError(KeyError):
    pass


def _child(container: Any, key: Any) -> Any:
    if isinstance(container, list):
        if isinstance(key, int):
            if 0 <= key < len(container):
                return container[key]
            raise PathError(key)
        for item in container:
            if isinstance(item, dict) and item.get("id") == key:
                return item
        raise PathError(key)
    if isinstance(container, dict):
        if key in container:
            return container[key]
        raise PathError(key)
    raise PathError(key)


def resolve(doc: Any, path: Sequence[Any]) -> Any:
    node = doc
    for key in path:
        node = _child(node, key)
    return node


def _parent_and_key(doc: Any, path: Sequence[Any]) -> Tuple[Any, Any]:
    parent = resolve(doc, path[:-1])
    key = path[-1]
    if isinstance(parent, list) and not isinstance(key, int):
        index = next((i for i, item in enumerate(parent) if isinstance(item, dict) and item.get("id") == key), None)
        if index is None:
            raise PathError(key)
        key = index
    return parent, key


class _SetCommand(QUndoCommand):
    def __init__(self, document: "StudioDocument", path: Path, value: Any, merge_id: int, text: str):
        super().__init__(text)
        self.document = document
        self.path = tuple(path)
        self.new = copy.deepcopy(value)
        parent, key = _parent_and_key(document.doc, self.path)
        self.existed = isinstance(parent, list) or key in parent
        self.old = copy.deepcopy(parent[key]) if self.existed else None
        self._merge_id = merge_id

    def id(self) -> int:  # noqa: A003 - Qt API
        return self._merge_id

    def mergeWith(self, other: QUndoCommand) -> bool:  # noqa: N802 - Qt API
        if not isinstance(other, _SetCommand) or other.path != self.path:
            return False
        self.new = other.new
        return True

    def redo(self) -> None:
        parent, key = _parent_and_key(self.document.doc, self.path)
        parent[key] = copy.deepcopy(self.new)
        self.document._changed([self.path])

    def undo(self) -> None:
        parent, key = _parent_and_key(self.document.doc, self.path)
        if self.existed:
            parent[key] = copy.deepcopy(self.old)
        else:
            del parent[key]
        self.document._changed([self.path])


class _ListCommand(QUndoCommand):
    """Insert (item is not None) or remove an item of a list."""

    def __init__(self, document: "StudioDocument", path: Path, index: Optional[int], item: Any, text: str):
        super().__init__(text)
        self.document = document
        self.path = tuple(path)
        self.insert = item is not None
        container = resolve(document.doc, self.path)
        if self.insert:
            self.index = len(container) if index is None else max(0, min(index, len(container)))
            self.item = copy.deepcopy(item)
        else:
            self.index = index
            self.item = copy.deepcopy(container[index])

    def _apply(self, insert: bool) -> None:
        container = resolve(self.document.doc, self.path)
        if insert:
            container.insert(self.index, copy.deepcopy(self.item))
        else:
            del container[self.index]
        self.document._changed([self.path])

    def redo(self) -> None:
        self._apply(self.insert)

    def undo(self) -> None:
        self._apply(not self.insert)


class StudioDocument(QObject):
    changed = Signal(list)  # list of paths
    saved = Signal()
    selection_changed = Signal()

    def __init__(self, avatar_id: str, doc: Optional[Dict[str, Any]] = None):
        super().__init__()
        self.avatar_id = avatar_id
        self.doc = pj.normalize(doc if doc is not None else (pj.load(avatar_id) or {}))
        self.undo_stack = QUndoStack(self)
        self.undo_stack.setUndoLimit(500)
        self.dirty = False
        self.revision = 0
        # selection: one item per kind + a set of keyframes
        self.selection: Dict[str, Any] = {
            "node": None, "clip": None, "machine": None, "state": None, "transition": None,
            "sequence": None, "seq_item": None, "param": None, "modifier": None, "keys": set(),
            "shape": None,
        }
        self.focus: str = "node"  # which selection the inspector shows
        self._autosave = QTimer(self)
        self._autosave.setSingleShot(True)
        self._autosave.timeout.connect(self.save)
        self._snapshot = QTimer(self)
        self._snapshot.timeout.connect(lambda: pj.make_snapshot(self.avatar_id))
        self._snapshot.start(SNAPSHOT_EVERY_MS)
        self._batch: Optional[List[Path]] = None

    # --- reading ----------------------------------------------------------------
    def get(self, path: Sequence[Any], default: Any = None) -> Any:
        try:
            return resolve(self.doc, path)
        except PathError:
            return default

    def exists(self, path: Sequence[Any]) -> bool:
        try:
            resolve(self.doc, path)
            return True
        except PathError:
            return False

    # --- editing ------------------------------------------------------------------
    def set(self, path: Sequence[Any], value: Any, text: str = "", merge: Optional[str] = None,
            label: Optional[str] = None) -> None:
        """Set a value; consecutive edits with the same `merge` key (a drag, a
        slider) become one undo step."""
        try:
            current = resolve(self.doc, path)
            if current == value:
                return
        except PathError:
            pass
        merge_id = (hash(merge) & 0x7FFFFFFF) or 1 if merge else -1
        self.undo_stack.push(_SetCommand(self, tuple(path), value, merge_id, label or self._label(path, text or "edit")))

    def insert(self, path: Sequence[Any], item: Any, index: Optional[int] = None, text: str = "") -> None:
        self.undo_stack.push(_ListCommand(self, tuple(path), index, item, self._label(path, text or "add")))

    def remove(self, path: Sequence[Any], index_or_id: Any, text: str = "") -> None:
        container = resolve(self.doc, path)
        if isinstance(index_or_id, int):
            index = index_or_id
        else:
            index = next((i for i, item in enumerate(container) if isinstance(item, dict) and item.get("id") == index_or_id), None)
            if index is None:
                return
        self.undo_stack.push(_ListCommand(self, tuple(path), index, None, self._label(path, text or "remove")))

    def begin(self, text: str) -> None:
        """Group following edits into one undo step until end()."""
        self.undo_stack.beginMacro(self._label((), text))

    def end(self) -> None:
        self.undo_stack.endMacro()

    def _label(self, path: Sequence[Any], text: str) -> str:
        """What the History panel and Edit → Undo show for this step."""
        try:
            from app.ui.studio.undo_names import describe

            return describe(self.doc, path, text)
        except Exception:  # a name must never break an edit
            return text

    def edit(self, text: str) -> "_Macro":
        return _Macro(self, text)

    def new_id(self, prefix: str) -> str:
        return pj.new_id(prefix, pj.all_ids(self.doc))

    def _changed(self, paths: List[Path]) -> None:
        self.dirty = True
        self.revision += 1
        self._autosave.start(AUTOSAVE_MS)
        self.changed.emit(paths)

    # --- selection ------------------------------------------------------------------
    def select(self, kind: str, value: Any, focus: bool = True) -> None:
        if kind == "keys":
            self.selection["keys"] = set(value or ())
        else:
            self.selection[kind] = value
        if kind == "node":
            # A plain selection replaces a multi-selection of layers.
            self.selection["nodes"] = [value] if value else []
        if focus:
            self.focus = kind
        self.selection_changed.emit()

    def select_nodes(self, node_ids: List[str], primary: Optional[str] = None) -> None:
        """Several layers at once; the primary one is shown in the inspector."""
        ids = [n for n in dict.fromkeys(node_ids) if self.exists(("nodes", n))]
        primary = primary if primary in ids else (ids[-1] if ids else None)
        self.selection["node"] = primary
        self.selection["nodes"] = ids
        self.focus = "node"
        self.selection_changed.emit()

    def selected_nodes(self) -> List[str]:
        ids = [n for n in self.selection.get("nodes") or [] if self.exists(("nodes", n))]
        primary = self.selected("node")
        if primary and primary not in ids:
            ids.append(primary)
        return ids

    def selected(self, kind: str) -> Any:
        value = self.selection.get(kind)
        if kind == "keys":
            return value
        collections = {
            "node": ("nodes",), "clip": ("clips",), "machine": ("machines",), "sequence": ("sequences",),
            "param": ("params",), "modifier": ("modifiers",),
        }
        if kind in collections and value is not None and not self.exists((*collections[kind], value)):
            self.selection[kind] = None
            return None
        return value

    # --- persistence ---------------------------------------------------------------
    def save(self) -> None:
        self._autosave.stop()
        if not self.dirty:
            return
        try:
            pj.save(self.avatar_id, self.doc)
        except OSError:
            _LOGGER.exception("Autosave failed")
            return
        self.dirty = False
        self.saved.emit()

    def close(self) -> None:
        self.save()
        pj.make_snapshot(self.avatar_id)
        self._snapshot.stop()

    def restore(self, snapshot_doc: Dict[str, Any]) -> None:
        """Replace the whole project (history restore) as one undo step."""
        with self.edit("restore"):
            for key in ("name", "canvas", "assets", "nodes", "params", "clips", "machines", "sequences", "modifiers"):
                if key in snapshot_doc:
                    self.set((key,), snapshot_doc[key])


class _Macro:
    def __init__(self, document: StudioDocument, text: str):
        self.document = document
        self.text = text

    def __enter__(self) -> StudioDocument:
        self.document.begin(self.text)
        return self.document

    def __exit__(self, *exc) -> None:
        self.document.end()
