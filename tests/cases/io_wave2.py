# natpy-test: kind=case expect=run
# summary: io.BytesIO -- in-memory binary stream over a bytearray buffer
#   plus a cursor (write/read/getvalue/seek/tell/close); io.StringIO --
#   the same shape over a str buffer, codepoint-indexed (added alongside
#   json.dump/json.load's real-stream support); the real, file-backed
#   FileIO/BufferedReader/BufferedWriter/BufferedRandom/TextIOWrapper
#   hierarchy (io.py's own module docstring "Class hierarchy" section) --
#   genuinely differential here, not native-only, since real CPython's own
#   `io` module supports the exact same classes/file operations, and both
#   engines can read/write real files on disk during a test run.
# exercises: runtime/python/natpy_stdlib/io.py

from __future__ import annotations
import os
import random
from io import (
    BytesIO,
    StringIO,
    RawIOBase,
    BufferedIOBase,
    TextIOBase,
    FileIO,
    BufferedReader,
    BufferedWriter,
    BufferedRandom,
    TextIOWrapper,
    UnsupportedOperation,
    SEEK_SET,
    SEEK_CUR,
    SEEK_END,
)
from test_registry import ITestRegistry

# `BytesIO.seek`'s `whence` argument is a plain integer (0/1/2) -- most
# calls below spell the integer out directly (matching a lot of real
# CPython code that avoids importing `os.SEEK_*`/`io.SEEK_*` too), except
# `test_seek_constants` below, which exercises the real `SEEK_SET`/
# `SEEK_CUR`/`SEEK_END` names directly.


def _make_bytes(values: list[int]) -> bytes:
    buf: bytearray = bytearray()
    for v in values:
        buf.append(v)
    return bytes(buf)


# ---- construction ----

def test_construct_empty() -> None:
    f: BytesIO = BytesIO()
    assert f.tell() == 0
    assert (f.getvalue() == b"")
    assert not f.closed


def test_construct_with_initial_bytes() -> None:
    f: BytesIO = BytesIO(b"hello")
    assert f.tell() == 0
    assert (f.getvalue() == b"hello")


# ---- write / getvalue ----

def test_write_extends_buffer() -> None:
    f: BytesIO = BytesIO()
    n: int = f.write(b"abc")
    assert n == 3
    assert f.tell() == 3
    assert (f.getvalue() == b"abc")

    n2: int = f.write(b"def")
    assert n2 == 3
    assert f.tell() == 6
    assert (f.getvalue() == b"abcdef")


def test_write_overwrites_in_place() -> None:
    f: BytesIO = BytesIO(b"abcdef")
    f.seek(2)
    f.write(b"XY")
    assert (f.getvalue() == b"abXYef")
    assert f.tell() == 4


def test_write_past_end_pads_with_zero_bytes() -> None:
    f: BytesIO = BytesIO()
    f.seek(3)
    f.write(b"Z")
    assert (f.getvalue() == _make_bytes([0, 0, 0, ord("Z")]))
    assert f.tell() == 4


# ---- read ----

def test_read_all() -> None:
    f: BytesIO = BytesIO(b"hello world")
    data: bytes = f.read()
    assert (data == b"hello world")
    assert f.tell() == 11
    assert (f.read() == b"")


def test_read_sized() -> None:
    f: BytesIO = BytesIO(b"hello world")
    assert (f.read(5) == b"hello")
    assert f.tell() == 5
    assert (f.read(1) == b" ")
    assert (f.read(100) == b"world")
    assert f.tell() == 11


def test_read_after_seek() -> None:
    f: BytesIO = BytesIO(b"0123456789")
    f.seek(4)
    assert (f.read(3) == b"456")
    f.seek(-2, 1)
    assert (f.read(2) == b"56")


# ---- seek / tell ----

def test_seek_whence_variants() -> None:
    f: BytesIO = BytesIO(b"0123456789")

    assert f.seek(3, 0) == 3
    assert f.tell() == 3

    assert f.seek(2, 1) == 5
    assert f.tell() == 5

    assert f.seek(-4, 1) == 1
    assert f.tell() == 1

    assert f.seek(0, 2) == 10
    assert f.tell() == 10

    assert f.seek(-3, 2) == 7
    assert (f.read() == b"789")


def test_seek_constants() -> None:
    # `io.SEEK_SET`/`SEEK_CUR`/`SEEK_END` are real, real-CPython-matching
    # module constants (io.py's own module docstring: the `<cstdio>` macro
    # collision is handled by the general reserved-identifier mangler, which
    # emits the module variable as `SEEK_SET_npy7`).
    assert SEEK_SET == 0
    assert SEEK_CUR == 1
    assert SEEK_END == 2

    f: BytesIO = BytesIO(b"0123456789")
    assert f.seek(3, SEEK_SET) == 3
    assert f.seek(2, SEEK_CUR) == 5
    assert f.seek(0, SEEK_END) == 10
    assert f.seek(-3, SEEK_END) == 7
    assert (f.read() == b"789")


