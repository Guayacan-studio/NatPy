"""shutil -- high-level file operations (docs/05-stdlib/modules.md's `shutil` row).

Copying, moving and removing files and directory trees, plus ``which``, in
ordinary NatPy Python over `os` and `io`: ``copyfileobj``, ``copyfile``,
``copy``, ``copy2``, ``copytree``, ``rmtree``, ``move``,
``which``, and the ``Error`` / ``SameFileError`` exceptions.

Deviations from CPython:

- Paths are ``str`` (or any `PathLike`); ``bytes`` paths are not accepted.
- ``copy`` copies the contents only -- the permission bits are not copied
  (``os`` has no ``chmod``), so ``copymode`` / ``copystat`` are not provided;
  ``copy2`` also copies the modification time. Symbolic links are always
  followed (no ``follow_symlinks`` / ``symlinks`` parameters).
- ``copytree`` takes ``dirs_exist_ok`` and an ``ignore`` of ``None`` only;
  ``copy_function`` is not provided.
- ``rmtree`` takes ``ignore_errors``; the ``onerror`` / ``onexc`` hooks are
  not provided. A symbolic link to a directory is removed as a link.
- ``which(cmd, mode, path)`` searches ``PATH`` (``;`` separated on Windows,
  where ``PATHEXT`` is applied too); the executable test is "exists and is a
  file" (the permission bits are not consulted on Windows).
- ``disk_usage``, ``make_archive`` / ``unpack_archive``, ``chown`` and
  ``get_terminal_size`` are not provided.
"""
from __future__ import annotations

import io
import os
from builtins import _PathLike as PathLike
from os.path import abspath, basename, dirname, exists, isdir, isfile, islink, join
from typing import Final


COPY_BUFSIZE: Final[int] = 1024 * 1024


class Error(OSError):
    """Raised by the operations of this module for a failure that is not a plain OS error."""

    def __init__(self, msg: str) -> None:
        super().__init__(msg)


class SameFileError(Error):
    """Raised when source and destination are the same file."""

    def __init__(self, msg: str) -> None:
        super().__init__(msg)


def copyfileobj(fsrc: io.Reader[bytes], fdst: io.Writer[bytes], length: int = 0) -> None:
    """Copy the bytes of *fsrc* to *fdst* in chunks of *length* (default 1 MiB)."""
    size: int = COPY_BUFSIZE if length <= 0 else length
    while True:
        chunk: bytes = fsrc.read(size)
        if len(chunk) == 0:
            break
        fdst.write(chunk)


def _same_file(a: str, b: str) -> bool:
    """Whether two existing paths are one file: equal inode and device where the platform reports them (Windows
    reports `st_ino == 0`), else equal absolute paths."""
    first: os.stat_result = os.stat(a)
    second: os.stat_result = os.stat(b)
    if first.st_ino != 0:
        return first.st_ino == second.st_ino and first.st_dev == second.st_dev
    return abspath(a) == abspath(b)


def copyfile(src: PathLike, dst: PathLike) -> str:
    """Copy the contents (no metadata) of *src* to *dst*, replacing *dst*; return *dst*."""
    source: str = os.fspath(src)
    target: str = os.fspath(dst)
    if exists(target) and exists(source) and _same_file(source, target):
        raise SameFileError("'" + source + "' and '" + target + "' are the same file")
    if isdir(source):
        raise IsADirectoryError(21, "Is a directory", source)
    reader: io.BufferedIOBase = io.open_binary(source, "rb")
    try:
        writer: io.BufferedIOBase = io.open_binary(target, "wb")
        try:
            copyfileobj(reader, writer)
        finally:
            writer.close()
    finally:
        reader.close()
    return target


def _target_for(src: str, dst: PathLike) -> str:
    target: str = os.fspath(dst)
    if isdir(target):
        return join(target, basename(src))
    return target


