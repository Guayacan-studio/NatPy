# natpy-test: kind=case expect=run
# summary: os (Wave 3 fd layer) -- open/read/write/close, pipe, closerange,
#          and errno->OSError classification (FileNotFoundError on a missing
#          path, OSError on an already-closed fd), every assertion a
#          byte-for-byte match against real-CPython `os` behavior.
# exercises: 05-stdlib/modules.md's `os` row (Wave 3 expansion)

from __future__ import annotations
import os
import platform
# `from os import O_*` (not `os.O_*`): these are `<fcntl.h>` macros
# undef-captured in os.py's header, and only the from-import form makes the
# compiler emit the consumer-side `#undef` that lets the bare name resolve
# to the real module constant instead of re-expanding to the platform
# macro -- the same mechanism `from io import SEEK_SET` relies on. All four
# names are real CPython `os` attributes, so this stays oracle-differential.
from os import O_RDONLY, O_WRONLY, O_CREAT, O_TRUNC
from test_registry import ITestRegistry

# This fixture is bundled with every other kind=case fixture into ONE
# process that shares a CWD, so each test works on a file whose name is
# unique to this process id, never calls os.chdir, and os.remove()s its
# scratch file before returning. O_TRUNC on every create keeps re-runs
# deterministic even if a prior run was interrupted mid-test.


def _scratch(tag: str) -> str:
    return "os_fd_case_" + str(os.getpid()) + "_" + tag


def test_open_write_close_then_read_back() -> None:
    p: str = _scratch("rw")
    fd: int = os.open(p, O_WRONLY | O_CREAT | O_TRUNC, 0o644)
    assert os.write(fd, b"hello world") == 11
    os.close(fd)

    fd = os.open(p, O_RDONLY)
    assert os.read(fd, 32) == b"hello world"
    assert os.read(fd, 32) == b""  # EOF
    os.close(fd)
    os.remove(p)


def test_pipe_roundtrip() -> None:
    r: int
    w: int
    r, w = os.pipe()
    assert os.write(w, b"xy") == 2
    assert os.read(r, 8) == b"xy"
    os.close(r)
    os.close(w)


def test_open_missing_raises_filenotfounderror() -> None:
    raised: bool = False
    try:
        _ = os.open("/natpy/no/such/file/nope-fd-xyzzy", O_RDONLY)
    except FileNotFoundError:
        raised = True
    assert raised


def test_close_already_closed_raises_oserror() -> None:
    p: str = _scratch("dbl")
    fd: int = os.open(p, O_WRONLY | O_CREAT | O_TRUNC, 0o644)
    os.close(fd)
    raised: bool = False
    try:
        os.close(fd)
    except OSError:
        raised = True
    assert raised
    os.remove(p)


def test_closerange_closes_the_fd() -> None:
    p: str = _scratch("cr")
    fd: int = os.open(p, O_WRONLY | O_CREAT | O_TRUNC, 0o644)
    os.closerange(fd, fd + 1)
    # closerange already closed it, so an explicit close now fails.
    raised: bool = False
    try:
        os.close(fd)
    except OSError:
        raised = True
    assert raised
    os.remove(p)


def test_fsync_returns_none_and_does_not_raise() -> None:
    p: str = _scratch("fs")
    fd: int = os.open(p, O_WRONLY | O_CREAT | O_TRUNC, 0o644)
    assert os.write(fd, b"durable") == 7
    os.fsync(fd)                        # returns None; must not raise
    os.close(fd)
    os.remove(p)


def test_kill_signal_zero_is_a_noop_on_posix() -> None:
    # os.kill(pid, 0) is the POSIX existence probe -- a no-op that must not
    # raise. On Windows it is FATAL (TerminateProcess), so this is guarded;
    # both runs take the same branch per platform.
    if platform.system() != "Windows":
        raised: bool = False
        try:
            os.kill(os.getpid(), 0)
        except OSError:
            raised = True
        assert not raised


def test_popen_reads_output_and_close_is_none_on_clean_exit() -> None:
    p = os.popen("echo natpy_popen_ok")
    s: str = p.read()
    assert "natpy_popen_ok" in s
    assert p.close() is None            # exit 0 -> None on every platform


def test_popen_nonzero_exit_status() -> None:
    rc = os.popen("exit 3", "r").close()
    assert rc is not None
    assert rc != 0
    if platform.system() == "Windows":
        assert rc == 3
    else:
        assert rc == (3 << 8)          # CPython's os._wrap_close: returncode << 8
        assert os.popen("kill -9 $$").close() == -9 << 8
        assert os.popen("kill -1 $$").close() == -1 << 8


def test_the_null_device_exists() -> None:
    assert os.path.exists(os.devnull) and not os.path.isfile(os.devnull) and not os.path.isdir(os.devnull)
    assert os.stat(os.devnull).st_size == 0


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_open_write_close_then_read_back, test_open_write_close_then_read_back.__name__)
    registry.add_test_method(test_pipe_roundtrip, test_pipe_roundtrip.__name__)
    registry.add_test_method(test_open_missing_raises_filenotfounderror, test_open_missing_raises_filenotfounderror.__name__)
    registry.add_test_method(test_close_already_closed_raises_oserror, test_close_already_closed_raises_oserror.__name__)
    registry.add_test_method(test_closerange_closes_the_fd, test_closerange_closes_the_fd.__name__)
    registry.add_test_method(test_fsync_returns_none_and_does_not_raise, test_fsync_returns_none_and_does_not_raise.__name__)
    registry.add_test_method(test_kill_signal_zero_is_a_noop_on_posix, test_kill_signal_zero_is_a_noop_on_posix.__name__)
    registry.add_test_method(test_popen_reads_output_and_close_is_none_on_clean_exit, test_popen_reads_output_and_close_is_none_on_clean_exit.__name__)
    registry.add_test_method(test_popen_nonzero_exit_status, test_popen_nonzero_exit_status.__name__)
    registry.add_test_method(test_the_null_device_exists, test_the_null_device_exists.__name__)
