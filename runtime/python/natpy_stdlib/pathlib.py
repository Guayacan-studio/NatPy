# Portions derived from CPython 3.14 (Lib/pathlib/_local.py), Copyright (c) 2001 Python Software Foundation;
# All Rights Reserved. Used under the PSF License Agreement Version 2: see NOTICE.
"""pathlib -- object-oriented filesystem paths (docs/05-stdlib/modules.md's
Wave 3 `pathlib` row).


``Path`` is a thin object-oriented wrapper over ``os.path``
(``natpy_stdlib/os/path.py``) plus the existing ``os`` calls
(``stat``/``scandir``/``mkdir``/``rename``/``unlink``/...), per the module's
scoping brief. This supersedes the earlier no-op stub that existed while
``os``/filesystem work was excluded wholesale -- that exclusion no longer
holds (``os``/``os.path`` are real, implemented modules now).

**One `/`-separated path model**, matching ``os.path``'s: a path is stored and printed with ``/`` on every
platform. On Windows ``Path`` also understands what the system hands out -- backslashes are read as ``/`` and a
drive (``C:``) or UNC share (``//host/share``) is the anchor -- so ``Path.cwd()``, ``Path.home()`` and a path
copied from Explorer work: the parent of a backslash-separated ``C:`` path is its ``C:/``-spelled directory,
``Path("C:/").parent`` is ``C:/``, ``.parts`` starts with ``"C:/"`` and ``is_absolute()`` follows CPython 3.13+
for Windows (``C:/x`` is absolute, ``/x`` alone is not). ``str(path)`` is the ``/`` spelling, which every Windows
API accepts but ``cmd`` does not; ``PureWindowsPath`` behaves identically to ``PurePosixPath`` (no
case-insensitive comparison, no backslash output). These are deliberate, documented deviations from CPython,
where the two flavors differ.

Class shape matches CPython's: ``PurePath`` (no filesystem access) ->
``PurePosixPath`` / ``PureWindowsPath`` -> ``Path(PurePosixPath)`` (real
filesystem access). Every pure-string operation (parsing, ``name``/
``stem``/``suffix``/``suffixes``/``parts``/``anchor``/``is_absolute``,
``__eq__``/``__hash__``/``__str__``/``__fspath__``) lives on ``PurePath``
so all four classes share it. Everything that has to *construct* a new
path object (``__truediv__``, ``.parent``, ``.parents``, ``.with_name``,
``.with_suffix``, ``.with_stem``, ``.resolve``) is implemented only on
``Path`` and returns ``Path`` -- NatPy has no virtual-constructor idiom
(no ``type(self)(...)``) to make a base-class method return "whatever
concrete subclass ``self`` actually is", so ``PurePosixPath``/
``PureWindowsPath`` deliberately keep the older, narrower scope (an opaque
string-backed identifier: build it, compare it, ``str()`` it) while
``Path`` gets the full CPython-realistic surface -- the only class real
callers (``a real game``) actually need this from.

Deliberate deviations from CPython, all forced by what ``os``/``os.path``
themselves can and can't do (see their own module docstrings):

* ``.resolve(strict=False)`` does **not** do real symlink-loop resolution
  (``os.path.realpath`` isn't implemented -- needs a subsystem NatPy's
  ``os`` lacks). It is `Path(os.path.abspath(str(self)))`, plus an
  `os.stat` call to raise `FileNotFoundError` when `strict=True` and the
  path is missing.
* ``.expanduser()`` reads the home directory from the environment only
  (`os.path.expanduser`): `~user` is left as written and ``.expandvars()``
  is not implemented (no `re`). ``Path.home()`` raises `RuntimeError` when
  the environment names no home directory.
* ``.open()`` / ``.read_text()`` / ``.write_text()`` go through `io.open`:
  UTF-8 and CPython's newline handling by default (the platform's locale
  encoding is never consulted), `encoding` one of `io.TextIOWrapper`'s
  codecs (`utf-8`, `ascii`, `latin-1`, `utf-8-sig`; an unknown name is
  `LookupError`). ``.open()`` is text-only: the binary form is
  ``.open_binary()`` (one statically typed signature cannot return a text
  stream for `"r"` and a byte stream for `"rb"`).
* ``.parts`` and ``.parents`` return a plain `list[str]` / `list[Path]`,
  not CPython's tuple / lazy `_PathParents` sequence (NatPy's tuples are
  fixed-arity, no `tuple[str, ...]`) -- `len()`, indexing, and iteration
  all still work the same for oracle-differential assertions.
* No ordering (`__lt__`/`__le__`/`__gt__`/`__ge__`) -- CPython's own
  `PurePath` ordering is byte-for-byte string ordering anyway, callers can
  sort on `str(path)` directly; kept out to control scope.
* ``.glob(pattern)`` supports `*`, `?`, `[seq]`/`[!seq]`, and `/`-separated
  multi-level patterns including `**` (zero or more directories,
  recursive) -- a hand-rolled matcher (no `fnmatch` module exists yet to
  reuse), not identical in performance to CPython's but correct on these.
  Hidden entries (a name starting with `.`) are skipped unless the
  matching pattern segment itself starts with `.`, matching CPython.
* ``.iterdir()``/``.glob()`` are real NatPy generators (`yield`), lazily
  built on `os.scandir`/`os.listdir`, matching CPython's own laziness --
  NatPy generators are genuine coroutines here, not eagerly materialized
  (see `os.scandir`'s own docstring for the same claim).

**Compiler-bug workaround:** every `os.path` import below uses the bare
name, never `from x import y as z` -- a confirmed NatPy compiler bug
mis-emits a *called* aliased-import name as `<x's own C++ namespace>::
<alias>` (neither the real qualified name nor the alias actually resolve
there), so `import ... as` is unsafe for anything called as a function.
`Path.exists`/`Path.samefile` need the bare names `exists`/`samefile` free
at module scope while also declaring methods of the same name, so those
two go through a same-named ordinary wrapper function (`_fs_exists`/
`_fs_samefile`) instead of a renamed import.
"""
from __future__ import annotations

