# natpy-test: kind=native-only expect=run
# summary: Windows paths: the text rules, which are tested on every platform against what ntpath of CPython 3.14 answers
#   (with `/` separators), and on Windows itself the functions of os.path that follow them and the home directory
# exercises: runtime/python/natpy_stdlib/os/path.py

from __future__ import annotations
import os
import platform
from os.path import (_nt_join, _nt_normpath, _nt_split, _nt_splitroot, abspath, basename, dirname, expanduser, isabs,
                     join, normcase, normpath, split, splitdrive, splitroot)
from pathlib import Path, PurePath

_SPLITROOT: list[tuple[str, tuple[str, str, str]]] = [
    ("", ("", "", "")), ("/", ("", "/", "")), ("//", ("//", "", "")), ("///", ("///", "", "")),
    ("/x", ("", "/", "x")), ("x", ("", "", "x")), ("x/y", ("", "", "x/y")), ("C:", ("C:", "", "")),
    ("C:/", ("C:", "/", "")), ("C:x", ("C:", "", "x")), ("c:/x/y", ("c:", "/", "x/y")), ("C:/x/", ("C:", "/", "x/")),
    ("C:x/y", ("C:", "", "x/y")), ("1:/x", ("1:", "/", "x")), ("//host", ("//host", "", "")),
    ("//host/", ("//host/", "", "")), ("//host/share", ("//host/share", "", "")),
    ("//host/share/", ("//host/share", "/", "")), ("//host/share/a/b", ("//host/share", "/", "a/b")),
    ("//host//x", ("//host/", "/", "x")), ("///host/share", ("///host", "/", "share")),
    ("//?/UNC/host/share/x", ("//?/UNC/host/share", "/", "x")), ("//?/unc/host", ("//?/unc/host", "", "")),
    ("/x//y///", ("", "/", "x//y///")), ("a/b//", ("", "", "a/b//")),
]
_SPLIT: list[tuple[str, tuple[str, str]]] = [
    ("", ("", "")), ("/", ("/", "")), ("//", ("//", "")), ("///", ("///", "")), ("/x", ("/", "x")), ("x", ("", "x")),
    ("x/y", ("x", "y")), ("C:", ("C:", "")), ("C:/", ("C:/", "")), ("C:x", ("C:", "x")), ("c:/x/y", ("c:/x", "y")),
    ("C:/x/", ("C:/x", "")), ("C:x/y", ("C:x", "y")), ("1:/x", ("1:/", "x")), ("//host", ("//host", "")),
    ("//host/", ("//host/", "")), ("//host/share", ("//host/share", "")), ("//host/share/", ("//host/share/", "")),
    ("//host/share/a/b", ("//host/share/a", "b")), ("//host//x", ("//host//", "x")),
    ("///host/share", ("///host/", "share")), ("//?/UNC/host/share/x", ("//?/UNC/host/share/", "x")),
    ("//?/unc/host", ("//?/unc/host", "")), ("/x//y///", ("/x//y", "")), ("a/b//", ("a/b", "")),
]
_NORMPATH: list[tuple[str, str]] = [
    ("", "."), ("/", "/"), (".", "."), ("..", ".."), ("a/..", "."), ("a/../..", ".."), ("../..", "../.."), ("../a", "../a"), ("/..", "/"),
    ("/../a", "/a"), ("C:", "C:"), ("C:..", "C:.."), ("C:/..", "C:/"), ("C:a/../..", "C:.."), ("a//b/./c", "a/b/c"),
    ("//host/share/../a", "//host/share/a"), ("a/b/../c/", "a/c"), ("C:/a/b/..", "C:/a"),
]
_JOIN: list[tuple[list[str], str]] = [
    (["a", "b"], "a/b"), (["a/", "b"], "a/b"), (["a", "/b"], "/b"), (["C:", "b"], "C:b"), (["C:a", "b"], "C:a/b"),
    (["C:/a", "D:b"], "D:b"), (["C:/a", "D:/b"], "D:/b"), (["C:/a", "c:b"], "c:/a/b"), (["C:/a", "C:b"], "C:/a/b"),
    (["C:/a", "/b"], "C:/b"), (["C:a", "C:/b"], "C:/b"), (["", "b"], "b"), (["a", ""], "a/"),
    (["a", "b", "C:c"], "C:c"), (["//host/share", "a"], "//host/share/a"), (["//host/share/", "a"], "//host/share/a"),
    (["//host/share", "/a"], "//host/share/a"), (["/a", "C:"], "C:"), (["/a", "//host/share"], "//host/share"),
    (["C:", ""], "C:"), (["a", "b", "c"], "a/b/c"), (["//host/", "a"], "//host/a"),
    (["//host/share", ""], "//host/share"),
]
_ABSOLUTE: list[str] = [
    "//", "///", "C:/", "c:/x/y", "C:/x/", "1:/x", "//host", "//host/", "//host/share", "//host/share/",
    "//host/share/a/b", "//host//x", "///host/share", "//?/UNC/host/share/x", "//?/unc/host",
]
_RELATIVE: list[str] = [
    "", "/", "/x", "x", "x/y", "C:", "C:x", "C:x/y", "/x//y///", "a/b//",
]


def test_text_rules() -> None:
    for path, parts in _SPLITROOT:
        assert _nt_splitroot(path) == parts, path
    for path, pair in _SPLIT:
        assert _nt_split(path) == pair, path
    for path, normal in _NORMPATH:
        assert _nt_normpath(path) == normal, path
    for pieces, whole in _JOIN:
        assert _nt_join(pieces[0], pieces[1:]) == whole, whole


def test_functions_on_windows() -> None:
    for path, parts in _SPLITROOT:
        assert splitroot(path) == parts and splitdrive(path) == (parts[0], parts[1] + parts[2]), path
    for path, pair in _SPLIT:
        assert split(path) == pair and dirname(path) == pair[0] and basename(path) == pair[1], path
    for path, normal in _NORMPATH:
        assert normpath(path) == normal, path
    assert join("C:/a", "b", "c") == "C:/a/b/c" and join("C:\\a", "D:b") == "D:b"
    for path in _ABSOLUTE:
        assert isabs(path), path
    for path in _RELATIVE:
        assert not isabs(path), path
    assert normcase("C:\\Dir/File.TXT") == "c:/dir/file.txt"
    assert abspath("C:/a/../b") == "C:/b" and abspath("x") == os.getcwd().replace("\\", "/") + "/x"
    assert repr(PurePath("a")) == "PureWindowsPath('a')" and repr(Path("a")) == "WindowsPath('a')"


def test_home_on_windows() -> None:
    os.environ["USERPROFILE"] = "C:\\Users\\someone\\"
    assert expanduser("~") == "C:\\Users\\someone" and expanduser("~\\x") == "C:\\Users\\someone\\x"
    assert expanduser("~/x") == "C:\\Users\\someone/x" and expanduser("~other\\x") == "~other\\x"
    os.environ["HOMEDRIVE"] = "D:"
    os.environ["HOMEPATH"] = "\\home"
    for empty in (True, False):
        if empty:
            os.environ["USERPROFILE"] = ""
        else:
            del os.environ["USERPROFILE"]
        assert expanduser("~/x") == "D:\\home/x"
    del os.environ["HOMEPATH"]
    assert expanduser("~") == "~"
    os.environ["HOMEPATH"] = "\\home"
    del os.environ["HOMEDRIVE"]
    assert expanduser("~") == "~"


def __main__() -> int:
    test_text_rules()
    if platform.system() == "Windows":
        test_functions_on_windows()
        test_home_on_windows()
    return 0
