import copy
import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Callable, Optional, Union

_RETRY_DELAYS = (0.01, 0.03, 0.1, 0.3)


def retry_locked(action: Callable[[], Any]) -> Any:
    """On Windows a file replaced by another thread or scanned by an antivirus is briefly locked."""
    for delay in _RETRY_DELAYS:
        try:
            return action()
        except PermissionError:
            time.sleep(delay)
    return action()


def read_json(path: Union[str, Path], default: Any = None) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json_atomic(path: Union[str, Path], data: Any, *, fsync: bool = True, mode: Optional[int] = None,
                      indent: Optional[int] = 2, ensure_ascii: bool = False) -> None:
    target = Path(path)
    text = json.dumps(data, ensure_ascii=ensure_ascii, indent=indent)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(f"{target.name}.tmp")
    try:
        with temp.open("w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            if fsync:
                os.fsync(handle.fileno())
        if mode is not None and sys.platform != "win32":
            os.chmod(temp, mode)
        retry_locked(lambda: os.replace(temp, target))
    except BaseException:
        try:
            temp.unlink()
        except OSError:
            pass
        raise


def merge_defaults(defaults: Any, stored: Any) -> Any:
    if not isinstance(defaults, dict) or not isinstance(stored, dict):
        return copy.deepcopy(stored)
    merged = copy.deepcopy(defaults)
    for key, value in stored.items():
        merged[key] = merge_defaults(merged[key], value) if key in merged else copy.deepcopy(value)
    return merged
