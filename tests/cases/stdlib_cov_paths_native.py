# natpy-test: kind=native-only expect=run
# summary: the home directory when the environment names none (CPython asks the password database), and mkdir under a
#   root that does not exist and which's extensions, which only Windows has
# exercises: runtime/python/natpy_stdlib/os/path.py, runtime/python/natpy_stdlib/pathlib.py

from __future__ import annotations
import os
import platform
import shutil
import sys
from os.path import expanduser, normcase, samestat
from pathlib import Path


def _no_home(path: str) -> bool:
    try:
        Path(path).expanduser()
    except RuntimeError as e:
        return str(e) == "Could not determine home directory."
    return False


def test_without_home() -> None:
    for name in ("HOME", "USERPROFILE", "HOMEDRIVE", "HOMEPATH"):
        if name in os.environ:
            del os.environ[name]
    assert expanduser("~") == "~" and expanduser("~/x") == "~/x"
    assert _no_home("~") and _no_home("~/x")
    assert str(Path("~someone/x").expanduser()) == "~someone/x"
    os.environ["HOME"] = ""
    assert expanduser("~") == "~"
    del os.environ["HOME"]


def test_missing_root() -> None:
    failed: bool = False
    try:
        Path("Q:/").mkdir(parents=True)
    except FileNotFoundError:
        failed = True
    assert failed


def test_which_extensions() -> None:
    root: str = "stdlib_cov_which_" + str(os.getpid())
    os.mkdir(root)
    for name in ("tool.BAT", "plain", "other.EXE"):
        Path(root + "/" + name).touch()
    os.environ["PATHEXT"] = ".BAT;;.CMD"
    assert shutil.which("tool", path=root) == root + "/tool.BAT"
    assert shutil.which("tool.bat", path=root) == root + "/tool.bat"
    assert shutil.which(root + "\\tool") == root + "\\tool.BAT"
    assert shutil.which("plain", path=root) is None and shutil.which("other", path=root) is None
    del os.environ["PATHEXT"]
    assert shutil.which("other", path=root) == root + "/other.EXE"
    shutil.rmtree(root)


def test_which_without_path() -> None:
    del os.environ["PATH"]
    assert shutil.which("sh") is None


def test_binary_open() -> None:
    path: Path = Path("stdlib_cov_paths_native_" + str(os.getpid()))
    with path.open_binary("wb") as f:
        f.write(b"ab")
    assert path.read_bytes() == b"ab"
    path.unlink()


def test_files_of_two_devices() -> None:
    a: os.stat_result = os.stat_result()
    b: os.stat_result = os.stat_result()
    a.st_ino = b.st_ino = 7
    assert samestat(a, b)
    b.st_dev = 1
    assert not samestat(a, b)


def _refusals_without_descriptors() -> list[int | None]:
    """The errors of a pipe and of a child process once every descriptor of this process is taken."""
    opened: list[int] = []
    errors: list[int | None] = []
    while len(errors) == 0:
        try:
            opened.extend(os.pipe())
        except OSError as e:
            errors.append(e.errno)
    try:
        os.popen("exit 0").close()
    except OSError as e:
        errors.append(e.errno)
    for fd in opened:
        os.close(fd)
    return errors


def _status_nobody_can_read() -> int | None:
    try:
        os.popen("exit 0").close()
    except OSError as e:
        return e.errno
    return None


def _run_again(start: str, mode: str) -> str:
    """This program's output in `mode`, started by the shell with `start` before its name."""
    return os.popen(start + " '" + sys.executable + "' " + mode).read()


def test_processes_that_cannot_be_opened_or_waited_for() -> None:
    # With few descriptors: taking all that a process may have could leave none to the rest of the machine.
    assert _run_again("ulimit -n 40; exec", "descriptors") == "[24, 24]\n"  # EMFILE
    # Whoever ignores SIGCHLD has no child to wait for. Other systems reset the signal when a program starts,
    # and a shell may refuse to ignore it.
    if platform.system() == "Linux":
        assert _run_again("/usr/bin/env --ignore-signal=CHLD", "ignored") == "10\n"  # ECHILD


def __main__() -> int:
    if len(sys.argv) > 1:
        print(_refusals_without_descriptors() if sys.argv[1] == "descriptors" else _status_nobody_can_read())
        return 0
    test_without_home()
    if platform.system() != "Windows":
        assert normcase("A/b\\C") == "A/b\\C"
    if platform.system() == "Windows":
        test_missing_root()
        test_which_extensions()
    test_which_without_path()
    test_binary_open()
    test_files_of_two_devices()
    if platform.system() != "Windows":
        test_processes_that_cannot_be_opened_or_waited_for()
    return 0
