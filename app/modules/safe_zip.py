"""One careful way to read archives that come from outside.

Limits apply to the member count, to the sizes the archive declares and to the bytes that are really read.
Names that leave the target folder and links are refused. Unpacking goes into a temporary folder that is removed on any error."""
import secrets
import shutil
import stat
import zipfile
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from typing import BinaryIO, Iterator, List, Optional, Union

CHUNK = 1 << 16


class UnsafeArchive(ValueError):
    pass


class ArchiveTooLarge(UnsafeArchive):
    pass


def is_symlink(info: zipfile.ZipInfo) -> bool:
    return stat.S_ISLNK(info.external_attr >> 16)


def check_name(name: str) -> PurePosixPath:
    normal = name.replace("\\", "/")
    if not normal or "\0" in normal or normal.startswith("/") or (len(normal) > 1 and normal[1] == ":"):
        raise UnsafeArchive(f"bad path: {name!r}")
    path = PurePosixPath(normal)
    if ".." in path.parts:
        raise UnsafeArchive(f"bad path: {name!r}")
    return path


def validate(archive: zipfile.ZipFile, max_files: int, max_total: Optional[int] = None,
             max_member: Optional[int] = None, names: bool = True) -> List[zipfile.ZipInfo]:
    infos = archive.infolist()
    if len(infos) > max_files:
        raise ArchiveTooLarge("too many files")
    total = 0
    for info in infos:
        if names:
            check_name(info.filename)
        if is_symlink(info):
            raise UnsafeArchive(f"link in archive: {info.filename!r}")
        if info.is_dir():
            continue
        if max_member is not None and info.file_size > max_member:
            raise ArchiveTooLarge("file too large")
        total += info.file_size
    if max_total is not None and total > max_total:
        raise ArchiveTooLarge("archive too large")
    return infos


def copy_limited(source: BinaryIO, target: Path, limit: int) -> int:
    written = 0
    try:
        with open(target, "wb") as out:
            while True:
                chunk = source.read(CHUNK)
                if not chunk:
                    return written
                written += len(chunk)
                if written > limit:
                    raise ArchiveTooLarge("file too large")
                out.write(chunk)
    except ArchiveTooLarge:
        target.unlink(missing_ok=True)
        raise


def read_member(archive: zipfile.ZipFile, member: Union[str, zipfile.ZipInfo], limit: int) -> bytes:
    parts: List[bytes] = []
    read = 0
    with archive.open(member) as source:
        while True:
            chunk = source.read(CHUNK)
            if not chunk:
                return b"".join(parts)
            read += len(chunk)
            if read > limit:
                raise ArchiveTooLarge("file too large")
            parts.append(chunk)


def extract(archive: zipfile.ZipFile, destination: Path, max_files: int, max_member: int, max_total: int,
            prefix: str = "") -> List[Path]:
    infos = validate(archive, max_files, max_total, max_member)
    root = Path(destination).resolve()
    written: List[Path] = []
    total = 0
    for info in infos:
        name = info.filename.replace("\\", "/")
        if info.is_dir() or not name.startswith(prefix):
            continue
        relative = PurePosixPath(name[len(prefix):])
        if not relative.parts:
            continue
        target = (root / relative).resolve()
        if target == root or not target.is_relative_to(root):
            raise UnsafeArchive(f"bad path: {info.filename!r}")
        target.parent.mkdir(parents=True, exist_ok=True)
        with archive.open(info) as source:
            total += copy_limited(source, target, min(max_member, max_total - total))
        written.append(target)
    return written


@contextmanager
def temp_folder(parent: Path, label: str) -> Iterator[Path]:
    temp = Path(parent) / f".{label}-{secrets.token_hex(3)}"
    temp.mkdir(parents=True)
    try:
        yield temp
    finally:
        shutil.rmtree(temp, ignore_errors=True)
