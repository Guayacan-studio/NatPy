"""io -- binary and text streams, in-memory and file-backed
(05-stdlib/modules.md's `io` row).

## Class hierarchy

CPython's `io` hierarchy, as real vtable-bearing NatPy classes (not
markers):

```
Reader[T], Writer[T]           -- abstract single-method interfaces
IO[T](Reader[T], Writer[T])    -- abstract read+write+seek+close interface
IOBase[T](IO[T])               -- abstract generic base every stream is-a
RawIOBase(IOBase[bytes])       -- abstract
BufferedIOBase(IOBase[bytes])  -- abstract
TextIOBase(IOBase[str])        -- abstract
FileIO(RawIOBase)              -- real, fopen-backed
BufferedReader(BufferedIOBase) -- real, wraps a RawIOBase, read-only
BufferedWriter(BufferedIOBase) -- real, wraps a RawIOBase, write-only
BufferedRandom(BufferedIOBase) -- real, wraps a RawIOBase, read+write
BytesIO(BufferedIOBase)        -- real, in-memory
TextIOWrapper(TextIOBase)      -- real, wraps a BufferedIOBase, codec + newline handling
StringIO(TextIOBase)           -- real, in-memory
```

`BufferedReader`/`BufferedWriter`/`BufferedRandom`/`TextIOWrapper` wrap an
already-open stream, not a path (`BufferedReader(FileIO(path, "rb"))`),
matching CPython's composition. `open()` builds that composition from a path
and a mode: `open(path, "r")` returns a `TextIOWrapper`, and
`open_binary(path, "rb")` the buffered binary stream. They are two functions
because a statically typed `open()` cannot return `TextIOWrapper` for `"r"`
and a byte stream for `"rb"` from one signature; `from io import open` gives
the CPython spelling for the text modes (the builtin `open` name itself is not
provided: `builtins` cannot import `io`).

## Real file I/O

`FileIO` is file-backed via `<cstdio>`'s `FILE*` API
(`fopen`/`fread`/`fwrite`/`fseek`/`ftell`/`fclose`, globally available in
every generated TU), storing the handle as an opaque `int` field. `FILE*`
rather than a raw POSIX fd for portability across MSVC/mingw/clang. libc
gives buffering for free, so the `Buffered*` wrappers just delegate.

`TextIOWrapper` wraps a `BufferedIOBase` and does its own encoding, newline
translation and line splitting (not the C library's text mode). *encoding*
is `utf-8` (the default on every platform), `ascii`, `latin-1` (the codecs
`str.encode`/`bytes.decode` know) or `utf-8-sig`; *errors* is a codec error
handler. *newline* is CPython's: `None` translates LF, CR and CR LF to LF
on read and LF to the platform line separator on write; `""` and the
three explicit terminators select the other behaviors (see the class docstring). **Reads are
line-based:** the first read drains the wrapped buffer, decodes it once and
splits it into lines in one linear native pass (`natpy_rt_split_lines`), so
`readline`/iteration cost the line's length, not the text's (`str` indexing
is linear on non-ASCII text, which made a character-at-a-time `readline`
quadratic). The consequences: the whole rest of the file is held decoded in
memory; `tell()` is exact at a line boundary and otherwise counts the
consumed text's encoded bytes; a stream that grows after the first read
delivers the new bytes on the next read once the cached lines are used up.
`sys.stdin`/`stdout`/`stderr` pass an LF `newline`: the C library's own
text-mode streams already translate, and translating twice would double it.

`_StdStream` (Wave 4) is a second concrete `RawIOBase`: a non-owning
wrapper over one of the process's three standard C `FILE*` streams
(`stdin`/`stdout`/`stderr`), used by `sys.py` to build
`sys.stdout`/`sys.stderr`/`sys.stdin` as real `TextIOWrapper`s. It never
`fopen`s or `fclose`s -- `close()` only flushes -- and reports
`seekable() == False`.

`OSError` and its lineage are real (`builtins.py`: `FileNotFoundError`,
`PermissionError`, `FileExistsError`, `IsADirectoryError`,
`NotADirectoryError`). A failed `fopen` classifies the real `errno`
(`ENOENT`/`EACCES`/`EEXIST` everywhere; `EISDIR`/`ENOTDIR` POSIX-only,
falling back to plain `OSError`) into the matching subclass through
`OSError`'s `(errno, strerror, filename=None)` constructor;
`.errno`/`.strerror`/`.filename` are inspectable and `str(e)` renders
`"[Errno N] strerror: 'path'"`. `strerror` text is platform/locale
dependent, so differential fixtures must assert `.errno`/the type, never
the message. A constructor cannot be `@overload`-declared in NatPy, so `.strerror` ends
up non-`None` even for a plain-message raise where CPython leaves it
`None`.

## In-memory streams (`BytesIO`/`StringIO`)

Thin wrappers around one buffer plus an integer cursor, built on
`bytearray`/`str` core operations, no `__emit_cpp__` glue. Every class in
the module supports `with` (`__enter__` returns `self`; `__exit__` closes
and never suppresses, `return False`).

Deviations from CPython (beyond the file-I/O ones above):

- **`UnsupportedOperation` derives from `OSError` alone**, not CPython's
  `class UnsupportedOperation(OSError, ValueError)` (NatPy is
  single-inheritance). `except OSError:` catches every "not supported on
  this stream" raise (`BufferedReader.write()`, `BufferedWriter.read()`,
  `fileno()`/`truncate()` where unsupported) on both engines; `except
  ValueError:` does not.
- **File-backed `truncate()` raises `UnsupportedOperation`** -- OS-level
  truncation needs the fd this module declines to expose.
  `BytesIO`/`StringIO.truncate` are real (no fd involved).
- **`BytesIO`/`StringIO.fileno()` raise `UnsupportedOperation`** since an
  in-memory buffer has no fd; file-backed classes have a real `fileno()`
  (`FileIO` via `fileno(FILE*)`/`_fileno(FILE*)`, the wrappers delegate).
- **Any operation on a closed stream raises `ValueError("I/O operation on
  closed file.")`**, matching CPython's message, for every class.
- **`StringIO.seek`/`write` are codepoint-indexed, not byte-indexed**,
  matching CPython's `io.StringIO`. `seek` whence 1/2 accept only a zero
  offset (`OSError` "Can't do nonzero cur-relative seeks" otherwise).
- **`StringIO` overwrite-in-place is a `str` slice-and-concatenate**
  (`before + s + after`), `O(n)` per write -- `str` has no mutable
  backing.
- **No buffer-protocol `readinto`/`getbuffer`.**

## `SEEK_SET`/`SEEK_CUR`/`SEEK_END`

Real module-level constants (`0`/`1`/`2`), matching `io.SEEK_SET`/...
including module identity. These spell `<cstdio>`'s object-like macros,
but the general reserved-identifier mangler (`cpp_safe_identifier`,
`src/codegen/type_mapping.cpp`) emits every module variable of that name
with a `_npy7` suffix, so an ordinary `SEEK_SET: int = 0` declaration is
all that is needed -- no `undef_capture`, no accessor. `seek()` accepts a
plain `whence` int and this module's own `seek()` methods pass
`SEEK_SET`/`SEEK_CUR`/`SEEK_END` by name.

There is no `SupportsWrite[str]`/`SupportsRead[str]` structural-typing
equivalent -- NatPy's `Protocol` is a no-op stub (`typing.py`), so
"file-like" parameters elsewhere in the stdlib are typed as the concrete
`StringIO`/`BytesIO` class.
"""
from __future__ import annotations

from abc import abstractmethod
from builtins import _PathLike as PathLike
from collections.abc import Iterator
from natpy import __cpp_include__, __emit_cpp__, __noexcept__