from typing import Iterator, overload

import io
import os
from builtins import _PathLike as PathLike
from os.path import (
    _is_windows,
    abspath,
    basename,
    curdir,
    dirname,
    exists,
    expanduser,
    isabs,
    isdir,
    isfile,
    islink,
    join,
    samefile,
    sep,
    splitroot,
)


def _fs_exists(p: str) -> bool:
    return exists(p)


def _fs_expanduser(p: str) -> str:
    return expanduser(p)


def _fs_samefile(a: str, b: PathLike) -> bool:
    return samefile(a, b)


def _join_parts(parts: list[str]) -> str:
    """The raw (not yet normalized) string form of `PurePath(*parts)`.
    Factored out of `PurePath.__init__` so that method's own body is a
    single `self.__text = ...` statement -- NatPy only hoists a field
    assignment into the C++ constructor's member-initializer list when it
    is `__init__`'s sole/leading statement, and `Ref<str>` (this field's
    real type) has no default constructor to fall back on otherwise."""
    raw: str = ""
    if len(parts) > 0:
        raw = parts[0]
        i: int = 1
        while i < len(parts):
            raw = join(raw, parts[i])
            i = i + 1
    return raw


def _normalize(raw: str) -> str:
    """Collapse `A//B` and `A/./B` (but not `A/../B` -- CPython's pure
    paths never resolve `..`) into the canonical string form for *raw*.
    An empty result (`""`, `"."`, or any all-dot/all-slash input) becomes
    `"."`, matching `PurePosixPath("") == PurePosixPath(".")`."""
    parsed: tuple[str, str, str] = splitroot(raw)
    anchor: str = parsed[0] + parsed[1]
    tail: str = parsed[2]
    comps: list[str] = []
    for c in tail.split(sep):
        if c != "" and c != curdir:
            comps.append(c)
    text: str = anchor + sep.join(comps)
    if text == "":
        return curdir
    return text