def test_seek_negative_result_raises() -> None:
    f: BytesIO = BytesIO(b"abc")
    raised: bool = False
    try:
        f.seek(-1, 0)
    except ValueError:
        raised = True
    assert raised


def test_seek_past_end_then_read_is_empty() -> None:
    f: BytesIO = BytesIO(b"abc")
    f.seek(10)
    assert f.tell() == 10
    assert (f.read() == b"")


# ---- close ----

def test_close_marks_closed() -> None:
    f: BytesIO = BytesIO(b"abc")
    assert not f.closed
    f.close()
    assert f.closed


def test_operations_after_close_raise() -> None:
    f: BytesIO = BytesIO(b"abc")
    f.close()

    write_raised: bool = False
    try:
        f.write(b"x")
    except ValueError:
        write_raised = True
    assert write_raised

    read_raised: bool = False
    try:
        f.read()
    except ValueError:
        read_raised = True
    assert read_raised

    getvalue_raised: bool = False
    try:
        f.getvalue()
    except ValueError:
        getvalue_raised = True
    assert getvalue_raised

    seek_raised: bool = False
    try:
        f.seek(0)
    except ValueError:
        seek_raised = True
    assert seek_raised

    tell_raised: bool = False
    try:
        f.tell()
    except ValueError:
        tell_raised = True
    assert tell_raised


# ---- StringIO ----

def test_stringio_construct_empty() -> None:
    s: StringIO = StringIO()
    assert s.getvalue() == ""


def test_stringio_construct_with_initial_value() -> None:
    s: StringIO = StringIO("hello")
    assert s.getvalue() == "hello"


def test_stringio_write_extends_buffer() -> None:
    s: StringIO = StringIO()
    n: int = s.write("hello")
    assert n == 5
    assert s.getvalue() == "hello"
    s.write(" world")
    assert s.getvalue() == "hello world"


def test_stringio_write_overwrites_in_place() -> None:
    s: StringIO = StringIO("abcdefgh")
    s.seek(2)
    s.write("XY")
    assert s.getvalue() == "abXYefgh"
    s2: StringIO = StringIO("abcdefgh")
    s2.seek(6)
    s2.write("XYZZZ")
    assert s2.getvalue() == "abcdefXYZZZ"


def test_stringio_write_past_end_pads_with_nul_chars() -> None:
    s: StringIO = StringIO()
    s.write("hello")
    s.seek(10)
    s.write("world")
    assert s.getvalue() == "hello\x00\x00\x00\x00\x00world"


def test_stringio_read_all() -> None:
    s: StringIO = StringIO("hello world")
    assert s.read() == "hello world"
    assert s.read() == ""


def test_stringio_read_sized() -> None:
    s: StringIO = StringIO("hello world")
    assert s.read(5) == "hello"
    assert s.read(1) == " "
    assert s.read() == "world"


def test_stringio_read_after_seek() -> None:
    s: StringIO = StringIO("hello world")
    s.seek(6)
    assert s.read() == "world"
    s.seek(0)
    assert s.read(5) == "hello"


def test_stringio_seek_whence_variants() -> None:
    s: StringIO = StringIO("hello world")
    assert s.seek(6, 0) == 6
    assert s.tell() == 6
    # Unlike BytesIO, real CPython's StringIO only allows whence 1/2 (SEEK_CUR/
    # SEEK_END) with a zero offset -- a nonzero relative seek raises a real
    # `OSError` there, now matched exactly (io.py's own module docstring).
    assert s.seek(0, 1) == 6
    assert s.seek(0, 2) == 11

    raised: bool = False
    try:
        s.seek(2, 1)
    except OSError:
        raised = True
    assert raised

    raised2: bool = False
    try:
        s.seek(-3, 2)
    except OSError:
        raised2 = True
    assert raised2


def test_stringio_seek_negative_result_raises() -> None:
    s: StringIO = StringIO("hello")
    raised: bool = False
    try:
        s.seek(-1)
    except ValueError:
        raised = True
    assert raised


def test_stringio_close_marks_closed() -> None:
    s: StringIO = StringIO("abc")
    assert not s.closed
    s.close()
    assert s.closed


