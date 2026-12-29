# natpy-test: kind=case expect=run
# summary: os.path and pathlib at their edges -- dots, roots, empty strings, HOME, relative paths that diverge, glob
#   brackets, hidden entries and links, mkdir / touch / rename failures
# exercises: runtime/python/natpy_stdlib/os/path.py, runtime/python/natpy_stdlib/pathlib.py

from __future__ import annotations
import os
import os.path
import platform
import shutil
from os.path import (
    commonpath, commonprefix, expanduser, getatime, getctime, getmtime, getsize, isdevdrive, isjunction, islink,
    lexists, normpath, relpath, samefile, splitext,
)
from pathlib import Path, PurePath, PurePosixPath, PureWindowsPath
from typing import Callable
from test_registry import ITestRegistry

# os.path and Path print "/" on every platform, CPython's on Windows do not.
_POSIX: bool = platform.system() != "Windows"


def _root(tag: str) -> str:
    return "stdlib_cov_paths_" + str(os.getpid()) + "_" + tag


def _sh(command: str) -> None:
    os.popen(command).close()


def _error(run: Callable[[], object | None]) -> str:
    try:
        run()
    except ValueError as e:
        return "ValueError: " + str(e)
    except FileNotFoundError:
        return "FileNotFoundError"
    except FileExistsError:
        return "FileExistsError"
    except NotADirectoryError:
        return "NotADirectoryError"
    except OSError:
        return "OSError"
    return "nothing"


def test_strings() -> None:
    assert splitext("..a") == ("..a", "") and splitext("..a.b") == ("..a", ".b") and splitext("a/...") == ("a/...", "")
    assert splitext("a.b/c") == ("a.b/c", "")
    assert normpath("../../a") == "../../a" and normpath("a/../../b") == "../b" and normpath("/../a") == "/a"
    assert normpath("//a//b/.") == "//a/b" and normpath("///a") == "/a" and normpath("") == "."
    assert commonprefix(["abcd", "ab"]) == "ab" and commonprefix(["ab", "abcd"]) == "ab"
    assert commonprefix(["ax", "bx"]) == "" and commonprefix([]) == ""
    assert commonpath(["/a/b/c", "/a/b"]) == "/a/b" and commonpath(["a/./b", "a//b/c"]) == "a/b"
    assert commonpath(["a/b", "a/c", "a"]) == "a" and commonpath(["/", "/a"]) == "/"
    assert _error(lambda: commonpath([])).startswith("ValueError")
    assert _error(lambda: commonpath(["/a", "a"])).startswith("ValueError")


def test_relpath() -> None:
    here: str = os.getcwd()
    assert relpath(here + "/x") == "x" and relpath(here) == "."
    assert relpath("/a/b/c", "/a/x/y") == "../../b/c" and relpath("/a/b", "/a/b/c") == ".."
    assert relpath("/", "/a") == ".." and relpath("/a", "/") == "a" and relpath("/", "/") == "."
    assert relpath("a/b", "a") == "b"
    assert _error(lambda: relpath("")).startswith("ValueError")


def test_expanduser() -> None:
    home: str | None = os.environ.get("HOME")
    os.environ["HOME"] = "/home/me/"
    assert expanduser("~") == "/home/me" and expanduser("~/x") == "/home/me/x" and expanduser("a/~") == "a/~"
    assert str(Path("~/y").expanduser()) == "/home/me/y" and str(Path("z").expanduser()) == "z"
    assert str(Path.home()) == "/home/me"
    os.environ["HOME"] = "/"
    assert expanduser("~") == "/" and expanduser("~/x") == "/x"
    if home is None:
        del os.environ["HOME"]
    else:
        os.environ["HOME"] = home


def test_stat_based() -> None:
    root: str = _root("stat")
    os.mkdir(root)
    file: str = root + "/f"
    Path(file).write_bytes(b"abc")
    _sh("ln -s nowhere " + root + "/dangling; ln -s f " + root + "/link")
    assert lexists(root + "/dangling") and not os.path.exists(root + "/dangling") and islink(root + "/dangling")
    assert not lexists(root + "/no") and not islink(root + "/no") and not islink(file)
    assert not isjunction(file) and not isdevdrive(root)
    os.utime(file, (1000.0, 2000.0))
    assert getatime(file) == 1000.0 and getmtime(file) == 2000.0 and getctime(file) > 2000.0 and getsize(file) == 3
    assert samefile(file, root + "/link") and not samefile(file, root)
    assert not samefile("/dev/null", file)
    shutil.rmtree(root)


def test_names() -> None:
    shown: list[str] = []
    for text in ("a.b.", "a.", "...", "..a.b", ".a", "/", "a.tar.gz", ".", "x/.."):
        p: Path = Path(text)
        shown.append(f"{p.name}|{p.stem}|{p.suffix}|{len(p.suffixes)}|{len(p.parts)}")
    assert shown == [
        "a.b.|a.b|.|2|1", "a.|a|.|1|1", "...|...||0|1", "..a.b|..a|.b|1|1", ".a|.a||0|1", "|||0|1",
        "a.tar.gz|a.tar|.gz|2|1", "|||0|0", "..|..||0|2",
    ]
    assert Path("a.tar.gz").suffixes[0] == ".tar"
    assert str(Path()) == "." and str(Path("", "a", "/b", "c")) == "/b/c"
    assert repr(PurePath("a")) == "PurePosixPath('a')" and PurePath("b") >= PurePath("a/c")
    assert repr(PurePosixPath("a/b")) == "PurePosixPath('a/b')" and repr(PureWindowsPath("a")) == "PureWindowsPath('a')"
    assert PurePath("a/b") < PurePath("a-b") and PurePath("a") <= PurePath("a") and PurePath("b") > PurePath("a/z")
    assert str(Path("a/b.c").with_suffix("")) == "a/b" and str(Path("a/b.c").with_stem("d")) == "a/d.c"
    assert str(Path("a/b").with_name("c")) == "a/c" and str(Path("a/b").with_stem("c")) == "a/c"
    assert _error(lambda: Path("/").with_name("x")) == "ValueError: PosixPath('/') has an empty name"
    assert _error(lambda: Path("/").with_suffix(".x")) == "ValueError: PosixPath('/') has an empty name"
    for bad in ("", ".", "a/b"):
        assert _error(_with_name(bad)) == f"ValueError: Invalid name {bad!r}"
    assert _error(lambda: Path("a").with_suffix("x")) == "ValueError: Invalid suffix 'x'"
    assert _error(lambda: Path("a.b").with_stem("")) == "ValueError: PosixPath('a.b') has a non-empty suffix"