def _char_in_seq(ch: str, seq: str) -> bool:
    """True if *ch* matches a `[seq]` glob bracket body, supporting
    `a-z`-style ranges."""
    i: int = 0
    while i < len(seq):
        if i + 2 < len(seq) and seq[i + 1:i + 2] == "-":
            lo: str = seq[i:i + 1]
            hi: str = seq[i + 2:i + 3]
            if lo <= ch <= hi:
                return True
            i = i + 3
        else:
            if seq[i:i + 1] == ch:
                return True
            i = i + 1
    return False


def _token_end(pattern: str, pi: int) -> int:
    """Index just past the one-character token (`?`, `[seq]`/`[!seq]`, a literal, or an unclosed `[`) at *pi*."""
    if pattern[pi:pi + 1] == "[":
        end: int = pattern.find("]", pi + 1)
        if end != -1:
            return end + 1
    return pi + 1


def _token_matches(ch: str, pattern: str, pi: int) -> bool:
    """True if the one-character token at *pi* (not `*`) matches *ch*."""
    pc: str = pattern[pi:pi + 1]
    if pc == "?":
        return True
    if pc == "[":
        end: int = pattern.find("]", pi + 1)
        if end != -1:
            neg: bool = False
            seq_start: int = pi + 1
            if pattern[seq_start:seq_start + 1] == "!":
                neg = True
                seq_start = seq_start + 1
            return _char_in_seq(ch, pattern[seq_start:end]) != neg
    return ch == pc


def _fnmatch_rec(name: str, ni: int, pattern: str, pi: int) -> bool:
    """Matcher for one path component against one glob segment (`*`/`?`/`[seq]`/`[!seq]`, no `**` here -- that is
    handled a level up in `_glob_segments`). Every token but `*` consumes exactly one character, so only the latest
    `*` ever needs another try: O(len(name) * len(pattern)) however many stars fail to match."""
    nlen: int = len(name)
    plen: int = len(pattern)
    star_pi: int = -1
    star_ni: int = 0
    while ni < nlen:
        if pi < plen:
            if pattern[pi:pi + 1] == "*":
                star_pi = pi
                star_ni = ni
                pi += 1
                continue
            if _token_matches(name[ni:ni + 1], pattern, pi):
                ni += 1
                pi = _token_end(pattern, pi)
                continue
        if star_pi < 0:
            return False
        star_ni += 1
        ni = star_ni
        pi = star_pi + 1
    while pi < plen and pattern[pi:pi + 1] == "*":
        pi += 1
    return pi == plen


def _fnmatch1(name: str, pattern: str) -> bool:
    """True if bare component *name* matches one glob segment *pattern*."""
    return _fnmatch_rec(name, 0, pattern, 0)


def _glob_segments(base: str, segs: list[str]) -> Iterator[str]:
    """Yield every path string under *base* matching the `/`-split glob
    segments *segs*. `**` matches zero or more directories, recursively."""
    if len(segs) == 0:
        yield base
        return
    seg: str = segs[0]
    rest: list[str] = segs[1:]
    if seg == "**":
        for zero_match in _glob_segments(base, rest):
            yield zero_match
        if isdir(base):
            for entry_name in os.listdir(base):
                if entry_name.startswith("."):
                    continue
                child: str = join(base, entry_name)
                if isdir(child):
                    for deeper in _glob_segments(child, segs):
                        yield deeper
    else:
        if not isdir(base):
            return
        for entry_name in os.listdir(base):
            if entry_name.startswith(".") and not seg.startswith("."):
                continue
            if _fnmatch1(entry_name, seg):
                matched_child: str = join(base, entry_name)
                for r in _glob_segments(matched_child, rest):
                    yield r