# CPython's `io.UnsupportedOperation` is `class UnsupportedOperation
# (OSError, ValueError)` -- multiple inheritance of two concrete classes,
# which `classes-inheritance.md`'s single-inheritance rule can't replicate.
# Derives from `OSError` alone, so `except OSError:` catches every "this
# operation isn't supported on this stream" raise below
# (`BufferedReader.write()`, `BufferedWriter.read()`, `fileno()`/
# `truncate()` where unsupported) like CPython, while `except ValueError:`
# does not.
class UnsupportedOperation(OSError):
    def __init__(self, msg: str) -> None:
        # `errno=None` -- OSError's own "plain message" constructor mode
        # (its class docstring), matching real CPython's `.errno`/
        # `.filename` staying `None` here and `str(e) == msg` exactly.
        super().__init__(None, msg)


# --- Abstract hierarchy ------------------------------------------------

class Reader[T]:
    @abstractmethod
    def read(self, size: int = -1) -> T: ...


class Writer[T]:
    @abstractmethod
    def write(self, data: T) -> int: ...


class IO[T](Reader[T], Writer[T]):
    @abstractmethod
    def __iter__(self) -> Iterator[T]: ...

    @abstractmethod
    def readline(self, size: int = -1) -> T: ...

    @abstractmethod
    def readlines(self, hint: int = -1) -> list[T]: ...

    @abstractmethod
    def close(self) -> None: ...

    @property
    @abstractmethod
    def closed(self) -> bool: ...

    @abstractmethod
    def seek(self, pos: int, whence: int = 0) -> int: ...

    @abstractmethod
    def tell(self) -> int: ...

    @abstractmethod
    def _check_closed(self) -> None: ...

    @abstractmethod
    def flush(self) -> None: ...

    @abstractmethod
    def readable(self) -> bool: ...

    @abstractmethod
    def writable(self) -> bool: ...

    @abstractmethod
    def seekable(self) -> bool: ...

    @abstractmethod
    def truncate(self, size: int | None = None) -> int: ...


class IOBase[T](IO[T]):
    """Abstract generic base every concrete stream in this module derives
    from (directly or through `RawIOBase`/`BufferedIOBase`/`TextIOBase`).
    Adds `__enter__`/`__exit__` over `IO[T]` -- context-manager support
    (`with FileIO(path, "rb") as f: ...`), matching real CPython's own
    file objects: `__enter__` returns `self`; `__exit__` closes the stream
    and never suppresses an exception (`return False`, matching CPython's
    real `IOBase.__exit__` exactly). Implemented once here, concretely
    (not abstract) -- every concrete leaf class already provides `close()`,
    so this dispatches to whichever one actually got constructed via
    ordinary virtual `close()` dispatch, with no need for each of
    `FileIO`/`BufferedReader`/`BufferedWriter`/`BufferedRandom`/`BytesIO`/
    `TextIOWrapper`/`StringIO` to redeclare it.

    `__enter__`'s declared return type is the abstract `IOBase[T]`, not the
    concrete receiver class -- NatPy has no `typing.Self`, and (unlike a
    generator method overriding an `Iterator[T]`-declared base, checker
    .cpp's `generator_adapts_to_interface`) there is no compiler-synthesized
    covariant-override mechanism for an ordinary method returning a
    smart-pointer-wrapped concrete subclass (`classes-inheritance.md`'s
    `type[C]` section: "C++ virtual functions cannot covariantly return a
    smart-pointer-wrapped concrete type"). A `with FileIO(...) as f:`
    target is therefore typed `IOBase[bytes]`, not `FileIO` -- every method
    on the abstract `Reader[T]`/`Writer[T]`/`IO[T]` surface (`read`/`write`/
    `seek`/`tell`/`close`/`closed`) still works on `f` (the whole point of
    this hierarchy), but a subclass-only member (`BytesIO.getvalue()`, say)
    does not. Code that needs both `with`-managed closing and a subclass-
    only member holds the concrete object in its own variable and enters
    it bare (`b = BytesIO(); with b: ...; b.getvalue()`), same as real
    CPython code that already has a reference to the resource."""

    def __enter__(self) -> IOBase[T]:
        return self

    def __exit__(self, exc_type: object | None, exc_value: object | None, traceback: object | None) -> None:
        self.close()

    # Shared defaults for the three capability-agnostic methods (module
    # docstring's newly-added method surface): `flush()` with nothing
    # underneath it to actually flush is just a closed-check (correct for
    # `BytesIO`/`StringIO`, overridden by every file-backed class to also
    # flush/delegate); `isatty()` is always `False` here since no stream
    # this module ever constructs can be a real controlling terminal
    # (`FileIO` only ever opens a named disk file via `fopen`, never a tty
    # device) -- not a shortcut, the honestly-correct answer for every
    # instance this module can produce; `fileno()`'s default (real for
    # `FileIO`/`BufferedReader`/`BufferedWriter`/`BufferedRandom`/
    # `TextIOWrapper`, which all override it below) raises
    # `UnsupportedOperation`, matching real CPython's `BytesIO`/
    # `StringIO.fileno()` exactly (message included).
    def flush(self) -> None:
        self._check_closed()

    def isatty(self) -> bool:
        self._check_closed()
        return False

    def fileno(self) -> int:
        self._check_closed()
        raise UnsupportedOperation("fileno")

    # `writelines` needs no per-`T` accumulator (unlike `readline`/
    # `readlines` below, which build a `T` up piece by piece and so need a
    # per-concrete-family implementation) -- it only ever *consumes* `T`
    # values through the already-generic `write`, so one implementation
    # here covers every class in the hierarchy. Matches real CPython: no
    # separator is added between elements, and the return value is `None`.
    def writelines(self, lines: list[T]) -> None:
        self._check_closed()
        for line in lines:
            self.write(line)


class RawIOBase(IOBase[bytes]):
    """Abstract base for unbuffered binary streams. `FileIO` is the one
    concrete implementation in this module."""

    def readline(self, size: int = -1) -> bytes:
        self._check_closed()
        result: bytearray = bytearray()
        while size < 0 or len(result) < size:
            chunk: bytes = self.read(1)
            if len(chunk) == 0:
                break
            result.append(chunk[0])
            if chunk[0] == 10:  # b"\n"
                break
        return bytes(result)

    def readlines(self, hint: int = -1) -> list[bytes]:
        lines: list[bytes] = []
        total: int = 0
        while True:
            line: bytes = self.readline()
            if len(line) == 0:
                break
            lines.append(line)
            total += len(line)
            if hint >= 0 and total >= hint:
                break
        return lines

    def __iter__(self) -> Iterator[bytes]:
        """Lines, as CPython's file objects iterate."""
        while True:
            line: bytes = self.readline()
            if len(line) == 0:
                break
            yield line

    # No `truncate()` default here (unlike BufferedIOBase's own, needed by
    # `BufferedReader`): `FileIO` is the *only* concrete class under this
    # base, and it always overrides `truncate()` with a real implementation
    # below -- an inherited default here would be permanently unreachable
    # dead code, not a fallback anything could actually hit.


class BufferedIOBase(IOBase[bytes]):
    """Abstract base for (possibly buffered) binary streams.
    `BufferedReader`/`BufferedWriter`/`BufferedRandom`/`BytesIO` all
    derive from this."""

    # Duplicated from RawIOBase rather than shared: the two are siblings,
    # both extending IOBase[bytes] directly, so single inheritance leaves
    # no shared concrete ancestor to hang this on.
    def readline(self, size: int = -1) -> bytes:
        self._check_closed()
        result: bytearray = bytearray()
        while size < 0 or len(result) < size:
            chunk: bytes = self.read(1)
            if len(chunk) == 0:
                break
            result.append(chunk[0])
            if chunk[0] == 10:  # b"\n"
                break
        return bytes(result)

    def readlines(self, hint: int = -1) -> list[bytes]:
        lines: list[bytes] = []
        total: int = 0
        while True:
            line: bytes = self.readline()
            if len(line) == 0:
                break
            lines.append(line)
            total += len(line)
            if hint >= 0 and total >= hint:
                break
        return lines

    def __iter__(self) -> Iterator[bytes]:
        """Lines, as CPython's file objects iterate."""
        while True:
            line: bytes = self.readline()
            if len(line) == 0:
                break
            yield line

    def truncate(self, size: int | None = None) -> int:
        # Real CPython raises `io.UnsupportedOperation("truncate")` for a
        # read-only stream's `truncate()` -- `BufferedReader` is the one
        # concrete class under this base that never overrides `truncate()`
        # (it wraps a read-only `RawIOBase`, so real OS-level truncation
        # can never apply), so this default serves it exactly.
        # `BufferedWriter`/`BufferedRandom` (writable, wrapping a real
        # `FileIO`) and `BytesIO` (no real OS file at all) all override
        # this with a genuine implementation below.
        self._check_closed()
        raise UnsupportedOperation("truncate")