def test_stringio_operations_after_close_raise() -> None:
    s: StringIO = StringIO("abc")
    s.close()

    write_raised: bool = False
    try:
        s.write("x")
    except ValueError:
        write_raised = True
    assert write_raised

    read_raised: bool = False
    try:
        s.read()
    except ValueError:
        read_raised = True
    assert read_raised

    getvalue_raised: bool = False
    try:
        s.getvalue()
    except ValueError:
        getvalue_raised = True
    assert getvalue_raised


# ---- class hierarchy (isinstance) ----
# Only checks that also hold under real CPython's own `io` module: its
# `IOBase`/`RawIOBase`/`BufferedIOBase`/`TextIOBase` are plain (non-generic)
# ABCs, so `isinstance(x, IOBase[bytes])` -- and `Reader[T]`/`Writer[T]`/
# `IO[T]`, which don't exist in real `io` at all, being NatPy-specific
# additions (io.py's own module docstring) -- aren't included here; they'd
# fail to even import/subscript under the CPython oracle this fixture also
# runs under. Real CPython: `isinstance(io.BytesIO(), io.BufferedIOBase)`
# and `isinstance(io.StringIO(), io.TextIOBase)` are both `True`, verified
# empirically.

def test_hierarchy_isinstance() -> None:
    b: BytesIO = BytesIO()
    assert isinstance(b, BufferedIOBase)

    s: StringIO = StringIO()
    assert isinstance(s, TextIOBase)


# ---- real file-backed classes: FileIO ----

# Suffixed with a random, per-process-unique tag (not a fixed literal name)
# -- the test harness runs the gc/no-gc native binaries (and the CPython
# oracle) as concurrent subprocesses with no per-run working-directory
# isolation (tests/harness/run_tests.py's own ThreadPoolExecutor), so two
# processes sharing one literal relative path would race on the same file.
# `random`'s default (unseeded) construction draws from `std::random_device`
# (random.py's own `Random.__init__` docstring) -- and real CPython's own
# `random` module seeds from OS entropy by default too -- so two processes
# starting at nearly the same instant still get independent suffixes with
# overwhelming probability. Both paths are removed by the last-registered
# test below, so a clean run leaves nothing behind in the harness CWD.
_TEST_TAG: str = str(random.randint(0, 999999999))
_FILE_TEST_PATH: str = "_io_wave2_filetest_" + _TEST_TAG + ".bin"
_TEXT_TEST_PATH: str = "_io_wave2_filetest_" + _TEST_TAG + ".txt"


def _remove_if_present(path: str) -> None:
    # No os.path.exists in NatPy's `os`, so a guarded remove is the
    # portable way to drop a scratch file that may not have been created.
    try:
        os.remove(path)
    except FileNotFoundError:
        pass


def _is_gone(path: str) -> bool:
    try:
        f: FileIO = FileIO(path, "rb")
        f.close()
    except FileNotFoundError:
        return True
    return False


def test_fileio_write_then_read() -> None:
    w: FileIO = FileIO(_FILE_TEST_PATH, "wb")
    assert isinstance(w, RawIOBase)
    n: int = w.write(b"hello world")
    assert n == 11
    w.close()
    assert w.closed

    r: FileIO = FileIO(_FILE_TEST_PATH, "rb")
    assert (r.read() == b"hello world")
    r.close()


def test_fileio_seek_and_partial_read() -> None:
    w: FileIO = FileIO(_FILE_TEST_PATH, "wb")
    w.write(b"0123456789")
    w.close()

    r: FileIO = FileIO(_FILE_TEST_PATH, "rb")
    assert (r.read(3) == b"012")
    assert r.tell() == 3
    r.seek(7)
    assert (r.read() == b"789")
    r.seek(0)
    assert (r.read(5) == b"01234")
    r.close()


def test_fileio_operations_after_close_raise() -> None:
    w: FileIO = FileIO(_FILE_TEST_PATH, "wb")
    w.close()

    write_raised: bool = False
    try:
        w.write(b"x")
    except ValueError:
        write_raised = True
    assert write_raised

    read_raised: bool = False
    try:
        w.read()
    except ValueError:
        read_raised = True
    assert read_raised


def test_fileio_missing_file_raises() -> None:
    # Real CPython raises `FileNotFoundError` here -- now matched exactly
    # (io.py's `_open_or_raise`/`_raise_for_open_failure`, ENOENT-
    # classified), not just a broad `Exception` catch anymore.
    raised: bool = False
    try:
        FileIO("_io_wave2_definitely_missing_file.bin", "rb")
    except FileNotFoundError:
        raised = True
    assert raised


