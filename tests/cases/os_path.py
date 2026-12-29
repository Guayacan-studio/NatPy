# natpy-test: kind=case expect=run
# summary: os.PathLike / os.fspath and the os.path module (string ops:
#          join/split/splitext/splitdrive/splitroot/basename/dirname/
#          normpath/isabs/abspath/commonprefix/commonpath/relpath; stat-
#          based: exists/isdir/isfile/islink/lexists/getsize/samefile), plus
#          `os.DirEntry` (the stdlib's own `PathLike` implementer) accepted
#          everywhere a real CPython path is, every assertion a byte-for-
#          byte match against real-CPython `os`/`os.path` behavior
#          (differential).
# exercises: 03-semantics/dunder-methods.md's `__fspath__`,
#            runtime/python/natpy_stdlib/os.py (os.path / os.fspath / os.PathLike)

from __future__ import annotations
import os
import platform
from os import O_WRONLY, O_CREAT, O_TRUNC, PathLike, fspath
# Named imports are the usual style here; every other way to reach `os.path`
# is covered by `os_path_submodule_forms.py`.
from os.path import (
    join, split, splitext, splitdrive, splitroot, basename, dirname,
    normpath, isabs, abspath, commonprefix, commonpath, relpath,
    exists, lexists, isdir, isfile, islink, getsize, samefile,
)
from test_registry import ITestRegistry

# Every kind=case fixture is bundled into ONE process with a shared CWD.
# Each filesystem-touching test builds a root dir unique to this process
# ("os_path_" + pid + "_" + tag) and removes everything it created at the
# end. No test ever calls os.chdir or prints a path (os.path's own output
# is asserted directly instead, since it is pure string computation).
#
# The whole fixture is POSIX-only: NatPy's `os.path` is `posixpath` on
# every platform (always `/` output), but the differential oracle on
# Windows is `ntpath` (`\` output, UNC/drive handling), and NatPy's
# `os.stat().st_ino` is 0 on Windows so the inode-based predicates
# (`samefile`) can't match there either. `test_discovery` registers
# nothing on Windows (matching how `os_meta_wave3.py` branches its own
# platform-divergent cases); the `os` module surface itself is covered on
# Windows by `os_wave3`/`os_fs_wave3`/`os_meta_wave3`.
_POSIX: bool = platform.system() != "Windows"


def _root(tag: str) -> str:
    return "os_path_" + str(os.getpid()) + "_" + tag


def _mkfile(p: str, data: bytes) -> None:
    fd: int = os.open(p, O_WRONLY | O_CREAT | O_TRUNC, 0o644)
    os.write(fd, data)
    os.close(fd)


# --- pure string operations -------------------------------------------- #

def test_join() -> None:
    assert join("a", "b") == "a/b"
    assert join("a/", "b") == "a/b"
    assert join("a", "b", "c") == "a/b/c"
    assert join("a", "/b") == "/b"
    assert join("a", "") == "a/"
    assert join("", "b") == "b"


def test_split() -> None:
    assert split("a/b/c") == ("a/b", "c")
    assert split("a/b/") == ("a/b", "")
    assert split("/a") == ("/", "a")
    assert split("a") == ("", "a")
    # An all-slash head is never stripped (only a *mixed* head is).
    assert split("///") == ("///", "")


def test_splitext() -> None:
    assert splitext("a.txt") == ("a", ".txt")
    assert splitext("a/b.tar.gz") == ("a/b.tar", ".gz")
    assert splitext(".hidden") == (".hidden", "")
    assert splitext("noext") == ("noext", "")


def test_splitdrive_and_splitroot() -> None:
    assert splitdrive("/a/b") == ("", "/a/b")
    assert splitroot("a/b") == ("", "", "a/b")
    assert splitroot("/a/b") == ("", "/", "a/b")
    assert splitroot("//a/b") == ("", "//", "a/b")
    assert splitroot("///a/b") == ("", "/", "//a/b")


def test_basename_and_dirname() -> None:
    assert basename("a/b/c") == "c"
    assert basename("a/b/") == ""
    assert dirname("a/b/c") == "a/b"
    assert dirname("/a") == "/"


def test_normpath() -> None:
    assert normpath("a//b") == "a/b"
    assert normpath("a/./b") == "a/b"
    assert normpath("a/b/../c") == "a/c"
    assert normpath("../a") == "../a"
    assert normpath("/../a") == "/a"
    assert normpath("") == "."
    assert normpath(".") == "."


def test_isabs_and_abspath() -> None:
    assert isabs("/a/b")
    assert not isabs("a/b")
    assert abspath("/a/b") == "/a/b"
    assert abspath("/a/./b/../c") == "/a/c"
    cwd: str = os.getcwd()
    assert abspath("x") == normpath(cwd + "/x")


def test_commonprefix_and_commonpath() -> None:
    assert commonprefix(["/usr/lib", "/usr/local"]) == "/usr/l"
    empty: list[str] = []
    assert commonprefix(empty) == ""
    assert commonpath(["/usr/lib", "/usr/local"]) == "/usr"
    assert commonpath(["a/b/c", "a/b/d"]) == "a/b"
    raised: bool = False
    try:
        commonpath(["/a", "b"])
    except ValueError:
        raised = True
    assert raised


def test_relpath() -> None:
    assert relpath("/a/b/c", "/a") == "b/c"
    assert relpath("/a", "/a/b/c") == "../.."
    assert relpath("/a/b", "/a/b") == "."