class TextIOBase(IOBase[str]):
    """Abstract base for text streams. `TextIOWrapper`/`StringIO` derive
    from this."""

    def readline(self, size: int = -1) -> str:
        self._check_closed()
        chars: list[str] = []
        while size < 0 or len(chars) < size:
            ch: str = self.read(1)
            if len(ch) == 0:
                break
            chars.append(ch)
            if ch == "\n":
                break
        return "".join(chars)

    def readlines(self, hint: int = -1) -> list[str]:
        lines: list[str] = []
        total: int = 0
        while True:
            line: str = self.readline()
            if len(line) == 0:
                break
            lines.append(line)
            total += len(line)
            if hint >= 0 and total >= hint:
                break
        return lines

    def __iter__(self) -> Iterator[str]:
        """Lines, as CPython's file objects iterate."""
        while True:
            line: str = self.readline()
            if len(line) == 0:
                break
            yield line

    # No `truncate()` default here (see RawIOBase's identical comment):
    # both concrete classes under this base override it below
    # (`TextIOWrapper` delegates to its wrapped `_buffer`, `StringIO` has
    # a real in-memory implementation) -- an inherited default would be
    # permanently unreachable.


# --- Real file I/O: FILE*-based glue -------------------------------------
# `<cstdio>` is already globally included in every generated TU (see the
# module docstring) -- no `__cpp_include__` needed. The
# handle is an opaque `int` (`reinterpret_cast<int64_t>(FILE*)` and back)
# rather than a dedicated wrapper class, so every file-backed class below
# just needs one plain `int` field, no shared base-class state.

@__noexcept__
def _c_fopen(path: str, mode: str) -> int:
    return __emit_cpp__[int]("reinterpret_cast<int64_t>(std::fopen(path->c_str(), mode->c_str()))")


@__noexcept__
def _c_fclose(fp: int) -> None:
    __emit_cpp__("std::fclose(reinterpret_cast<FILE*>(fp));")


@__noexcept__
def _c_fflush(fp: int) -> None:
    __emit_cpp__("std::fflush(reinterpret_cast<FILE*>(fp));")


@__noexcept__
def _c_fseek(fp: int, offset: int, whence: int) -> int:
    return __emit_cpp__[int](
        "static_cast<int64_t>(std::fseek(reinterpret_cast<FILE*>(fp), "
        "static_cast<long>(offset), static_cast<int>(whence)))"
    )


@__noexcept__
def _c_ftell(fp: int) -> int:
    return __emit_cpp__[int]("static_cast<int64_t>(std::ftell(reinterpret_cast<FILE*>(fp)))")


def _c_fread_bytes(fp: int, n: int) -> bytes:
    """Reads exactly up to `n` bytes (`n` must already be non-negative --
    callers resolve a `read(-1)`-style "read everything" request via
    `_c_remaining_size` first, since this is also the size used to
    pre-size the read buffer)."""
    return __emit_cpp__[bytes]("""[&]() {
        std::vector<uint8_t> __buf(static_cast<size_t>(n));
        size_t __got = __buf.empty() ? 0 : std::fread(__buf.data(), 1, __buf.size(), reinterpret_cast<FILE*>(fp));
        __buf.resize(__got);
        return bytes::natpy_of(std::move(__buf));
    }()""")


@__noexcept__
def _c_fwrite_bytes(fp: int, data: bytes) -> int:
    return __emit_cpp__[int]("""
    [&]() -> int64_t {
        int64_t __n = static_cast<int64_t>(data->len());
        if (__n == 0) return 0;
        return static_cast<int64_t>(std::fwrite(&*data->begin(), 1, static_cast<size_t>(__n), reinterpret_cast<FILE*>(fp)));
    }()
    """)


def _c_remaining_size(fp: int, requested: int) -> int:
    """Resolves a `read(size)`-style `requested` argument to an exact byte
    count: `requested` unchanged if non-negative, else the number of bytes
    remaining from the current position to end-of-file (found by seeking
    to the end and back, `FILE*` has no direct "bytes remaining" query)."""
    if requested >= 0:
        return requested
    cur: int = _c_ftell(fp)
    _c_fseek(fp, 0, 2)
    end: int = _c_ftell(fp)
    _c_fseek(fp, cur, 0)
    return end - cur


# `<cerrno>` (`errno`/`ENOENT`/`EACCES`/`EEXIST`) -- needed to turn a
# failed `fopen`/`fseek` into the right real-CPython `OSError` subclass
# (`FileNotFoundError`/`PermissionError`/...) instead of a flat,
# always-`ValueError` substitution. These are captured via `undef_capture`
# (docs/04-compiler-internals/cpp-glue.md) so `errno`'s current *value* is
# reachable as a real accessor function (`natpy_captured_errno()`), from
# within this module's own TU: `errno` is a libc object-like macro (often
# `(*__errno_location())`), so an ordinary function body cannot just name
# it once `<cerrno>` is visible without the capture bracket. `<cstring>`
# (`std::strerror`, a real function, not a macro -- no capture needed) and
# `<natpy_rt/io_native.h>` (`ftruncate`/`_chsize_s`, real OS-level
# truncation, `FileIO.truncate()` below, behind its own internal platform
# `#ifdef` since neither platform's header exists on the other) round out
# this module's C++ glue needs.
#
# `SEEK_SET`/`SEEK_CUR`/`SEEK_END` need no such bracket: they are ordinary
# module-level variables, and the general reserved-identifier mangler
# (`cpp_safe_identifier`, `src/codegen/type_mapping.cpp`) emits every
# module variable spelled like a reserved C macro with a `_npy7` suffix, so
# `SEEK_SET: int = 0` below just works even though `<cstdio>` is ambient in
# every generated TU.
__cpp_include__("<cerrno>", undef_capture={"errno": int, "ENOENT": int, "EACCES": int, "EEXIST": int})
__cpp_include__("<cstring>")
__cpp_include__("<natpy_rt/io_native.h>")


# Real, usable constants -- matching real CPython's `io.SEEK_SET`/
# `SEEK_CUR`/`SEEK_END` (themselves a re-export of `os.SEEK_*`) in both
# value and module. The C++ spelling is mangled (`SEEK_SET_npy7`, ...) by
# the reserved-identifier mangler; the Python-visible name is unchanged.
SEEK_SET: int = 0
SEEK_CUR: int = 1
SEEK_END: int = 2


@__noexcept__
def _c_errno() -> int:
    return __emit_cpp__[int]("natpy_captured_errno()")


@__noexcept__
def _c_strerror(err: int) -> str:
    return __emit_cpp__[str]("NatPy::rt::natpy_make_ref<str>(std::string(std::strerror(static_cast<int>(err))))")


@__noexcept__
def _c_errno_enoent() -> int:
    return __emit_cpp__[int]("natpy_captured_ENOENT()")


@__noexcept__
def _c_errno_eacces() -> int:
    return __emit_cpp__[int]("natpy_captured_EACCES()")


@__noexcept__
def _c_errno_eexist() -> int:
    return __emit_cpp__[int]("natpy_captured_EEXIST()")


# `EISDIR`/`ENOTDIR` are POSIX-only -- not guaranteed to even exist as
# macros on every platform this project targets (MSVC's UCRT does not
# define them) -- so, unlike `ENOENT`/`EACCES`/`EEXIST`/`errno` above,
# these two stay hand-rolled with an `#ifdef` existence guard rather than
# an `undef_capture` entry: `undef_capture` has no notion of "this symbol
# might not exist on every platform" -- referencing an absent macro in a
# generated accessor body would be a hard compile error there, not a
# graceful fallback. Each returns the sentinel `-1` (never a real errno
# value) when the platform has no such code at all.
@__noexcept__
def _c_errno_eisdir() -> int:
    return __emit_cpp__[int]("""
    [&]() -> int64_t {
#ifdef EISDIR
        return static_cast<int64_t>(EISDIR);
#else
        return INT64_C(-1);
#endif
    }()
    """)