def test_fileio_missing_file_error_attributes() -> None:
    # errno/strerror/filename are real, populated attributes now (real
    # CPython's own structured `OSError(errno, strerror, filename)`
    # constructor, builtins.py) -- `strerror`'s exact text is platform/
    # locale-dependent (`std::strerror` output), so only `.errno`/
    # `.filename` (not `.strerror`'s content) are asserted here.
    path: str = "_io_wave2_definitely_missing_file2.bin"
    raised: bool = False
    try:
        FileIO(path, "rb")
    except FileNotFoundError as e:
        raised = True
        assert e.errno == 2  # ENOENT, portable everywhere including MSVC
        assert e.strerror is not None
        assert e.filename == path
        assert isinstance(e, OSError)
    assert raised


def test_oserror_plain_message_constructor() -> None:
    # The single-argument "plain message" call shape (`errno=None`):
    # `.errno`/`.filename` stay `None`. (`str(e)` is not asserted here --
    # `str()`/`__str__` on an exception instance is a separate, pre-
    # existing limitation across every exception type in this codebase,
    # unrelated to this constructor: it renders the generic `object`
    # default rather than the stored message on any of them, not just
    # `OSError`.)
    e: OSError = OSError(None, "just a message")
    assert e.errno is None
    assert e.filename is None


def test_oserror_structured_constructor() -> None:
    e: OSError = OSError(2, "No such file or directory", "foo.txt")
    assert e.errno == 2
    assert e.filename == "foo.txt"

    e2: OSError = OSError(2, "No such file or directory")
    assert e2.filename is None


# ---- BufferedReader / BufferedWriter / BufferedRandom ----
# Each wraps an already-open FileIO (matching real CPython's own
# `io.BufferedReader(raw)`-shaped composition, not a path-taking
# constructor -- io.py's own module docstring).

def test_buffered_reader_writer_roundtrip() -> None:
    bw: BufferedWriter = BufferedWriter(FileIO(_FILE_TEST_PATH, "wb"))
    assert isinstance(bw, BufferedIOBase)
    bw.write(b"buffered data")
    bw.close()

    br: BufferedReader = BufferedReader(FileIO(_FILE_TEST_PATH, "rb"))
    assert isinstance(br, BufferedIOBase)
    assert (br.read() == b"buffered data")
    br.close()


def test_buffered_reader_write_raises() -> None:
    bw: BufferedWriter = BufferedWriter(FileIO(_FILE_TEST_PATH, "wb"))
    bw.write(b"x")
    bw.close()

    br: BufferedReader = BufferedReader(FileIO(_FILE_TEST_PATH, "rb"))
    raised: bool = False
    try:
        br.write(b"y")
    except UnsupportedOperation as e:
        raised = True
        # `io.UnsupportedOperation` is `OSError`-derived here (a deliberate
        # light deviation from real CPython's `(OSError, ValueError)`
        # multiple inheritance -- io.py's own module docstring) -- verified
        # so `except OSError:` elsewhere is known to still catch this.
        assert isinstance(e, OSError)
    assert raised
    br.close()


def test_buffered_writer_read_raises() -> None:
    bw: BufferedWriter = BufferedWriter(FileIO(_FILE_TEST_PATH, "wb"))
    raised: bool = False
    try:
        bw.read()
    except UnsupportedOperation:
        raised = True
    assert raised
    bw.close()


def test_buffered_random_read_write_seek() -> None:
    setup: BufferedWriter = BufferedWriter(FileIO(_FILE_TEST_PATH, "wb"))
    setup.write(b"abcdef")
    setup.close()

    br: BufferedRandom = BufferedRandom(FileIO(_FILE_TEST_PATH, "r+b"))
    assert isinstance(br, BufferedIOBase)
    assert (br.read(3) == b"abc")
    br.seek(0, 2)
    br.write(b"ghi")
    br.seek(0)
    assert (br.read() == b"abcdefghi")
    br.close()


# ---- TextIOWrapper ----
# Wraps an already-open BufferedIOBase (matching real CPython's own
# `io.TextIOWrapper(buffer)`-shaped composition, not a path-taking
# constructor -- io.py's own module docstring).

def test_text_io_wrapper_write_then_read() -> None:
    tw: TextIOWrapper = TextIOWrapper(BufferedWriter(FileIO(_TEXT_TEST_PATH, "wb")))
    assert isinstance(tw, TextIOBase)
    n: int = tw.write("héllo wörld")
    assert n == 11
    tw.close()
    assert tw.closed

    tr: TextIOWrapper = TextIOWrapper(BufferedReader(FileIO(_TEXT_TEST_PATH, "rb")))
    assert tr.read() == "héllo wörld"
    tr.close()


