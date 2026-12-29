# natpy-test: kind=native-only expect=run
# summary: pathlib deviation from CPython with no oracle-differential equivalent: PureWindowsPath behaves like
#          PurePosixPath (no real ntpath in NatPy; real CPython's PureWindowsPath always uses backslashes,
#          regardless of host OS)
# exercises: runtime/python/natpy_stdlib/pathlib.py

from __future__ import annotations
from pathlib import PureWindowsPath


def test_pure_windows_path_behaves_like_posix() -> None:
    p: PureWindowsPath = PureWindowsPath("x", "y")
    assert str(p) == "x/y"
    assert p.name == "y"


def __main__() -> int:
    test_pure_windows_path_behaves_like_posix()
    print("pathlib_wave3_native: all checks passed")
    return 0