@__noexcept__
def _c_errno_enotdir() -> int:
    return __emit_cpp__[int]("""
    [&]() -> int64_t {
#ifdef ENOTDIR
        return static_cast<int64_t>(ENOTDIR);
#else
        return INT64_C(-1);
#endif
    }()
    """)


# `fileno(FILE*)` (POSIX/glibc/macOS libc, declared in `<cstdio>` itself,
# no extra header needed there) / `_fileno(FILE*)` (MSVC/mingw's UCRT,
# likewise declared in `<cstdio>`/`<stdio.h>` directly -- Microsoft's own
# docs list `<stdio.h>` as `_fileno`'s required header, not `<io.h>`) --
# both spellings are already reachable through the `<cstdio>` this module
# has globally available (module docstring), so recovering a real OS file
# descriptor from an already-open `FILE*` needs no platform-specific
# header at all, only the platform-specific *name*.
@__noexcept__
def _c_fileno(fp: int) -> int:
    return __emit_cpp__[int]("""
    [&]() -> int64_t {
#ifdef _WIN32
        return static_cast<int64_t>(_fileno(reinterpret_cast<FILE*>(fp)));
#else
        return static_cast<int64_t>(fileno(reinterpret_cast<FILE*>(fp)));
#endif
    }()
    """)


@__noexcept__
def _c_ftruncate(fd: int, size: int) -> bool:
    return __emit_cpp__[bool]("NatPy::rt::natpy_ftruncate(static_cast<int>(fd), static_cast<int64_t>(size))")


@__noexcept__
def _c_split_lines(text: str, mode: int, lines: list[str], lengths: list[int]) -> None:
    """Appends *text* split into lines (terminators kept) to *lines* and each line's
    source byte length to *lengths*; *mode* is `natpy_rt_split_lines`'s."""
    __emit_cpp__("""
    {
        std::vector<std::string> __pieces;
        std::vector<int64_t> __sources;
        NatPy::rt::natpy_rt_split_lines(text->bytes(), static_cast<int>(mode), __pieces, __sources);
        for (size_t __i = 0; __i < __pieces.size(); ++__i) {
            lines->append(NatPy::rt::natpy_make_ref<str>(std::move(__pieces[__i])));
            lengths->append(__sources[__i]);
        }
    }
    """)


@__noexcept__
def _c_replace_newlines(text: str, terminator: str) -> str:
    return __emit_cpp__[str](
        "NatPy::rt::natpy_make_ref<str>(NatPy::rt::natpy_rt_replace_newlines(text->bytes(), terminator->bytes()))"
    )


@__noexcept__
def _os_linesep() -> str:
    return __emit_cpp__[str]("""
    [&]() -> NatPy::rt::Ref<str> {
#ifdef _WIN32
        return NatPy::rt::natpy_make_ref<str>(std::string("\\r\\n"));
#else
        return NatPy::rt::natpy_make_ref<str>(std::string("\\n"));
#endif
    }()
    """)


def _is_utf8_sig(name: str) -> bool:
    key: str = name.lower().replace("_", "-")
    return key == "utf-8-sig" or key == "utf8-sig"


# `stdin`/`stdout`/`stderr` are object-like macros in every generated TU
# (`<cstdio>` is ambient). This module does NOT `undef_capture` them (only
# `SEEK_*`/`errno`/... above), so they are still live here and this
# accessor can name them directly -- `which` is 0 (stdin) / 1 (stdout) /
# 2 (stderr). Consumers that need a *module-level* name spelled
# `stdout`/`stderr`/`stdin` (i.e. `sys.py`) must capture-and-`#undef`
# them on their own side; they can still reach the real `FILE*` through
# this function because its body is compiled in `io`'s TU.
@__noexcept__
def _c_std_fp(which: int) -> int:
    return __emit_cpp__[int]("""
    [&]() -> int64_t {
        if (which == 0) return reinterpret_cast<int64_t>(stdin);
        if (which == 1) return reinterpret_cast<int64_t>(stdout);
        return reinterpret_cast<int64_t>(stderr);
    }()
    """)


def _raise_for_open_failure(path: str, mode: str) -> None:
    """Classifies the just-failed `fopen(path, mode)`'s `errno` into the
    matching real `OSError` subclass, through the same structured
    `(errno, strerror, filename)` constructor real CPython's own `OSError`
    family uses -- `.errno`/`.strerror`/`.filename` are real, inspectable
    attributes now, and `str(e)` renders the real `"[Errno N] strerror:
    'path'"` shape. `strerror`'s exact text is platform/locale-dependent
    (`std::strerror` output), so a differential fixture must assert
    `.errno`/the exception type, never the message verbatim."""
    err: int = _c_errno()
    reason: str = _c_strerror(err)
    if err == _c_errno_enoent():
        raise FileNotFoundError(err, reason, path)
    if err == _c_errno_eacces():
        raise PermissionError(err, reason, path)
    if err == _c_errno_eexist():
        raise FileExistsError(err, reason, path)
    eisdir: int = _c_errno_eisdir()
    if eisdir >= 0 and err == eisdir:
        raise IsADirectoryError(err, reason, path)
    enotdir: int = _c_errno_enotdir()
    if enotdir >= 0 and err == enotdir:
        raise NotADirectoryError(err, reason, path)
    raise OSError(err, reason, path)


def _open_or_raise(path: str, mode: str) -> int:
    fp: int = _c_fopen(path, mode)
    if fp == 0:
        _raise_for_open_failure(path, mode)
    return fp


# `FileIO.readable()`/`writable()` (module docstring's newly-added method
# surface) need to answer from the `fopen`-style mode string alone --
# there is no portable way to query an already-open `FILE*` for which mode
# it was opened with. Not a full parse of every real CPython/`fopen` mode
# corner case (`"rb+"` vs `"r+b"`, `"x"` exclusive-creation, ...) -- just
# the two substrings that decide each answer, which is all this module's
# own mode strings (`"rb"`, `"wb"`, `"ab"`, `"r+b"`, ...) ever need.
def _mode_readable(mode: str) -> bool:
    return ("r" in mode) or ("+" in mode)


def _mode_writable(mode: str) -> bool:
    return ("w" in mode) or ("a" in mode) or ("+" in mode)


# --- FileIO --------------------------------------------------------------