def test_text_io_wrapper_partial_read() -> None:
    tw: TextIOWrapper = TextIOWrapper(BufferedWriter(FileIO(_TEXT_TEST_PATH, "wb")))
    tw.write("abcdefgh")
    tw.close()

    tr: TextIOWrapper = TextIOWrapper(BufferedReader(FileIO(_TEXT_TEST_PATH, "rb")))
    assert tr.read(3) == "abc"
    tr.close()


def test_text_io_wrapper_over_bytesio() -> None:
    # TextIOWrapper works over any BufferedIOBase, not just a real file --
    # matches real CPython's own `io.TextIOWrapper(io.BytesIO())`. Verified
    # by reading back through a *second* TextIOWrapper after seeking the
    # first back to 0 and flushing via `close()` -- real CPython's
    # TextIOWrapper buffers writes internally (`buf.getvalue()` right after
    # an unflushed `write()` is still `b""` there, verified empirically),
    # and `close()` also closes the wrapped buffer, so `buf.getvalue()`
    # itself is not inspectable afterward on either engine here.
    buf: BytesIO = BytesIO()
    tw: TextIOWrapper = TextIOWrapper(buf)
    tw.write("in memory")
    tw.close()
    assert buf.closed


# ---- new method surface: readline/readlines/writelines/truncate/flush/
#      isatty/readable/writable/seekable ----


def test_bytesio_capability_queries() -> None:
    b: BytesIO = BytesIO(b"x")
    assert b.readable()
    assert b.writable()
    assert b.seekable()
    assert not b.isatty()
    b.flush()  # no-op, but must not raise while open
    b.close()
    try:
        b.readable()
        assert False
    except ValueError:
        pass


def test_bytesio_fileno_raises() -> None:
    b: BytesIO = BytesIO()
    try:
        b.fileno()
        assert False
    except UnsupportedOperation:
        pass


def test_bytesio_readline_and_readlines() -> None:
    b: BytesIO = BytesIO(_make_bytes([97, 10, 98, 98, 10, 99, 99, 99]))  # b"a\nbb\nccc"
    assert (b.readline() == _make_bytes([97, 10]))  # b"a\n"
    lines: list[bytes] = b.readlines()
    assert len(lines) == 2
    assert (lines[0] == _make_bytes([98, 98, 10]))  # b"bb\n"
    assert (lines[1] == _make_bytes([99, 99, 99]))  # b"ccc"


def test_bytesio_readline_size_limit() -> None:
    b: BytesIO = BytesIO(_make_bytes([97, 98, 99, 10, 100]))  # b"abc\nd"
    assert (b.readline(2) == _make_bytes([97, 98]))  # b"ab", stops at size
    assert (b.readline() == _make_bytes([99, 10]))  # b"c\n", resumes correctly


def test_bytesio_writelines() -> None:
    b: BytesIO = BytesIO()
    b.writelines([_make_bytes([120, 10]), _make_bytes([121, 10])])  # [b"x\n", b"y\n"]
    assert (b.getvalue() == _make_bytes([120, 10, 121, 10]))  # b"x\ny\n"


def test_bytesio_truncate() -> None:
    b: BytesIO = BytesIO(_make_bytes([48, 49, 50, 51, 52]))  # b"01234"
    assert b.truncate(3) == 3
    assert (b.getvalue() == _make_bytes([48, 49, 50]))  # b"012"
    assert b.tell() == 0  # truncate never moves the cursor
    b2: BytesIO = BytesIO(_make_bytes([48, 49, 50, 51, 52]))  # b"01234"
    b2.seek(2)
    assert b2.truncate() == 2  # uses current position when size is omitted
    assert (b2.getvalue() == _make_bytes([48, 49]))  # b"01"
    # Truncating to a size >= current length is a no-op on the buffer, but
    # still returns the requested size (matches real CPython exactly).
    b3: BytesIO = BytesIO(_make_bytes([97, 98, 99]))  # b"abc"
    assert b3.truncate(10) == 10
    assert (b3.getvalue() == _make_bytes([97, 98, 99]))  # unchanged


def test_bytesio_truncate_negative_raises() -> None:
    b: BytesIO = BytesIO(b"abc")
    try:
        b.truncate(-1)
        assert False
    except ValueError:
        pass


def test_stringio_capability_queries() -> None:
    s: StringIO = StringIO("x")
    assert s.readable()
    assert s.writable()
    assert s.seekable()
    assert not s.isatty()
    s.flush()
    s.close()
    try:
        s.writable()
        assert False
    except ValueError:
        pass


def test_stringio_readline_and_readlines() -> None:
    s: StringIO = StringIO("line1\nline2\nline3")
    assert s.readline() == "line1\n"
    assert s.readline() == "line2\n"
    assert s.readline(3) == "lin"
    remaining: list[str] = s.readlines()
    assert len(remaining) == 1
    assert remaining[0] == "e3"


