# natpy-test: kind=native-only expect=run
# summary: the home directory when the environment names none (CPython asks the password database), and mkdir under a
#   root that does not exist and which's extensions, which only Windows has
# exercises: 05-stdlib/modules.md's `os.path` and `pathlib` rows

from __future__ import annotations
import os
import platform
import shutil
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


def test_no_descriptor_left() -> None:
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
    assert errors == [24, 24]  # EMFILE


def __main__() -> int:
    test_without_home()
    if platform.system() != "Windows":
        assert normcase("A/b\\C") == "A/b\\C"
    if platform.system() == "Windows":
        test_missing_root()
        test_which_extensions()
    test_which_without_path()
    test_binary_open()
    test_files_of_two_devices()
    test_no_descriptor_left()
    return 0