class FileIO(RawIOBase):
    """A real, unbuffered binary stream over an OS file, opened with a raw
    `fopen`-style mode string (`"rb"`, `"wb"`, `"r+b"`, `"ab"`, ...)."""

    _fp: int
    _closed: bool
    _readable: bool
    _writable: bool

    def __init__(self, path: str, mode: str = "rb") -> None:
        self._fp = _open_or_raise(path, mode)
        self._closed = False
        self._readable = _mode_readable(mode)
        self._writable = _mode_writable(mode)

    def _check_closed(self) -> None:
        if self._closed:
            raise ValueError("I/O operation on closed file.")

    @property
    def closed(self) -> bool:
        return self._closed

    def close(self) -> None:
        if not self._closed:
            _c_fclose(self._fp)
            self._closed = True

    def tell(self) -> int:
        self._check_closed()
        return _c_ftell(self._fp)

    def seek(self, pos: int, whence: int = 0) -> int:
        self._check_closed()
        if _c_fseek(self._fp, pos, whence) != 0:
            # A real OS-level seek failure (bad whence, seek on a pipe,
            # ...) -- real CPython raises `OSError` here, not `ValueError`
            # (structured via the same `(errno, strerror)` constructor as
            # a failed `fopen`, since `fseek` sets `errno` on failure
            # identically).
            err: int = _c_errno()
            raise OSError(err, _c_strerror(err))
        return _c_ftell(self._fp)

    def read(self, size: int = -1) -> bytes:
        self._check_closed()
        return _c_fread_bytes(self._fp, _c_remaining_size(self._fp, size))

    def write(self, data: bytes) -> int:
        self._check_closed()
        return _c_fwrite_bytes(self._fp, data)

    def flush(self) -> None:
        self._check_closed()
        _c_fflush(self._fp)

    def readable(self) -> bool:
        self._check_closed()
        return self._readable

    def writable(self) -> bool:
        self._check_closed()
        return self._writable

    def seekable(self) -> bool:
        self._check_closed()
        return True

    def fileno(self) -> int:
        self._check_closed()
        return _c_fileno(self._fp)

    def truncate(self, size: int | None = None) -> int:
        self._check_closed()
        # CPython checks writability itself before touching the OS
        # (`"File not open for writing"`, not a generic `errno`-derived
        # message), rather than letting `ftruncate`/`_chsize_s` fail with
        # some fd-related errno.
        if not self._writable:
            raise UnsupportedOperation("File not open for writing")
        new_size: int
        if size is not None:
            new_size = size
        else:
            new_size = _c_ftell(self._fp)
        # Any write already made through this `FILE*` must reach the OS
        # before `ftruncate`/`_chsize_s` (which operate on the fd directly,
        # bypassing libc's own buffer) can see it.
        _c_fflush(self._fp)
        fd: int = _c_fileno(self._fp)
        if not _c_ftruncate(fd, new_size):
            err: int = _c_errno()
            raise OSError(err, _c_strerror(err))
        return new_size


# --- _StdStream ---------------------------------------------------------
# A `RawIOBase` over one of the three process-owned standard C `FILE*`
# streams. Unlike `FileIO` it does not `fopen` a path and does not own the
# handle: `close()` flushes but never `fclose`s the real stream (matching
# CPython, where `sys.stdout.close()` at exit is effectively harmless).
# `sys.py` composes `sys.stdout`/`sys.stderr`/`sys.stdin` as
# `TextIOWrapper(BufferedWriter(_StdStream(...)))` over this, so
# `isinstance(sys.stdout, io.TextIOWrapper)` holds exactly as in CPython.

class _StdStream(RawIOBase):
    """`which` is 0 (stdin), 1 (stdout), or 2 (stderr)."""

    _fp: int
    _which: int
    _closed: bool

    def __init__(self, which: int) -> None:
        self._which = which
        self._fp = _c_std_fp(which)
        self._closed = False

    def _check_closed(self) -> None:
        if self._closed:
            raise ValueError("I/O operation on closed file.")

    @property
    def closed(self) -> bool:
        return self._closed

    def close(self) -> None:
        # Never fclose a process-owned stream; just flush.
        if not self._closed:
            if self._which != 0:
                _c_fflush(self._fp)
            self._closed = True

    def tell(self) -> int:
        self._check_closed()
        return _c_ftell(self._fp)

    def seek(self, pos: int, whence: int = 0) -> int:
        self._check_closed()
        _c_fseek(self._fp, pos, whence)
        return _c_ftell(self._fp)

    def read(self, size: int = -1) -> bytes:
        self._check_closed()
        if size >= 0:
            return _c_fread_bytes(self._fp, size)
        # "read everything": a standard stream is not seekable, so the
        # `FileIO` remaining-size trick does not apply -- loop to EOF.
        out: bytearray = bytearray()
        while True:
            chunk: bytes = _c_fread_bytes(self._fp, 8192)
            if len(chunk) == 0:
                break
            out += chunk
        return bytes(out)

    def write(self, data: bytes) -> int:
        self._check_closed()
        return _c_fwrite_bytes(self._fp, data)

    def flush(self) -> None:
        self._check_closed()
        if self._which != 0:
            _c_fflush(self._fp)

    def readable(self) -> bool:
        self._check_closed()
        return self._which == 0

    def writable(self) -> bool:
        self._check_closed()
        return self._which != 0

    def seekable(self) -> bool:
        self._check_closed()
        return False

    def fileno(self) -> int:
        self._check_closed()
        return _c_fileno(self._fp)

    def truncate(self, size: int | None = None) -> int:
        self._check_closed()
        raise UnsupportedOperation("truncate")


# --- BufferedReader / BufferedWriter / BufferedRandom --------------------
# Each *wraps* an already-open `RawIOBase` (in practice, a `FileIO`) rather
# than opening its own `FILE*` from a path -- matching CPython's
# `BufferedReader(raw)`/`BufferedWriter(raw)`/`BufferedRandom(raw)`
# composition (`io.BufferedReader("path")` raises `AttributeError` in
# CPython; it is not a path-taking constructor). `close()` closes the
# wrapped raw stream too,
# matching CPython's default `closefd=True` behavior. `FILE*` already
# gives real libc-level buffering for free, so there is no separate
# NatPy-level buffering layer to add on top of the wrapped raw stream's
# own `read`/`write`/`seek`/`tell`.

class BufferedReader(BufferedIOBase):
    """A real, read-only binary stream wrapping a `RawIOBase` (typically a
    `FileIO(path, "rb")`). `readline` reads ahead in blocks, so a file iterates by lines without a raw read per
    byte; `tell`/`seek` account for the bytes read ahead and not yet handed out."""

    _raw: RawIOBase
    _closed: bool
    # `_ahead[_ahead_pos:]` came from `_raw` but has not been handed out: the stream is that far behind `_raw`.
    _ahead: bytes
    _ahead_pos: int

    def __init__(self, raw: RawIOBase) -> None:
        self._raw = raw
        self._closed = False
        self._ahead = b""
        self._ahead_pos = 0

    def _check_closed(self) -> None:
        if self._closed:
            raise ValueError("I/O operation on closed file.")

    def _buffered(self) -> int:
        return len(self._ahead) - self._ahead_pos

    @property
    def closed(self) -> bool:
        return self._closed

    def close(self) -> None:
        if not self._closed:
            self._raw.close()
            self._closed = True

    def tell(self) -> int:
        self._check_closed()
        return self._raw.tell() - self._buffered()

    def seek(self, pos: int, whence: int = 0) -> int:
        self._check_closed()
        target: int = pos - self._buffered() if whence == SEEK_CUR else pos
        result: int = self._raw.seek(target, whence)
        self._ahead = b""
        self._ahead_pos = 0
        return result

    def read(self, size: int = -1) -> bytes:
        self._check_closed()
        held: int = self._buffered()
        if size >= 0 and size <= held:
            out: bytes = self._ahead[self._ahead_pos:self._ahead_pos + size]
            self._ahead_pos += size
            return out
        if held == 0:
            return self._raw.read(size)
        head: bytes = self._ahead[self._ahead_pos:]
        self._ahead = b""
        self._ahead_pos = 0
        if size < 0:
            return head + self._raw.read(-1)
        return head + self._raw.read(size - held)

    def readline(self, size: int = -1) -> bytes:
        self._check_closed()
        parts: list[bytes] = []
        got: int = 0
        while size < 0 or got < size:
            if self._ahead_pos >= len(self._ahead):
                chunk: bytes = self._raw.read(8192)
                if len(chunk) == 0:
                    break
                self._ahead = chunk
                self._ahead_pos = 0
            limit: int = len(self._ahead)
            if size >= 0 and self._ahead_pos + (size - got) < limit:
                limit = self._ahead_pos + (size - got)
            newline: int = self._ahead.find(10, self._ahead_pos, limit)
            end: int = limit if newline < 0 else newline + 1
            parts.append(self._ahead[self._ahead_pos:end])
            got += end - self._ahead_pos
            self._ahead_pos = end
            if newline >= 0:
                break
        return b"".join(parts)

    def write(self, data: bytes) -> int:
        # Matches real CPython exactly: `io.BufferedReader.write()` raises
        # `io.UnsupportedOperation("write")`.
        raise UnsupportedOperation("write")

    def flush(self) -> None:
        self._check_closed()
        self._raw.flush()

    def readable(self) -> bool:
        self._check_closed()
        return True

    def writable(self) -> bool:
        self._check_closed()
        return False

    def seekable(self) -> bool:
        self._check_closed()
        return True

    def fileno(self) -> int:
        self._check_closed()
        return self._raw.fileno()