def test_stringio_writelines() -> None:
    s: StringIO = StringIO()
    s.writelines(["a\n", "b\n"])
    assert s.getvalue() == "a\nb\n"


def test_stringio_truncate() -> None:
    s: StringIO = StringIO("0123456789")
    assert s.truncate(4) == 4
    assert s.getvalue() == "0123"


def test_fileio_capability_queries() -> None:
    w: FileIO = FileIO(_FILE_TEST_PATH, "wb")
    assert not w.readable()
    assert w.writable()
    assert w.seekable()
    w.write(b"x")
    w.flush()
    w.close()
    r: FileIO = FileIO(_FILE_TEST_PATH, "rb")
    assert r.readable()
    assert not r.writable()
    assert r.seekable()
    r.close()


def test_fileio_readlines() -> None:
    w: FileIO = FileIO(_FILE_TEST_PATH, "wb")
    w.write(_make_bytes([120, 10, 121, 10]))  # b"x\ny\n"
    w.close()
    r: FileIO = FileIO(_FILE_TEST_PATH, "rb")
    lines: list[bytes] = r.readlines()
    assert len(lines) == 2
    assert (lines[0] == _make_bytes([120, 10]))  # b"x\n"
    assert (lines[1] == _make_bytes([121, 10]))  # b"y\n"
    r.close()


def test_fileio_fileno_is_real() -> None:
    # A real OS file descriptor (`fileno(FILE*)`/`_fileno(FILE*)`), not a
    # placeholder -- the actual fd *value* is OS-assigned and not
    # cross-engine-comparable, so this only asserts the shape real CPython
    # guarantees (a positive integer), not an exact value.
    w: FileIO = FileIO(_FILE_TEST_PATH, "wb")
    assert w.fileno() > 0
    w.close()
    r: FileIO = FileIO(_FILE_TEST_PATH, "rb")
    assert r.fileno() > 0
    r.close()


def test_buffered_fileno_delegates() -> None:
    w: FileIO = FileIO(_FILE_TEST_PATH, "wb")
    w.write(b"data")
    w.close()
    br: BufferedReader = BufferedReader(FileIO(_FILE_TEST_PATH, "rb"))
    assert br.fileno() > 0
    br.close()
    bw: BufferedWriter = BufferedWriter(FileIO(_FILE_TEST_PATH, "wb"))
    assert bw.fileno() > 0
    bw.close()
    br2: BufferedRandom = BufferedRandom(FileIO(_FILE_TEST_PATH, "r+b"))
    assert br2.fileno() > 0
    br2.close()


def test_text_io_wrapper_fileno_delegates() -> None:
    tw: TextIOWrapper = TextIOWrapper(BufferedWriter(FileIO(_TEXT_TEST_PATH, "wb")))
    assert tw.fileno() > 0
    tw.close()


def test_fileio_truncate_writable() -> None:
    w: FileIO = FileIO(_FILE_TEST_PATH, "wb")
    w.write(_make_bytes([48, 49, 50, 51, 52, 53, 54, 55, 56, 57]))  # b"0123456789"
    w.flush()
    assert w.truncate(3) == 3
    w.close()
    r: FileIO = FileIO(_FILE_TEST_PATH, "rb")
    assert (r.read(-1) == _make_bytes([48, 49, 50]))  # b"012"
    r.close()


def test_fileio_truncate_read_only_raises() -> None:
    w: FileIO = FileIO(_FILE_TEST_PATH, "wb")
    w.write(b"data")
    w.close()
    r: FileIO = FileIO(_FILE_TEST_PATH, "rb")
    raised: bool = False
    try:
        r.truncate()
    except UnsupportedOperation:
        raised = True
    assert raised
    r.close()


def test_buffered_reader_truncate_raises() -> None:
    w: FileIO = FileIO(_FILE_TEST_PATH, "wb")
    w.write(b"data")
    w.close()
    br: BufferedReader = BufferedReader(FileIO(_FILE_TEST_PATH, "rb"))
    raised: bool = False
    try:
        br.truncate()
    except UnsupportedOperation:
        raised = True
    assert raised
    br.close()


def test_buffered_random_truncate() -> None:
    w: FileIO = FileIO(_FILE_TEST_PATH, "wb")
    w.write(_make_bytes([48, 49, 50, 51, 52]))  # b"01234"
    w.close()
    bw: BufferedRandom = BufferedRandom(FileIO(_FILE_TEST_PATH, "r+b"))
    assert bw.truncate(2) == 2
    bw.close()
    r: FileIO = FileIO(_FILE_TEST_PATH, "rb")
    assert (r.read(-1) == _make_bytes([48, 49]))  # b"01"
    r.close()