# --- stat-based predicates ---------------------------------------------- #

def test_exists_and_isdir_isfile() -> None:
    root: str = _root("stat")
    os.mkdir(root)
    f: str = root + "/f.txt"
    _mkfile(f, b"hello")
    assert exists(root)
    assert isdir(root)
    assert not isfile(root)
    assert exists(f)
    assert isfile(f)
    assert not isdir(f)
    assert not exists(root + "/missing")
    assert not lexists(root + "/missing")
    os.remove(f)
    os.rmdir(root)


def test_islink_on_non_symlink() -> None:
    root: str = _root("link")
    os.mkdir(root)
    assert not islink(root)
    os.rmdir(root)


def test_getsize() -> None:
    root: str = _root("size")
    os.mkdir(root)
    f: str = root + "/f.bin"
    _mkfile(f, b"1234567")
    assert getsize(f) == 7
    os.remove(f)
    os.rmdir(root)


def test_samefile() -> None:
    root: str = _root("same")
    os.mkdir(root)
    a: str = root + "/a.txt"
    b: str = root + "/b.txt"
    _mkfile(a, b"x")
    _mkfile(b, b"x")
    assert samefile(a, a)
    assert not samefile(a, b)
    os.remove(a)
    os.remove(b)
    os.rmdir(root)


# --- os.PathLike / os.fspath --------------------------------------------- #
# `os.DirEntry` is the stdlib's own `PathLike` implementer (real CPython
# behavior: `os.fspath(entry) == entry.path`). `os.PathLike` itself is
# re-exported from `os` (`os.py` does `from builtins import PathLike` to
# avoid an `os <-> builtins` cycle; a consumer just writes
# `from os import PathLike`, matching CPython) -- so a hand-rolled user
# implementer is portable between the CPython oracle and NatPy too.
class _UserPath(PathLike):
    _p: str

    def __init__(self, p: str) -> None:
        self._p = p

    def __fspath__(self) -> str:
        return self._p


def test_fspath_on_user_pathlike() -> None:
    up: _UserPath = _UserPath("/tmp/nat/py")
    assert fspath(up) == "/tmp/nat/py"
    as_iface: PathLike = up
    assert fspath(as_iface) == "/tmp/nat/py"
    # accepted anywhere a path is expected -- os.path's pure-string ops
    assert basename(up) == "py"
    assert dirname(up) == "/tmp/nat"
    assert splitext(_UserPath("a/b.txt"))[1] == ".txt"


def test_fspath_on_str_and_direntry() -> None:
    root: str = _root("fspath")
    os.mkdir(root)
    f: str = root + "/f.txt"
    _mkfile(f, b"z")
    assert os.fspath("plain") == "plain"
    entry_path: str = ""
    for entry in os.scandir(root):
        entry_path = os.fspath(entry)
    assert entry_path == f
    os.remove(f)
    os.rmdir(root)


def test_direntry_accepted_by_os_path() -> None:
    root: str = _root("direntry_path")
    os.mkdir(root)
    f: str = root + "/f.txt"
    _mkfile(f, b"z")
    found_base: str = ""
    found_dir: str = ""
    for entry in os.scandir(root):
        found_base = basename(entry)
        found_dir = dirname(entry)
    assert found_base == "f.txt"
    assert found_dir == root
    os.remove(f)
    os.rmdir(root)


def test_direntry_accepted_by_os_filesystem_calls() -> None:
    root: str = _root("direntry_fs")
    os.mkdir(root)
    f: str = root + "/f.txt"
    _mkfile(f, b"abc")
    for entry in os.scandir(root):
        st: os.stat_result = os.stat(entry)
        assert st.st_size == 3
    os.remove(f)
    os.rmdir(root)


def test_discovery(registry: ITestRegistry) -> None:
    if not _POSIX:
        return  # POSIX-only fixture; see the module docstring above
    registry.add_test_method(test_join, test_join.__name__)
    registry.add_test_method(test_split, test_split.__name__)
    registry.add_test_method(test_splitext, test_splitext.__name__)
    registry.add_test_method(test_splitdrive_and_splitroot, test_splitdrive_and_splitroot.__name__)
    registry.add_test_method(test_basename_and_dirname, test_basename_and_dirname.__name__)
    registry.add_test_method(test_normpath, test_normpath.__name__)
    registry.add_test_method(test_isabs_and_abspath, test_isabs_and_abspath.__name__)
    registry.add_test_method(test_commonprefix_and_commonpath, test_commonprefix_and_commonpath.__name__)
    registry.add_test_method(test_relpath, test_relpath.__name__)
    registry.add_test_method(test_exists_and_isdir_isfile, test_exists_and_isdir_isfile.__name__)
    registry.add_test_method(test_islink_on_non_symlink, test_islink_on_non_symlink.__name__)
    registry.add_test_method(test_getsize, test_getsize.__name__)
    registry.add_test_method(test_samefile, test_samefile.__name__)
    registry.add_test_method(test_fspath_on_user_pathlike, test_fspath_on_user_pathlike.__name__)
    registry.add_test_method(test_fspath_on_str_and_direntry, test_fspath_on_str_and_direntry.__name__)
    registry.add_test_method(test_direntry_accepted_by_os_path, test_direntry_accepted_by_os_path.__name__)
    registry.add_test_method(test_direntry_accepted_by_os_filesystem_calls, test_direntry_accepted_by_os_filesystem_calls.__name__)