class BufferedWriter(BufferedIOBase):
    """A real, write-only binary stream wrapping a `RawIOBase` (typically a
    `FileIO(path, "wb")`)."""

    _raw: RawIOBase
    _closed: bool

    def __init__(self, raw: RawIOBase) -> None:
        self._raw = raw
        self._closed = False

    def _check_closed(self) -> None:
        if self._closed:
            raise ValueError("I/O operation on closed file.")

    @property
    def closed(self) -> bool:
        return self._closed

    def close(self) -> None:
        if not self._closed:
            self._raw.close()
            self._closed = True

    def tell(self) -> int:
        self._check_closed()
        return self._raw.tell()

    def seek(self, pos: int, whence: int = 0) -> int:
        self._check_closed()
        return self._raw.seek(pos, whence)

    def read(self, size: int = -1) -> bytes:
        # Matches real CPython exactly: `io.BufferedWriter.read()` raises
        # `io.UnsupportedOperation("read")`.
        raise UnsupportedOperation("read")

    def write(self, data: bytes) -> int:
        self._check_closed()
        return self._raw.write(data)

    def flush(self) -> None:
        self._check_closed()
        self._raw.flush()

    def readable(self) -> bool:
        self._check_closed()
        return False

    def writable(self) -> bool:
        self._check_closed()
        return True

    def seekable(self) -> bool:
        self._check_closed()
        return True

    def fileno(self) -> int:
        self._check_closed()
        return self._raw.fileno()

    def truncate(self, size: int | None = None) -> int:
        self._check_closed()
        return self._raw.truncate(size)


class BufferedRandom(BufferedIOBase):
    """A real, read+write binary stream wrapping a `RawIOBase` (typically a
    `FileIO(path, "r+b")`)."""

    _raw: RawIOBase
    _closed: bool

    def __init__(self, raw: RawIOBase) -> None:
        self._raw = raw
        self._closed = False

    def _check_closed(self) -> None:
        if self._closed:
            raise ValueError("I/O operation on closed file.")

    @property
    def closed(self) -> bool:
        return self._closed

    def close(self) -> None:
        if not self._closed:
            self._raw.close()
            self._closed = True

    def tell(self) -> int:
        self._check_closed()
        return self._raw.tell()

    def seek(self, pos: int, whence: int = 0) -> int:
        self._check_closed()
        return self._raw.seek(pos, whence)

    def read(self, size: int = -1) -> bytes:
        self._check_closed()
        return self._raw.read(size)

    def write(self, data: bytes) -> int:
        self._check_closed()
        return self._raw.write(data)

    def flush(self) -> None:
        self._check_closed()
        self._raw.flush()

    def readable(self) -> bool:
        self._check_closed()
        return True

    def writable(self) -> bool:
        self._check_closed()
        return True

    def seekable(self) -> bool:
        self._check_closed()
        return True

    def fileno(self) -> int:
        self._check_closed()
        return self._raw.fileno()

    def truncate(self, size: int | None = None) -> int:
        self._check_closed()
        return self._raw.truncate(size)


# --- BytesIO --------------------------------------------------------------

class BytesIO(BufferedIOBase):
    """In-memory binary stream over a `bytearray` buffer plus a cursor."""

    _buf: bytearray
    _pos: int
    _closed: bool

    def __init__(self, initial_bytes: bytes | None = None) -> None:
        self._buf = bytearray()
        if initial_bytes is not None:
            for b in initial_bytes:
                self._buf.append(b)
        self._pos = 0
        self._closed = False

    def _check_closed(self) -> None:
        if self._closed:
            raise ValueError("I/O operation on closed file.")

    @property
    def closed(self) -> bool:
        return self._closed

    def close(self) -> None:
        self._closed = True

    def tell(self) -> int:
        self._check_closed()
        return self._pos

    def seek(self, pos: int, whence: int = 0) -> int:
        self._check_closed()
        new_pos: int
        if whence == SEEK_SET:      # absolute
            new_pos = pos
        elif whence == SEEK_CUR:    # relative to current position
            new_pos = self._pos + pos
        elif whence == SEEK_END:    # relative to end of buffer
            new_pos = len(self._buf) + pos
        else:
            raise ValueError("unsupported whence value")
        if new_pos < 0:
            raise ValueError(f"negative seek value {new_pos}")
        self._pos = new_pos
        return self._pos

    def write(self, data: bytes) -> int:
        self._check_closed()
        n: int = len(data)
        # Seeking past the end and then writing pads the gap with zero
        # bytes, matching real CPython's BytesIO behavior.
        if self._pos > len(self._buf):
            pad: int = self._pos - len(self._buf)
            i: int = 0
            while i < pad:
                self._buf.append(0)
                i += 1
        i = 0
        while i < n:
            if self._pos < len(self._buf):
                self._buf[self._pos] = data[i]
            else:
                self._buf.append(data[i])
            self._pos += 1
            i += 1
        return n

    def read(self, size: int = -1) -> bytes:
        self._check_closed()
        buf_len: int = len(self._buf)
        end: int
        if size < 0 or self._pos + size > buf_len:
            end = buf_len
        else:
            end = self._pos + size
        result: bytearray = bytearray()
        if self._pos < end:
            i: int = self._pos
            while i < end:
                result.append(self._buf[i])
                i += 1
            self._pos = end
        return bytes(result)

    def readline(self, size: int = -1) -> bytes:
        """Up to and including the next `b"\\n"`, found in one scan (BufferedIOBase's generic version reads a byte
        at a time through `read(1)`)."""
        self._check_closed()
        buf_len: int = len(self._buf)
        if self._pos >= buf_len:
            return b""
        end: int = self._buf.find(10, self._pos)
        if end < 0:
            end = buf_len
        else:
            end += 1
        if size >= 0 and self._pos + size < end:
            end = self._pos + size
        line: bytes = bytes(self._buf[self._pos:end])
        self._pos = end
        return line

    def getvalue(self) -> bytes:
        self._check_closed()
        return bytes(self._buf)

    def readable(self) -> bool:
        self._check_closed()
        return True

    def writable(self) -> bool:
        self._check_closed()
        return True

    def seekable(self) -> bool:
        self._check_closed()
        return True

    def truncate(self, size: int | None = None) -> int:
        self._check_closed()
        new_size: int
        if size is not None:
            new_size = size
        else:
            new_size = self._pos
        if new_size < 0:
            raise ValueError(f"negative size value {new_size}")
        if new_size < len(self._buf):
            new_buf: bytearray = bytearray()
            i: int = 0
            while i < new_size:
                new_buf.append(self._buf[i])
                i += 1
            self._buf = new_buf
        return new_size


# --- TextIOWrapper --------------------------------------------------------