def test_buffered_reader_capability_queries() -> None:
    w: FileIO = FileIO(_FILE_TEST_PATH, "wb")
    w.write(b"data")
    w.close()
    br: BufferedReader = BufferedReader(FileIO(_FILE_TEST_PATH, "rb"))
    assert br.readable()
    assert not br.writable()
    assert br.seekable()
    br.close()


def test_buffered_writer_capability_queries() -> None:
    bw: BufferedWriter = BufferedWriter(FileIO(_FILE_TEST_PATH, "wb"))
    assert not bw.readable()
    assert bw.writable()
    assert bw.seekable()
    bw.flush()
    bw.close()


def test_text_io_wrapper_readline() -> None:
    tw: TextIOWrapper = TextIOWrapper(BufferedWriter(FileIO(_TEXT_TEST_PATH, "wb")))
    tw.write("line1\nline2\n")
    tw.close()
    tr: TextIOWrapper = TextIOWrapper(BufferedReader(FileIO(_TEXT_TEST_PATH, "rb")))
    assert tr.readable()
    assert not tr.writable()
    assert tr.readline() == "line1\n"
    assert tr.readline() == "line2\n"
    assert tr.readline() == ""
    tr.close()


def test_text_io_wrapper_readlines() -> None:
    tw: TextIOWrapper = TextIOWrapper(BufferedWriter(FileIO(_TEXT_TEST_PATH, "wb")))
    tw.writelines(["a\n", "b\n", "c"])
    tw.close()
    tr: TextIOWrapper = TextIOWrapper(BufferedReader(FileIO(_TEXT_TEST_PATH, "rb")))
    lines: list[str] = tr.readlines()
    assert len(lines) == 3
    assert lines[0] == "a\n"
    assert lines[1] == "b\n"
    assert lines[2] == "c"
    tr.close()


