# natpy-test: kind=native-only expect=run
# summary: the home directory when the environment names none (CPython asks the password database), and mkdir under a
#   root that does not exist and which's extensions, which only Windows has
# exercises: 05-stdlib/modules.md's `os.path` and `pathlib` rows

from __future__ import annotations
import os
import platform
import shutil
from os.path import expanduser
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


def __main__() -> int:
    test_without_home()
    if platform.system() == "Windows":
        test_missing_root()
        test_which_extensions()
    test_which_without_path()
    test_binary_open()
    return 0