class TextIOWrapper(TextIOBase):
    """A real text stream wrapping a `BufferedIOBase` (typically a
    `BufferedReader`/`BufferedWriter`/`BufferedRandom` over a `FileIO`, or
    a `BytesIO` for in-memory text), matching real CPython's own
    composition (`io.TextIOWrapper(buffer)`).

    *encoding* is one of the codecs `str.encode`/`bytes.decode` know
    (`utf-8` -- the default --, `ascii`, `latin-1`) or `utf-8-sig` (UTF-8
    that drops a leading byte-order mark when reading and writes one first
    when writing); *errors* is their error handler (`"strict"` by default).
    *newline* is CPython's: `None` (the default) translates `"\\n"`, `"\\r"`
    and `"\\r\\n"` to `"\\n"` when reading and `"\\n"` to the platform line
    separator when writing; `""` splits lines on all three but returns them
    untouched and writes `"\\n"` as is; `"\\n"`, `"\\r"` and `"\\r\\n"` split on
    that terminator only and, when writing, turn `"\\n"` into it (`"\\n"`
    itself is a no-op).

    Reading is line-based: the first `read`/`readline`/iteration drains the
    wrapped buffer, decodes it once and splits it into lines (a linear pass,
    `<natpy_rt/io_native.h>`), and every later read serves from that list --
    `str` has no incremental decode state and indexing non-ASCII text is
    linear, so a character-at-a-time `readline` over one big string would
    be quadratic. `tell()` is exact at a line boundary; inside a line it
    counts the consumed text's encoded bytes."""

    _buffer: BufferedIOBase
    _closed: bool
    _encoding: str
    _errors: str
    _bom: bool
    _read_mode: int
    _write_newline: str
    # Decoded lines already pulled out of `_buffer` and not yet fully served; `_index` is the next one.
    # `_lengths[i]` is the number of bytes line `i` took in the buffer (they differ from the encoded line
    # only when `newline=None` rewrote a `"\r\n"`), and `_base` the buffer offset of line 0.
    _lines: list[str]
    _lengths: list[int]
    _index: int
    # The sum of `_lengths[:_index]`, kept as lines are served so `tell()` does not add them up again each call.
    _served: int
    _base: int
    # What is left of a line cut short by `read(size)`/`readline(size)`, served before `_lines[_index]`.
    _head: str
    _head_source: int
    _bom_written: bool

    def __init__(
        self,
        buffer: BufferedIOBase,
        encoding: str | None = None,
        errors: str | None = None,
        newline: str | None = None,
        line_buffering: bool = False,
        write_through: bool = False,
    ) -> None:
        self._buffer = buffer
        self._closed = False
        self._encoding = "utf-8"
        if encoding is not None:
            self._encoding = encoding
        self._errors = "strict"
        if errors is not None:
            self._errors = errors
        self._bom = False
        if _is_utf8_sig(self._encoding):
            self._bom = True
            self._encoding = "utf-8"
        # Fail on an unknown codec or handler now, as CPython's constructor does.
        "".encode(self._encoding, self._errors)
        self._read_mode = 4
        self._write_newline = _os_linesep()
        if newline is not None:
            if newline == "":
                self._read_mode = 1
                self._write_newline = "\n"
            elif newline == "\n":
                self._read_mode = 0
                self._write_newline = "\n"
            elif newline == "\r":
                self._read_mode = 2
                self._write_newline = "\r"
            elif newline == "\r\n":
                self._read_mode = 3
                self._write_newline = "\r\n"
            else:
                raise ValueError("illegal newline value: " + newline)
        self._lines = []
        self._lengths = []
        self._index = 0
        self._served = 0
        self._base = 0
        self._head = ""
        self._head_source = 0
        self._bom_written = False

    @property
    def encoding(self) -> str:
        """The codec name, `"utf-8"` for `utf-8-sig` too (see `reconfigure`-less deviation in the module docs)."""
        return self._encoding

    @property
    def errors(self) -> str:
        return self._errors

    def _check_closed(self) -> None:
        if self._closed:
            raise ValueError("I/O operation on closed file.")

    @property
    def closed(self) -> bool:
        return self._closed

    def close(self) -> None:
        if not self._closed:
            self._buffer.close()
            self._closed = True

    def _cache_empty(self) -> bool:
        return self._head == "" and self._index >= len(self._lines)

    def _drop_cache(self) -> None:
        self._lines = []
        self._lengths = []
        self._index = 0
        self._served = 0
        self._head = ""
        self._head_source = 0

    def tell(self) -> int:
        self._check_closed()
        if self._cache_empty():
            return self._buffer.tell()
        consumed: int = self._served
        if self._head != "":
            # `_head` is the unread tail of line `_index - 1`; its source length is what is left of it.
            consumed -= self._head_source
        return self._base + consumed

    def seek(self, pos: int, whence: int = 0) -> int:
        self._check_closed()
        self._drop_cache()
        if whence == 1 and pos != 0:
            raise UnsupportedOperation("can't do nonzero cur-relative seeks")
        if whence == 2 and pos != 0:
            raise UnsupportedOperation("can't do nonzero end-relative seeks")
        return self._buffer.seek(pos, whence)

    def _load(self) -> None:
        """Replace the (fully served) line cache with the buffer's remaining content, decoded and split."""
        self._drop_cache()
        if self._buffer.seekable():
            self._base = self._buffer.tell()
        else:
            self._base = 0
        raw: bytes = self._buffer.read(-1)
        if len(raw) == 0:
            return
        text: str = raw.decode(self._encoding, self._errors)
        if self._bom and self._base == 0 and text.startswith(chr(0xFEFF)):
            text = text[1:]
            self._base = 3
        _c_split_lines(text, self._read_mode, self._lines, self._lengths)

    def _next_line(self) -> str:
        if self._head != "":
            rest: str = self._head
            self._head = ""
            self._head_source = 0
            return rest
        if self._index >= len(self._lines):
            self._load()
            if len(self._lines) == 0:
                return ""
        line: str = self._lines[self._index]
        if self._index < len(self._lengths):
            self._served += self._lengths[self._index]
        self._index += 1
        return line

    def _push_back(self, rest: str, source_length: int) -> None:
        self._head = rest
        self._head_source = source_length

    def readline(self, size: int = -1) -> str:
        self._check_closed()
        line: str = self._next_line()
        if size >= 0 and len(line) > size:
            self._push_back(line[size:], len(line[size:].encode(self._encoding, self._errors)))
            return line[:size]
        return line

    def read(self, size: int = -1) -> str:
        self._check_closed()
        parts: list[str] = []
        total: int = 0
        while size < 0 or total < size:
            line: str = self._next_line()
            if line == "":
                break
            if size >= 0 and total + len(line) > size:
                keep: int = size - total
                self._push_back(line[keep:], len(line[keep:].encode(self._encoding, self._errors)))
                parts.append(line[:keep])
                total = size
                break
            parts.append(line)
            total += len(line)
        return "".join(parts)

    def write(self, data: str) -> int:
        self._check_closed()
        if not self._cache_empty():
            # Writing after reading: the logical position is the unread text's, not the buffer's.
            logical: int = self.tell()
            self._drop_cache()
            self._buffer.seek(logical, 0)
        text: str = data
        if self._write_newline != "\n":
            text = _c_replace_newlines(text, self._write_newline)
        encoded: bytes = text.encode(self._encoding, self._errors)
        if self._bom and not self._bom_written and len(encoded) > 0:
            self._bom_written = True
            if self._buffer.tell() == 0:
                encoded = b"\xef\xbb\xbf" + encoded
        self._buffer.write(encoded)
        return len(data)

    def flush(self) -> None:
        self._check_closed()
        self._buffer.flush()

    def readable(self) -> bool:
        self._check_closed()
        return self._buffer.readable()

    def writable(self) -> bool:
        self._check_closed()
        return self._buffer.writable()

    def seekable(self) -> bool:
        self._check_closed()
        return self._buffer.seekable()

    def fileno(self) -> int:
        self._check_closed()
        return self._buffer.fileno()

    def truncate(self, size: int | None = None) -> int:
        self._check_closed()
        return self._buffer.truncate(size)


# --- StringIO --------------------------------------------------------------

