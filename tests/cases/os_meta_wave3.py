# natpy-test: kind=case expect=run
# summary: os (Wave 3, Group C) -- stat/lstat, scandir + DirEntry.is_dir/
#          is_file/stat, and walk (top-down + bottom-up), every assertion
#          against real-CPython `os` behavior (differential).
# exercises: 05-stdlib/modules.md's `os` row (Wave 3)

from __future__ import annotations
import os
from os import O_WRONLY, O_CREAT, O_RDONLY
from test_registry import ITestRegistry

# Every name used here IS real CPython `os` (stat / lstat / scandir /
# DirEntry / walk / open / O_WRONLY / O_CREAT), so the whole file is
# oracle-differential. Bundled: all tests share one CWD, never chdir,
# never print, and each builds a pid-unique `os_meta_<pid>_<tag>` root it
# tears down deepest-first.


def _write(path: str, data: bytes) -> None:
    fd: int = os.open(path, O_WRONLY | O_CREAT, 0o644)
    os.write(fd, data)
    os.close(fd)


def test_stat_size_and_mtime() -> None:
    root: str = "os_meta_" + str(os.getpid()) + "_stat"
    os.mkdir(root)
    p: str = root + "/f.txt"
    _write(p, b"1234567")
    st: os.stat_result = os.stat(p)
    assert st.st_size == 7
    # st_mtime is whole-second here vs CPython's sub-second float, so only
    # the sign is portable -- never compare the value across the two runs.
    assert st.st_mtime > 0.0
    os.remove(p)
    os.rmdir(root)


def test_stat_missing_raises_filenotfounderror() -> None:
    raised: bool = False
    try:
        _ = os.stat("os_meta_" + str(os.getpid()) + "_nope/x")
    except FileNotFoundError:
        raised = True
    assert raised


def test_scandir_names_and_kinds() -> None:
    root: str = "os_meta_" + str(os.getpid()) + "_scan"
    os.mkdir(root)
    for nm in ["a.txt", "b.txt", "c.txt"]:
        _write(root + "/" + nm, b"x")
    os.mkdir(root + "/sub")

    raw: list[str] = []
    for e in os.scandir(root):
        raw.append(e.name)
    names: list[str] = sorted(raw)
    assert names == ["a.txt", "b.txt", "c.txt", "sub"]

    ndir: int = 0
    nfile: int = 0
    for e in os.scandir(root):
        if e.is_dir():
            ndir += 1
        if e.is_file():
            nfile += 1
    assert ndir == 1
    assert nfile == 3

    for nm in ["a.txt", "b.txt", "c.txt"]:
        os.remove(root + "/" + nm)
    os.rmdir(root + "/sub")
    os.rmdir(root)


def test_walk_topdown_and_bottomup() -> None:
    root: str = "os_meta_" + str(os.getpid()) + "_walk"
    os.mkdir(root)
    os.mkdir(root + "/d1")
    os.mkdir(root + "/d1/d2")
    _write(root + "/a.txt", b"a")
    _write(root + "/d1/b.txt", b"b")
    _write(root + "/d1/d2/c.txt", b"c")

    # Assert only on the bare-name lists per level and their order, never
    # on the yielded dirpath string: CPython joins subdir paths with
    # `os.sep` (`\` on Windows), NatPy's walk with `/`, so a dirpath `==`
    # would diverge on the Windows oracle. `walk`'s DFS is parent-first
    # with one directory per level, so top-down order is deterministic
    # and needs no sort. A plain `for` (not a comprehension:
    # tuple-unpacking a comprehension target miscompiles) drives the
    # per-row sort.
    dnames: list[list[str]] = []
    fnames: list[list[str]] = []
    for r, dirs, files in os.walk(root):
        dnames.append(sorted(dirs))
        fnames.append(sorted(files))

    empty: list[str] = []
    assert len(fnames) == 3
    assert dnames[0] == ["d1"]
    assert fnames[0] == ["a.txt"]
    assert dnames[1] == ["d2"]
    assert fnames[1] == ["b.txt"]
    assert dnames[2] == empty
    assert fnames[2] == ["c.txt"]

    # Bottom-up: the same three levels, deepest first. Identify each level
    # by its file (unique per level) rather than its path string.
    order: list[str] = []
    for r2, dirs2, files2 in os.walk(root, False):
        order.append(sorted(files2)[0])
    assert order == ["c.txt", "b.txt", "a.txt"]

    os.remove(root + "/d1/d2/c.txt")
    os.remove(root + "/d1/b.txt")
    os.remove(root + "/a.txt")
    os.rmdir(root + "/d1/d2")
    os.rmdir(root + "/d1")
    os.rmdir(root)