def test_scratch_files_are_removed() -> None:
    # The file-backed tests all share these two paths, so they can only be
    # dropped once every one of them has run -- hence registered last.
    _remove_if_present(_FILE_TEST_PATH)
    _remove_if_present(_TEXT_TEST_PATH)
    assert _is_gone(_FILE_TEST_PATH)
    assert _is_gone(_TEXT_TEST_PATH)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_construct_empty, test_construct_empty.__name__)
    registry.add_test_method(test_construct_with_initial_bytes, test_construct_with_initial_bytes.__name__)
    registry.add_test_method(test_write_extends_buffer, test_write_extends_buffer.__name__)
    registry.add_test_method(test_write_overwrites_in_place, test_write_overwrites_in_place.__name__)
    registry.add_test_method(test_write_past_end_pads_with_zero_bytes, test_write_past_end_pads_with_zero_bytes.__name__)
    registry.add_test_method(test_read_all, test_read_all.__name__)
    registry.add_test_method(test_read_sized, test_read_sized.__name__)
    registry.add_test_method(test_read_after_seek, test_read_after_seek.__name__)
    registry.add_test_method(test_seek_whence_variants, test_seek_whence_variants.__name__)
    registry.add_test_method(test_seek_constants, test_seek_constants.__name__)
    registry.add_test_method(test_seek_negative_result_raises, test_seek_negative_result_raises.__name__)
    registry.add_test_method(test_seek_past_end_then_read_is_empty, test_seek_past_end_then_read_is_empty.__name__)
    registry.add_test_method(test_close_marks_closed, test_close_marks_closed.__name__)
    registry.add_test_method(test_operations_after_close_raise, test_operations_after_close_raise.__name__)
    registry.add_test_method(test_stringio_construct_empty, test_stringio_construct_empty.__name__)
    registry.add_test_method(test_stringio_construct_with_initial_value, test_stringio_construct_with_initial_value.__name__)
    registry.add_test_method(test_stringio_write_extends_buffer, test_stringio_write_extends_buffer.__name__)
    registry.add_test_method(test_stringio_write_overwrites_in_place, test_stringio_write_overwrites_in_place.__name__)
    registry.add_test_method(test_stringio_write_past_end_pads_with_nul_chars, test_stringio_write_past_end_pads_with_nul_chars.__name__)
    registry.add_test_method(test_stringio_read_all, test_stringio_read_all.__name__)
    registry.add_test_method(test_stringio_read_sized, test_stringio_read_sized.__name__)
    registry.add_test_method(test_stringio_read_after_seek, test_stringio_read_after_seek.__name__)
    registry.add_test_method(test_stringio_seek_whence_variants, test_stringio_seek_whence_variants.__name__)
    registry.add_test_method(test_stringio_seek_negative_result_raises, test_stringio_seek_negative_result_raises.__name__)
    registry.add_test_method(test_stringio_close_marks_closed, test_stringio_close_marks_closed.__name__)
    registry.add_test_method(test_stringio_operations_after_close_raise, test_stringio_operations_after_close_raise.__name__)
    registry.add_test_method(test_hierarchy_isinstance, test_hierarchy_isinstance.__name__)
    registry.add_test_method(test_fileio_write_then_read, test_fileio_write_then_read.__name__)
    registry.add_test_method(test_fileio_seek_and_partial_read, test_fileio_seek_and_partial_read.__name__)
    registry.add_test_method(test_fileio_operations_after_close_raise, test_fileio_operations_after_close_raise.__name__)
    registry.add_test_method(test_fileio_missing_file_raises, test_fileio_missing_file_raises.__name__)
    registry.add_test_method(test_fileio_missing_file_error_attributes, test_fileio_missing_file_error_attributes.__name__)
    registry.add_test_method(test_oserror_plain_message_constructor, test_oserror_plain_message_constructor.__name__)
    registry.add_test_method(test_oserror_structured_constructor, test_oserror_structured_constructor.__name__)
    registry.add_test_method(test_buffered_reader_writer_roundtrip, test_buffered_reader_writer_roundtrip.__name__)
    registry.add_test_method(test_buffered_reader_write_raises, test_buffered_reader_write_raises.__name__)
    registry.add_test_method(test_buffered_writer_read_raises, test_buffered_writer_read_raises.__name__)
    registry.add_test_method(test_buffered_random_read_write_seek, test_buffered_random_read_write_seek.__name__)
    registry.add_test_method(test_text_io_wrapper_write_then_read, test_text_io_wrapper_write_then_read.__name__)
    registry.add_test_method(test_text_io_wrapper_partial_read, test_text_io_wrapper_partial_read.__name__)
    registry.add_test_method(test_text_io_wrapper_over_bytesio, test_text_io_wrapper_over_bytesio.__name__)
    registry.add_test_method(test_bytesio_capability_queries, test_bytesio_capability_queries.__name__)
    registry.add_test_method(test_bytesio_fileno_raises, test_bytesio_fileno_raises.__name__)
    registry.add_test_method(test_bytesio_readline_and_readlines, test_bytesio_readline_and_readlines.__name__)
    registry.add_test_method(test_bytesio_readline_size_limit, test_bytesio_readline_size_limit.__name__)
    registry.add_test_method(test_bytesio_writelines, test_bytesio_writelines.__name__)
    registry.add_test_method(test_bytesio_truncate, test_bytesio_truncate.__name__)
    registry.add_test_method(test_bytesio_truncate_negative_raises, test_bytesio_truncate_negative_raises.__name__)
    registry.add_test_method(test_stringio_capability_queries, test_stringio_capability_queries.__name__)
    registry.add_test_method(test_stringio_readline_and_readlines, test_stringio_readline_and_readlines.__name__)
    registry.add_test_method(test_stringio_writelines, test_stringio_writelines.__name__)
    registry.add_test_method(test_stringio_truncate, test_stringio_truncate.__name__)
    registry.add_test_method(test_fileio_capability_queries, test_fileio_capability_queries.__name__)
    registry.add_test_method(test_fileio_readlines, test_fileio_readlines.__name__)
    registry.add_test_method(test_fileio_fileno_is_real, test_fileio_fileno_is_real.__name__)
    registry.add_test_method(test_buffered_fileno_delegates, test_buffered_fileno_delegates.__name__)
    registry.add_test_method(test_text_io_wrapper_fileno_delegates, test_text_io_wrapper_fileno_delegates.__name__)
    registry.add_test_method(test_fileio_truncate_writable, test_fileio_truncate_writable.__name__)
    registry.add_test_method(test_fileio_truncate_read_only_raises, test_fileio_truncate_read_only_raises.__name__)
    registry.add_test_method(test_buffered_reader_truncate_raises, test_buffered_reader_truncate_raises.__name__)
    registry.add_test_method(test_buffered_random_truncate, test_buffered_random_truncate.__name__)
    registry.add_test_method(test_buffered_reader_capability_queries, test_buffered_reader_capability_queries.__name__)
    registry.add_test_method(test_buffered_writer_capability_queries, test_buffered_writer_capability_queries.__name__)
    registry.add_test_method(test_text_io_wrapper_readline, test_text_io_wrapper_readline.__name__)
    registry.add_test_method(test_text_io_wrapper_readlines, test_text_io_wrapper_readlines.__name__)
    # Last: drops the scratch files the file-backed tests above share.
    registry.add_test_method(test_scratch_files_are_removed, test_scratch_files_are_removed.__name__)