class StringIO(TextIOBase):
    """In-memory text stream over a `str` buffer plus a codepoint cursor. Text written at the end of the buffer
    queues in `_tail` (`_tail_len` codepoints) and is joined into `_buf` once, when something reads or edits the
    middle: appending to an immutable `str` copies all of it, so a stream written in many small pieces would be
    quadratic in its size."""

    _buf: str
    _pos: int
    _closed: bool
    _tail: list[str]
    _tail_len: int

    def __init__(self, initial_value: str = "") -> None:
        self._buf = initial_value
        self._pos = 0
        self._closed = False
        self._tail = []
        self._tail_len = 0

    def _settle(self) -> None:
        """Join the queued writes into `_buf`."""
        if len(self._tail) != 0:
            self._tail.insert(0, self._buf)
            self._buf = "".join(self._tail)
            self._tail.clear()
            self._tail_len = 0

    def _check_closed(self) -> None:
        if self._closed:
            raise ValueError("I/O operation on closed file.")

    @property
    def closed(self) -> bool:
        return self._closed

    def close(self) -> None:
        self._closed = True

    def tell(self) -> int:
        self._check_closed()
        return self._pos

    def seek(self, pos: int, whence: int = 0) -> int:
        self._check_closed()
        new_pos: int
        if whence == SEEK_SET:      # absolute
            new_pos = pos
        elif whence == SEEK_CUR or whence == SEEK_END:
            # CPython's io.StringIO -- unlike BytesIO -- only allows
            # SEEK_CUR/SEEK_END with a zero offset; any nonzero
            # relative-to-current/end seek raises `OSError` there
            # (inherited from its text-stream base class, never overridden
            # by StringIO).
            if pos != 0:
                raise OSError(None, "Can't do nonzero cur-relative seeks")
            new_pos = self._pos if whence == SEEK_CUR else len(self._buf) + self._tail_len
        else:
            raise ValueError("unsupported whence value")
        if new_pos < 0:
            raise ValueError(f"negative seek value {new_pos}")
        self._pos = new_pos
        return self._pos

    def write(self, data: str) -> int:
        self._check_closed()
        n: int = len(data)
        buf_len: int = len(self._buf) + self._tail_len
        if self._pos == buf_len:
            self._tail.append(data)
            self._tail_len += n
            self._pos += n
            return n
        self._settle()
        if self._pos >= buf_len:
            # Seeking past the end and then writing pads the gap with NUL
            # characters, matching real CPython's StringIO behavior.
            self._buf = self._buf + "\x00" * (self._pos - buf_len) + data
        else:
            before: str = self._buf[0:self._pos]
            tail_start: int = self._pos + n
            after: str = self._buf[tail_start:buf_len] if tail_start < buf_len else ""
            self._buf = before + data + after
        self._pos += n
        return n

    def read(self, size: int = -1) -> str:
        self._check_closed()
        self._settle()
        buf_len: int = len(self._buf)
        end: int
        if size < 0 or self._pos + size > buf_len:
            end = buf_len
        else:
            end = self._pos + size
        result: str = self._buf[self._pos:end] if self._pos < end else ""
        if self._pos < end:
            self._pos = end
        return result

    def readline(self, size: int = -1) -> str:
        """Up to and including the next `"\\n"`, found in one scan (TextIOBase's generic version reads a character at
        a time and grows the line by concatenation)."""
        self._check_closed()
        self._settle()
        buf_len: int = len(self._buf)
        if self._pos >= buf_len:
            return ""
        end: int = self._buf.find("\n", self._pos)
        if end < 0:
            end = buf_len
        else:
            end += 1
        if size >= 0 and self._pos + size < end:
            end = self._pos + size
        line: str = self._buf[self._pos:end]
        self._pos = end
        return line

    def getvalue(self) -> str:
        self._check_closed()
        self._settle()
        return self._buf

    def readable(self) -> bool:
        self._check_closed()
        return True

    def writable(self) -> bool:
        self._check_closed()
        return True

    def seekable(self) -> bool:
        self._check_closed()
        return True

    def truncate(self, size: int | None = None) -> int:
        self._check_closed()
        new_size: int
        if size is not None:
            new_size = size
        else:
            new_size = self._pos
        if new_size < 0:
            raise ValueError(f"negative size value {new_size}")
        self._settle()
        if new_size < len(self._buf):
            self._buf = self._buf[0:new_size]
        return new_size


# --- open ------------------------------------------------------------------

def _split_mode(mode: str) -> tuple[str, bool, bool]:
    """Parse an `open()` mode: (kind `"r"`/`"w"`/`"a"`/`"x"`, plus, binary). `U` is accepted and ignored,
    as CPython (before 3.11) did; anything else, a repeated letter or `b` with `t` is `ValueError`."""
    kind: str = ""
    plus: bool = False
    binary: bool = False
    text: bool = False
    seen: str = ""
    for ch in mode:
        if ch in seen:
            raise ValueError("invalid mode: '" + mode + "'")
        seen = seen + ch
        if ch == "r" or ch == "w" or ch == "a" or ch == "x":
            if kind != "":
                raise ValueError("must have exactly one of create/read/write/append mode")
            kind = ch
        elif ch == "+":
            plus = True
        elif ch == "b":
            binary = True
        elif ch == "t":
            text = True
        elif ch == "U":
            pass
        else:
            raise ValueError("invalid mode: '" + mode + "'")
    if kind == "":
        raise ValueError("Must have exactly one of create/read/write/append mode and at most one plus")
    if binary and text:
        raise ValueError("can't have text and binary mode at once")
    return (kind, plus, binary)


def _open_stream(path: str, kind: str, plus: bool) -> BufferedIOBase:
    """The buffered binary stream `open()` builds a text wrapper on: a `BufferedReader` for `"r"`, a
    `BufferedWriter` for `"w"`/`"a"`/`"x"`, a `BufferedRandom` when *plus*. `"x"` fails with
    `FileExistsError` when *path* exists."""
    base: str = kind
    if kind == "x":
        probe: int = _c_fopen(path, "rb")
        if probe != 0:
            _c_fclose(probe)
            raise FileExistsError(_c_errno_eexist(), "File exists", path)
        base = "w"
    fmode: str = base + ("+" if plus else "") + "b"
    raw: FileIO = FileIO(path, fmode)
    if base == "a":
        # the C library reports position 0 for a fresh append stream until the first write; CPython's `open`
        # positions at the end, which `tell()` (and the BOM decision of `utf-8-sig`) rely on
        raw.seek(0, SEEK_END)
    if plus:
        return BufferedRandom(raw)
    if base == "r":
        return BufferedReader(raw)
    return BufferedWriter(raw)


def open(
    file: PathLike,
    mode: str = "r",
    buffering: int = -1,
    encoding: str | None = None,
    errors: str | None = None,
    newline: str | None = None,
) -> TextIOWrapper:
    """Open *file* as a text stream (`TextIOWrapper`), CPython's `open(file, mode, ...)` for the text modes:
    `"r"` (default), `"w"`, `"a"`, `"x"`, with `"+"` for read+write and an optional `"t"`. *encoding*,
    *errors* and *newline* are `TextIOWrapper`'s (UTF-8 and universal newlines by default). The result is a
    context manager (`with open(path) as f:`) and iterates its lines.

    **Deviations:** a binary mode (`"b"`) is `ValueError` -- one entry point cannot return `TextIOWrapper`
    for `"r"` and a byte stream for `"rb"` in a statically typed language, so binary files use
    `open_binary()`; `buffering=0` (unbuffered text) is `ValueError` as in CPython and any other
    *buffering* is accepted and ignored (libc buffers); there are no `closefd`/`opener` parameters.
    Failures raise the `OSError` subclass for the errno (`FileNotFoundError`, `PermissionError`,
    `IsADirectoryError`, `FileExistsError`, ...). Bound to the builtin's name with `from io import open`."""
    parsed: tuple[str, bool, bool] = _split_mode(mode)
    if parsed[2]:
        raise ValueError("open() opens text files; use io.open_binary() for binary mode '" + mode + "'")
    if buffering == 0:
        raise ValueError("can't have unbuffered text I/O")
    stream: BufferedIOBase = _open_stream(file.__fspath__(), parsed[0], parsed[1])
    try:
        return TextIOWrapper(stream, encoding, errors, newline)
    except Exception:
        stream.close()
        raise


def open_binary(file: PathLike, mode: str = "rb", buffering: int = -1) -> BufferedIOBase:
    """Open *file* as a binary stream: a `BufferedReader` (`"r"`/`"rb"`), a `BufferedWriter`
    (`"w"`/`"a"`/`"x"`, with or without `"b"`) or a `BufferedRandom` (`"+"`). The binary counterpart of
    `open()` -- CPython's `open(file, "rb")` -- returning the common `BufferedIOBase` interface."""
    parsed: tuple[str, bool, bool] = _split_mode(mode)
    if "t" in mode:
        raise ValueError("open_binary() opens binary files; use io.open() for text mode '" + mode + "'")
    return _open_stream(file.__fspath__(), parsed[0], parsed[1])