def test_direntry_stat_size() -> None:
    root: str = "os_meta_" + str(os.getpid()) + "_de"
    os.mkdir(root)
    _write(root + "/known.txt", b"abcdefghij")

    size: int = -1
    for e in os.scandir(root):
        if e.name == "known.txt":
            size = e.stat().st_size
    assert size == 10

    os.remove(root + "/known.txt")
    os.rmdir(root)


def test_utime_roundtrip() -> None:
    # NatPy's utime + stat now match CPython's precision on each platform
    # (utimensat / SetFileTime, `sec + 1e-9*nsec`). Pick a binary-exact,
    # 100-ns-multiple `t` so NTFS also round-trips; assert the float to
    # CPython's own `test_os.py` tolerance and the int-ns exactly.
    root: str = "os_meta_" + str(os.getpid()) + "_ut"
    os.mkdir(root)
    p: str = root + "/f.txt"
    _write(p, b"x")

    t: float = 1_600_000_000.25
    os.utime(p, (t, t))
    st: os.stat_result = os.stat(p)
    d: float = st.st_mtime - t
    if d < 0.0:
        d = -d
    assert d < 1e-6
    assert st.st_mtime_ns == 1_600_000_000_250_000_000

    # times=None ("now") must not raise and bumps mtime forward.
    os.utime(p, None)
    assert os.stat(p).st_mtime > t

    os.remove(p)
    os.rmdir(root)


def test_lstat_matches_stat_on_regular_file() -> None:
    root: str = "os_meta_" + str(os.getpid()) + "_ls"
    os.mkdir(root)
    p: str = root + "/reg.txt"
    _write(p, b"abcde")
    a: os.stat_result = os.stat(p)
    b: os.stat_result = os.lstat(p)
    assert a.st_size == b.st_size
    assert a.st_size == 5
    assert not b_is_symlink(b)
    os.remove(p)
    os.rmdir(root)


def b_is_symlink(st: os.stat_result) -> bool:
    # 0o170000 is S_IFMT; 0o120000 is S_IFLNK. A regular file is never a
    # link on either platform.
    return (st.st_mode & 0o170000) == 0o120000


def test_readlink_of_nonsymlink_raises_oserror() -> None:
    root: str = "os_meta_" + str(os.getpid()) + "_rl"
    os.mkdir(root)
    p: str = root + "/plain.txt"
    _write(p, b"z")
    raised: bool = False
    try:
        _ = os.readlink(p)          # not a symlink -> OSError on every platform
    except OSError:
        raised = True
    assert raised
    os.remove(p)

    raised2: bool = False
    try:
        _ = os.readlink(root + "/does-not-exist")
    except OSError:
        raised2 = True
    assert raised2
    os.rmdir(root)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_stat_size_and_mtime, test_stat_size_and_mtime.__name__)
    registry.add_test_method(test_stat_missing_raises_filenotfounderror, test_stat_missing_raises_filenotfounderror.__name__)
    registry.add_test_method(test_scandir_names_and_kinds, test_scandir_names_and_kinds.__name__)
    registry.add_test_method(test_walk_topdown_and_bottomup, test_walk_topdown_and_bottomup.__name__)
    registry.add_test_method(test_direntry_stat_size, test_direntry_stat_size.__name__)
    registry.add_test_method(test_utime_roundtrip, test_utime_roundtrip.__name__)
    registry.add_test_method(test_lstat_matches_stat_on_regular_file, test_lstat_matches_stat_on_regular_file.__name__)
    registry.add_test_method(test_readlink_of_nonsymlink_raises_oserror, test_readlink_of_nonsymlink_raises_oserror.__name__)