class PurePath(PathLike):
    """A filesystem path with no filesystem access -- pure string
    manipulation, `/`-separated (see module docstring)."""

    __text: str

    def __init__(self, *parts: str) -> None:
        self.__text = _normalize(_join_parts(parts))

    def __str__(self) -> str:
        return self.__text

    def _class_name(self) -> str:
        """The class CPython makes for it on this platform, which `repr` names."""
        return "PureWindowsPath" if _is_windows() else "PurePosixPath"

    def __repr__(self) -> str:
        return f"{self._class_name()}({self.as_posix()!r})"

    def __fspath__(self) -> str:
        return self.__text

    def as_posix(self) -> str:
        """The path as a `/`-separated string. Identical to `str(self)` here -- NatPy is
        POSIX-only (see module docstring), so there is no `\\`-vs-`/` distinction to bridge."""
        return self.__text

    def __eq__(self, other: PurePath) -> bool:
        return self.__text == other.__text

    def __hash__(self) -> int:
        return self.__text.__hash__()

    # Component by component, as CPython's.
    def __lt__(self, other: PurePath) -> bool:
        return self.__text.split("/") < other.__text.split("/")

    def __le__(self, other: PurePath) -> bool:
        return self.__text.split("/") <= other.__text.split("/")

    def __gt__(self, other: PurePath) -> bool:
        return self.__text.split("/") > other.__text.split("/")

    def __ge__(self, other: PurePath) -> bool:
        return self.__text.split("/") >= other.__text.split("/")

    @property
    def name(self) -> str:
        """The final path component, or `""` for a root/anchor-only path."""
        return basename(self.__text)

    @property
    def stem(self) -> str:
        """`.name` without its final suffix."""
        n: str = self.name
        dot: int = n.rfind(".")
        if dot <= 0:
            return n
        return n[:dot]

    @property
    def suffix(self) -> str:
        """The final component's extension (`".txt"`, `""` if none)."""
        n: str = self.name
        dot: int = n.rfind(".")
        if dot <= 0:
            return ""
        return n[dot:]

    @property
    def suffixes(self) -> list[str]:
        """Every extension on the final component, e.g. `[".tar", ".gz"]`."""
        n: str = self.name
        if n.endswith("."):
            return []
        stripped: str = n.lstrip(".")
        if stripped == "":
            return []
        segs: list[str] = stripped.split(".")
        result: list[str] = []
        i: int = 1
        while i < len(segs):
            result.append("." + segs[i])
            i = i + 1
        return result

    @property
    def anchor(self) -> str:
        """The drive and root, e.g. `"/"` or `"C:/"` -- `""` for a relative
        path (a drive-relative `"C:"` alone is possible on Windows)."""
        parsed: tuple[str, str, str] = splitroot(self.__text)
        return parsed[0] + parsed[1]

    @property
    def parts(self) -> list[str]:
        """The path's components, anchor first when absolute. A plain
        `list[str]` -- see the module docstring's `tuple[str, ...]`
        deviation note."""
        parsed: tuple[str, str, str] = splitroot(self.__text)
        anchor: str = parsed[0] + parsed[1]
        tail: str = parsed[2]
        result: list[str] = []
        if anchor != "":
            result.append(anchor)
        for c in tail.split(sep):
            if c != "" and c != curdir:
                result.append(c)
        return result

    def is_absolute(self) -> bool:
        return isabs(self.__text)


class PurePosixPath(PurePath):
    """POSIX-style pure path -- identical to `PurePath`."""

    def _class_name(self) -> str:
        return "PurePosixPath"


class PureWindowsPath(PurePath):
    """Windows-style pure path. **Deviation:** behaves exactly like
    `PurePosixPath` (`/` separators, case-sensitive comparison) -- the
    Windows drive handling lives in `os.path` and applies to every path
    class on a Windows host."""

    def _class_name(self) -> str:
        return "PureWindowsPath"