def copy(src: PathLike, dst: PathLike) -> str:
    """Copy the file *src* to *dst* (a directory gets the same file name)."""
    source: str = os.fspath(src)
    target: str = _target_for(source, dst)
    copyfile(source, target)
    return target


def copy2(src: PathLike, dst: PathLike) -> str:
    """Like `copy`, and the modification time as well."""
    source: str = os.fspath(src)
    target: str = _target_for(source, dst)
    copyfile(source, target)
    info: os.stat_result = os.stat(source)
    os.utime(target, (info.st_atime, info.st_mtime))
    return target


def copytree(src: PathLike, dst: PathLike, dirs_exist_ok: bool = False) -> str:
    """Copy the directory tree *src* to *dst*, creating it (``FileExistsError`` when it exists unless
    *dirs_exist_ok*); return *dst*."""
    source: str = os.fspath(src)
    target: str = os.fspath(dst)
    names: list[str] = os.listdir(source)
    os.makedirs(target, 0o777, dirs_exist_ok)
    for name in names:
        from_path: str = join(source, name)
        to_path: str = join(target, name)
        if isdir(from_path):
            copytree(from_path, to_path, dirs_exist_ok)
        else:
            copy2(from_path, to_path)
    return target


def rmtree(path: PathLike, ignore_errors: bool = False) -> None:
    """Delete the directory tree *path*. With *ignore_errors* failures are skipped, otherwise the first
    raises."""
    root: str = os.fspath(path)
    if islink(root):
        if ignore_errors:
            return
        raise OSError("Cannot call rmtree on a symbolic link")
    _remove_tree(root, ignore_errors)


def _remove_tree(root: str, ignore_errors: bool) -> None:
    try:
        names: list[str] = os.listdir(root)
        for name in names:
            child: str = join(root, name)
            if isdir(child) and not islink(child):
                _remove_tree(child, ignore_errors)
            else:
                os.unlink(child)
        os.rmdir(root)
    except OSError:
        if not ignore_errors:
            raise


def move(src: PathLike, dst: PathLike) -> str:
    """Move *src* to *dst* (into it when it is a directory); fall back to copy and delete across devices."""
    source: str = os.fspath(src)
    target: str = os.fspath(dst)
    real_dst: str = target
    if isdir(target):
        real_dst = join(target, basename(source.rstrip("/")))
        if exists(real_dst):
            raise Error("Destination path '" + real_dst + "' already exists")
    try:
        os.rename(source, real_dst)
        return real_dst
    except OSError:
        if isdir(source):
            if (abspath(real_dst) + "/").startswith(abspath(source) + "/"):
                raise Error("Cannot move a directory '" + source + "' into itself '" + target + "'.")
            copytree(source, real_dst)
            rmtree(source)
        else:
            copy2(source, real_dst)
            os.unlink(source)
    return real_dst


def which(cmd: str, mode: int = 1, path: str | None = None) -> str | None:
    """The first executable named *cmd* on *path* (default: ``PATH``), or `None`. A *cmd* with a directory
    part is checked as it stands."""
    candidates: list[str] = [cmd]
    windows: bool = os.pathsep == ";"
    if windows:
        extensions: str | None = os.getenv("PATHEXT")
        exts: list[str] = (".COM;.EXE;.BAT;.CMD" if extensions is None else extensions).split(";")
        lowered: str = cmd.lower()
        has_ext: bool = False
        for ext in exts:
            if ext != "" and lowered.endswith(ext.lower()):
                has_ext = True
        if not has_ext:
            candidates = []
            for ext in exts:
                if ext != "":
                    candidates.append(cmd + ext)
    if dirname(cmd) != "":
        for candidate in candidates:
            if isfile(candidate):
                return candidate
        return None
    search: str | None = path
    if search is None:
        search = os.getenv("PATH")
    if search is None or search == "":
        return None
    seen: list[str] = []
    for directory in search.split(os.pathsep):
        if directory in seen:
            continue
        seen.append(directory)
        for candidate in candidates:
            full: str = join(directory, candidate)
            if isfile(full):
                return full
    return None
