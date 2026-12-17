"""tempfile -- temporary files and directories (docs/05-stdlib/modules.md's `tempfile` row).

The directory half of CPython's `tempfile`, in ordinary NatPy Python over
`os`: ``gettempdir`` / ``gettempprefix``, ``mkdtemp`` / ``mkstemp``,
``mktemp`` and the ``TemporaryDirectory`` context manager (``with
TemporaryDirectory() as path:`` binds the directory's name, removed with its
contents on exit). Names are ``prefix + 8 random characters + suffix`` from
``[a-z0-9_]`` like CPython's; directories are created with mode ``0o700`` and
files with ``O_EXCL`` so a name is never reused.

Deviations:

- ``NamedTemporaryFile``, ``TemporaryFile`` and ``SpooledTemporaryFile`` are
  not provided: a file object returned from a factory with a mode argument has
  no single static type here (see ``io.open``). Use ``mkstemp`` (an ``os``
  file descriptor and a name) or write into a ``TemporaryDirectory``.
- ``gettempdir`` looks at ``TMPDIR``, ``TEMP`` and ``TMP`` and then the
  platform defaults (``/tmp``, ``/var/tmp``, ``/usr/tmp``; on Windows
  ``C:/TEMP``, ``C:/TMP``) and returns the first that exists; it does not
  create a probe file to check writability, and it caches the answer.
- ``mkdtemp`` / ``mkstemp`` / ``mktemp`` take ``str`` arguments only (no
  ``bytes`` paths) and return the path as given by ``dir`` joined with the
  name (absolute whenever ``dir`` is).
"""
from __future__ import annotations

import os
import random
from os.path import abspath, exists, isdir, join
from typing import Final

from shutil import rmtree


_ATTEMPTS: Final[int] = 10000
template: Final[str] = "tmp"
_NAME_CHARACTERS: Final[str] = "abcdefghijklmnopqrstuvwxyz0123456789_"

# the cached answer of gettempdir(): a one-element list filled and read in place, so no function
# reassigns a module variable
_tempdir: list[str] = []
_rng: random.Random = random.Random()


def gettempprefix() -> str:
    """The default filename prefix, ``"tmp"``."""
    return template


def _candidate_dirs() -> list[str]:
    candidates: list[str] = []
    for key in ["TMPDIR", "TEMP", "TMP"]:
        value: str | None = os.getenv(key)
        if value is not None and value != "":
            candidates.append(value)
    candidates.append("/tmp")
    candidates.append("/var/tmp")
    candidates.append("/usr/tmp")
    candidates.append("C:/TEMP")
    candidates.append("C:/TMP")
    return candidates


def gettempdir() -> str:
    """The directory temporary files go in: the first of ``TMPDIR`` / ``TEMP`` / ``TMP`` and the platform
    defaults that is a directory (``FileNotFoundError`` when none is). Cached after the first call."""
    if len(_tempdir) > 0:
        return _tempdir[0]
    for candidate in _candidate_dirs():
        if isdir(candidate):
            found: str = abspath(candidate)
            _tempdir.append(found)
            return found
    raise FileNotFoundError(2, "No usable temporary directory found")


def _random_name() -> str:
    chars: list[str] = []
    i: int = 0
    while i < 8:
        chars.append(_NAME_CHARACTERS[_rng.randrange(len(_NAME_CHARACTERS))])
        i += 1
    return "".join(chars)


def _directory(dir: str | None) -> str:
    if dir is None:
        return gettempdir()
    return dir


def mktemp(suffix: str = "", prefix: str = "tmp", dir: str | None = None) -> str:
    """A name in *dir* that does not exist yet (racy: prefer `mkstemp` / `mkdtemp`)."""
    base: str = _directory(dir)
    n: int = 0
    while n < _ATTEMPTS:
        path: str = join(base, prefix + _random_name() + suffix)
        if not exists(path):
            return path
        n += 1
    raise FileExistsError(17, "No usable temporary filename found")


def mkdtemp(suffix: str | None = None, prefix: str | None = None, dir: str | None = None) -> str:
    """Create a directory (mode ``0o700``) and return its path; the caller removes it."""
    base: str = abspath(_directory(dir))
    pre: str = template if prefix is None else prefix
    suf: str = "" if suffix is None else suffix
    n: int = 0
    while n < _ATTEMPTS:
        path: str = join(base, pre + _random_name() + suf)
        try:
            os.mkdir(path, 0o700)
            return abspath(path)
        except FileExistsError:
            n += 1
    raise FileExistsError(17, "No usable temporary directory name found")


def mkstemp(suffix: str | None = None, prefix: str | None = None, dir: str | None = None, text: bool = False) -> tuple[int, str]:
    """Create a file exclusively (mode ``0o600``), open it read/write and return ``(fd, path)``; the caller
    closes the descriptor and removes the file."""
    base: str = abspath(_directory(dir))
    pre: str = template if prefix is None else prefix
    suf: str = "" if suffix is None else suffix
    flags: int = os.O_RDWR | os.O_CREAT | os.O_EXCL
    if not text:
        flags = flags | os.O_BINARY
    n: int = 0
    while n < _ATTEMPTS:
        path: str = join(base, pre + _random_name() + suf)
        try:
            fd: int = os.open(path, flags, 0o600)
            return (fd, abspath(path))
        except FileExistsError:
            n += 1
    raise FileExistsError(17, "No usable temporary file name found")


class TemporaryDirectory:
    """A directory removed, with its contents, when the object is cleaned up. ``with TemporaryDirectory() as
    path:`` binds the directory's name (a ``str``); ``.name`` and ``.cleanup()`` work outside ``with`` too."""

    name: str
    _ignore_errors: bool
    _finished: bool

    def __init__(
        self,
        suffix: str | None = None,
        prefix: str | None = None,
        dir: str | None = None,
        ignore_cleanup_errors: bool = False,
    ) -> None:
        self.name = mkdtemp(suffix, prefix, dir)
        self._ignore_errors = ignore_cleanup_errors
        self._finished = False

    def __enter__(self) -> str:
        return self.name

    def __exit__(self, exc_type: object | None, exc_value: object | None, traceback: object | None) -> None:
        self.cleanup()

    def cleanup(self) -> None:
        """Remove the directory tree now (a second call does nothing)."""
        if self._finished:
            return
        self._finished = True
        if exists(self.name):
            rmtree(self.name, self._ignore_errors)