class Path(PurePosixPath):
    """A concrete path with real filesystem access, built on `os`/
    `os.path`. See the module docstring for the full list of deviations
    from CPython's `pathlib.Path`."""

    def _class_name(self) -> str:
        return "WindowsPath" if _is_windows() else "PosixPath"

    @overload
    def __truediv__(self, other: str) -> Path: ...
    @overload
    def __truediv__(self, other: PathLike) -> Path: ...
    def __truediv__(self, other: str | PathLike) -> Path:
        return Path(self.__text, other.__fspath__())

    @overload
    def __rtruediv__(self, other: str) -> Path: ...
    @overload
    def __rtruediv__(self, other: PathLike) -> Path: ...
    def __rtruediv__(self, other: str | PathLike) -> Path:
        return Path(other.__fspath__(), self.__text)

    @classmethod
    def cwd(cls) -> Path:
        """The current working directory, as an absolute `Path` (`os.getcwd()`)."""
        return Path(os.getcwd())

    def relative_to(self, other: Path) -> Path:
        """The path relative to `other`, when `self` is one of `other`'s descendants (including
        `other` itself, returning `Path(".")`) -- raises `ValueError` otherwise. Matches
        CPython's strict (non-`walk_up`) form, the only shape this codebase's own asset-path
        convention (`Loader._open`'s `path.resolve().relative_to(Path.cwd())`) needs."""
        self_parts: list[str] = self.parts
        other_parts: list[str] = other.parts
        if len(self_parts) < len(other_parts):
            raise ValueError(str(self) + " is not in the subpath of " + str(other))
        i: int = 0
        while i < len(other_parts):
            if self_parts[i] != other_parts[i]:
                raise ValueError(str(self) + " is not in the subpath of " + str(other))
            i = i + 1
        remaining: list[str] = self_parts[len(other_parts):]
        if len(remaining) == 0:
            return Path(curdir)
        return Path(sep.join(remaining))

    @property
    def parent(self) -> Path:
        """The logical parent -- `Path(".")`'s own parent is itself, same
        as `Path("/")`'s (both are fixed points, matching CPython). Reads
        `self.__text` directly rather than calling `str(self)` -- a
        `@property` getter compiles to a `const` method, and the generic
        `str(x)` builtin's dynamic dispatch needs a non-`const` `this`
        (a real, narrow NatPy codegen gap: a `const` method calling the
        `str()`/`os.fspath()` builtins on `self`)."""
        d: str = dirname(self.__text)
        if d == "":
            d = curdir
        return Path(d)

    @property
    def parents(self) -> list[Path]:
        """Every logical ancestor, nearest first. A plain `list[Path]`,
        not CPython's lazy `_PathParents` sequence -- see module docstring.
        Tracks the text form in a local rather than assigning `self` to a
        `Path`-typed local, for the same `const`-getter reason as `parent`."""
        result: list[Path] = []
        prev: str = self.__text
        cur: Path = self.parent
        while cur.__text != prev:
            result.append(cur)
            prev = cur.__text
            cur = cur.parent
        return result

    def with_name(self, name: str) -> Path:
        if self.name == "":
            raise ValueError(self.__text + " has an empty name")
        return Path(dirname(self.__text), name)

    def with_suffix(self, suffix: str) -> Path:
        if suffix != "" and not suffix.startswith("."):
            raise ValueError("Invalid suffix " + suffix)
        old_suffix: str = self.suffix
        name: str = self.name
        new_name: str = name[:len(name) - len(old_suffix)] + suffix
        return self.with_name(new_name)

    def with_stem(self, stem: str) -> Path:
        return self.with_name(stem + self.suffix)

    def resolve(self, strict: bool = False) -> Path:
        """`os.path.abspath` + normalization, with no real symlink
        resolution (`os.path.realpath` isn't implemented) -- a documented
        partial implementation of CPython's `resolve`."""
        text: str = abspath(self.__text)
        if strict:
            os.stat(text)
        return Path(text)

    def exists(self) -> bool:
        return _fs_exists(self.__text)

    def is_file(self) -> bool:
        return isfile(self.__text)

    def is_dir(self) -> bool:
        return isdir(self.__text)

    def is_symlink(self) -> bool:
        return islink(self.__text)

    def stat(self) -> os.stat_result:
        return os.stat(self.__text)

    def samefile(self, other_path: PathLike) -> bool:
        return _fs_samefile(self.__text, other_path)

    def mkdir(self, mode: int = 0o777, parents: bool = False, exist_ok: bool = False) -> None:
        """Ported from CPython `Lib/pathlib/_local.py`'s `Path.mkdir`."""
        try:
            os.mkdir(self.__text, mode)
        except FileNotFoundError:
            if not parents or self.parent.__text == self.__text:
                raise
            self.parent.mkdir(mode, True, True)
            self.mkdir(mode, False, exist_ok)
        except OSError:
            if not exist_ok or not self.is_dir():
                raise

    def rmdir(self) -> None:
        os.rmdir(self.__text)

    def unlink(self, missing_ok: bool = False) -> None:
        try:
            os.unlink(self.__text)
        except FileNotFoundError:
            if not missing_ok:
                raise

    def rename(self, target: PathLike) -> Path:
        t: str = os.fspath(target)
        os.rename(self.__text, t)
        return Path(t)

    def replace(self, target: PathLike) -> Path:
        t: str = os.fspath(target)
        os.replace(self.__text, t)
        return Path(t)

    def read_bytes(self) -> bytes:
        raw: io.FileIO = io.FileIO(self.__text, "rb")
        buf: io.BufferedReader = io.BufferedReader(raw)
        data: bytes = buf.read(-1)
        buf.close()
        return data

    def write_bytes(self, data: bytes) -> int:
        raw: io.FileIO = io.FileIO(self.__text, "wb")
        buf: io.BufferedWriter = io.BufferedWriter(raw)
        n: int = buf.write(data)
        buf.flush()
        buf.close()
        return n

    def open(
        self,
        mode: str = "r",
        buffering: int = -1,
        encoding: str | None = None,
        errors: str | None = None,
        newline: str | None = None,
    ) -> io.TextIOWrapper:
        """Open the file as a text stream (`io.open`): the text modes of CPython's `Path.open`, UTF-8 and
        universal newlines by default. Binary modes are `ValueError` here -- use `open_binary()`."""
        return io.open(self.__text, mode, buffering, encoding, errors, newline)

    def open_binary(self, mode: str = "rb", buffering: int = -1) -> io.BufferedIOBase:
        """Open the file as a binary stream (`io.open_binary`): CPython's `Path.open("rb")` and friends."""
        return io.open_binary(self.__text, mode, buffering)

    def read_text(
        self, encoding: str | None = None, errors: str | None = None, newline: str | None = None
    ) -> str:
        stream: io.TextIOWrapper = io.open(self.__text, "r", -1, encoding, errors, newline)
        try:
            return stream.read(-1)
        finally:
            stream.close()

    def write_text(
        self,
        data: str,
        encoding: str | None = None,
        errors: str | None = None,
        newline: str | None = None,
    ) -> int:
        stream: io.TextIOWrapper = io.open(self.__text, "w", -1, encoding, errors, newline)
        try:
            return stream.write(data)
        finally:
            stream.close()

    def touch(self, mode: int = 0o666, exist_ok: bool = True) -> None:
        """Create the file if it is missing, else set its times to now (`FileExistsError` when it exists and
        *exist_ok* is false). *mode* is accepted and ignored: the file is created with the C library's default
        permissions."""
        if _fs_exists(self.__text):
            if not exist_ok:
                raise FileExistsError(17, "File exists", self.__text)
            os.utime(self.__text)
            return
        stream: io.BufferedIOBase = io.open_binary(self.__text, "wb")
        stream.close()

    @classmethod
    def home(cls) -> Path:
        """The user's home directory: `HOME` on POSIX, `USERPROFILE` (else `HOMEDRIVE` + `HOMEPATH`) on
        Windows. `RuntimeError` when none of them is set."""
        return Path("~").expanduser()

    def expanduser(self) -> Path:
        """A leading `~` replaced by the home directory (`RuntimeError` when it cannot be determined); the
        `~user` form is not supported and stays as written."""
        if not self.__text.startswith("~"):
            return Path(self.__text)
        expanded: str = _fs_expanduser(self.__text)
        if expanded == self.__text and (self.__text == "~" or self.__text.startswith("~/")):
            raise RuntimeError("Could not determine home directory.")
        return Path(expanded)

    def iterdir(self) -> Iterator[Path]:
        for entry in os.scandir(self.__text):
            yield Path(entry.path)

    def glob(self, pattern: str) -> Iterator[Path]:
        segs: list[str] = pattern.split(sep)
        for p in _glob_segments(self.__text, segs):
            yield Path(p)