def _with_name(name: str) -> Callable[[], object | None]:
    return lambda: Path("a").with_name(name)


def test_relative_to() -> None:
    assert str(Path("/a/b/c").relative_to(Path("/a"))) == "b/c" and str(Path("a").relative_to(Path("a"))) == "."
    assert str(Path("a/b").relative_to(Path("."))) == "a/b"
    assert _error(lambda: Path("a").relative_to(Path("a/b"))) == "ValueError: 'a' is not in the subpath of 'a/b'"
    assert _error(lambda: Path("a/b").relative_to(Path("c"))) == "ValueError: 'a/b' is not in the subpath of 'c'"
    assert _error(lambda: Path("/a").relative_to(Path("."))) == "ValueError: '/a' is not in the subpath of '.'"
    assert str(Path.cwd()) == os.getcwd()


def _glob(root: str, pattern: str) -> str:
    return " ".join(sorted([str(p)[len(root) + 1:] for p in Path(root).glob(pattern)]))


def test_glob() -> None:
    root: str = _root("glob")
    os.makedirs(root + "/.h/in")
    os.makedirs(root + "/v")
    for name in (".f", "a1", "b2", "c-", "[x", "v/a.b", ".h/z"):
        Path(root + "/" + name).touch()
    _sh("ln -s ../v " + root + "/v/loop")
    assert _glob(root, "*") == ".f .h [x a1 b2 c- v"
    assert _glob(root, "[a-b]?") == "a1 b2" and _glob(root, "[!a-b]?") == ".f .h [x c-"
    assert _glob(root, "?[-x]") == "[x c-" and _glob(root, "[bz-]*") == "b2" and _glob(root, "*[") == ""
    assert _glob(root, "a1*") == _glob(root, "a**1**") == "a1" and _glob(root, "a1?") == ""
    assert _glob(root, "a1/*") == "" and _glob(root, "v/*.b") == "v/a.b" and _glob(root, "no/*") == ""
    assert _glob(root, "**/*.b") == "v/a.b" and _glob(root, "**/z") == ".h/z"
    assert _glob(root, ".h/**") == ".h .h/in .h/z"
    assert [str(p) for p in Path(root + "/a1").glob("**/x")] == []
    shutil.rmtree(root)


def test_make_and_rename() -> None:
    root: Path = Path(_root("make"))
    deep: Path = root / "a" / "b"
    assert _error(lambda: deep.mkdir()) == "FileNotFoundError"
    deep.mkdir(parents=True)
    deep.mkdir(exist_ok=True)
    assert _error(lambda: deep.mkdir()) == "FileExistsError"
    file: Path = deep / "f"
    file.touch()
    file.touch()
    with file.open("w", encoding="latin-1") as text:
        text.write("\u00e9")
    assert file.read_bytes() == b"\xe9"
    assert _error(lambda: file.mkdir(exist_ok=True)) == "FileExistsError"
    assert _error(lambda: file.touch(exist_ok=False)) == "FileExistsError"
    assert _error(lambda: (file / "x").mkdir(parents=True)) == "NotADirectoryError"
    assert _error(lambda: Path("").mkdir(parents=True)) == "FileExistsError"
    assert _error(lambda: (root / "no").unlink()) == "FileNotFoundError"
    (root / "no").unlink(missing_ok=True)
    assert _error(lambda: (root / "no").resolve(strict=True)) == "FileNotFoundError"
    assert (root / "a").resolve(strict=True).is_dir() and not (root / "a").is_symlink()
    assert _error(lambda: file.write_text("\u20ac", encoding="ascii")).startswith("ValueError")
    file.write_bytes(b"\xff")
    assert _error(lambda: file.read_text(encoding="utf-8")).startswith("ValueError")
    shutil.rmtree(root)


def test_names_of_dots() -> None:
    for p in ["foo.", ".foo", "a.tar.gz", "..", ".", "/", "a/..b.c", "...x.y", "...", "..x", "a", "", "a..", ".a."]:
        q = Path(p)
        print(repr(q.name), repr(q.stem), repr(q.suffix), q.suffixes)
    print(Path("a", "b", "/c", "d").as_posix(), Path("a", "").as_posix(), Path().as_posix())


def test_discovery(registry: ITestRegistry) -> None:
    if _POSIX:
        registry.add_test_method(test_strings, test_strings.__name__)
        registry.add_test_method(test_relpath, test_relpath.__name__)
        registry.add_test_method(test_expanduser, test_expanduser.__name__)
        registry.add_test_method(test_stat_based, test_stat_based.__name__)
        registry.add_test_method(test_names, test_names.__name__)
        registry.add_test_method(test_relative_to, test_relative_to.__name__)
        registry.add_test_method(test_glob, test_glob.__name__)
        registry.add_test_method(test_make_and_rename, test_make_and_rename.__name__)
    registry.add_test_method(test_names_of_dots, test_names_of_dots.__name__)
