# natpy-test: kind=case expect=run
# summary: os (Wave 3 filesystem namespace) -- mkdir/makedirs/rmdir/removedirs,
#          remove/unlink, rename/renames/replace, and errno->OSError
#          classification (FileExistsError, FileNotFoundError, plain OSError
#          on a non-empty rmdir), every assertion a byte-for-byte match
#          against real-CPython `os` behavior (differential).
# exercises: 05-stdlib/modules.md's `os` row (Wave 3 expansion)

from __future__ import annotations
import os
import platform
# `from os import O_*` (not `os.O_*`): these are `<fcntl.h>` macros
# undef-captured in os.py's header; only the from-import form emits the
# consumer-side `#undef` that lets the bare name resolve to the real
# module constant instead of re-expanding to the platform macro (the same
# mechanism `from io import SEEK_SET` relies on). Real CPython attributes,
# so this stays oracle-differential.
from os import O_RDONLY, O_WRONLY, O_CREAT, O_TRUNC
from test_registry import ITestRegistry

# Every kind=case fixture is bundled into ONE process with a shared CWD.
# Each test therefore builds a root dir unique to this process
# ("os_fs_" + pid + "_" + tag), works entirely inside it, and removes
# everything it created at the end (files via os.remove, dirs via
# os.rmdir, deepest first). No test ever calls os.chdir or prints a path.


def _mkfile(p: str) -> None:
    fd: int = os.open(p, O_WRONLY | O_CREAT | O_TRUNC, 0o644)
    os.close(fd)


def _root(tag: str) -> str:
    return "os_fs_" + str(os.getpid()) + "_" + tag


def test_mkdir_twice_raises_fileexistserror() -> None:
    root: str = _root("mkdir")
    os.mkdir(root)
    os.mkdir(root + "/sub")
    raised: bool = False
    try:
        os.mkdir(root + "/sub")
    except FileExistsError:
        raised = True
    assert raised
    os.rmdir(root + "/sub")
    os.rmdir(root)


def test_makedirs_creates_chain_and_exist_ok() -> None:
    root: str = _root("makedirs")
    os.mkdir(root)
    os.makedirs(root + "/a/b/c")
    # The whole chain is now real -- rmdir of the leaf would fail if it
    # were missing.
    raised: bool = False
    try:
        os.makedirs(root + "/a/b/c")
    except FileExistsError:
        raised = True
    assert raised
    # exist_ok=True swallows the FileExistsError.
    os.makedirs(root + "/a/b/c", exist_ok=True)
    os.rmdir(root + "/a/b/c")
    os.rmdir(root + "/a/b")
    os.rmdir(root + "/a")
    os.rmdir(root)


def test_remove_then_remove_again_raises_filenotfounderror() -> None:
    root: str = _root("remove")
    os.mkdir(root)
    p: str = root + "/f.txt"
    _mkfile(p)
    os.remove(p)
    raised: bool = False
    try:
        os.remove(p)
    except FileNotFoundError:
        raised = True
    assert raised
    os.rmdir(root)


def test_unlink_matches_remove() -> None:
    root: str = _root("unlink")
    os.mkdir(root)
    p: str = root + "/f.txt"
    _mkfile(p)
    os.unlink(p)
    raised: bool = False
    try:
        os.unlink(p)
    except FileNotFoundError:
        raised = True
    assert raised
    os.rmdir(root)


def test_rename_moves_file() -> None:
    root: str = _root("rename")
    os.mkdir(root)
    _mkfile(root + "/x")
    os.rename(root + "/x", root + "/y")
    raised: bool = False
    try:
        _ = os.open(root + "/x", O_RDONLY)
    except FileNotFoundError:
        raised = True
    assert raised
    fd: int = os.open(root + "/y", O_RDONLY)
    os.close(fd)
    os.remove(root + "/y")
    os.rmdir(root)


def test_replace_over_existing_dest() -> None:
    root: str = _root("replace")
    os.mkdir(root)
    _mkfile(root + "/y")
    _mkfile(root + "/z")
    os.replace(root + "/y", root + "/z")
    raised: bool = False
    try:
        _ = os.open(root + "/y", O_RDONLY)
    except FileNotFoundError:
        raised = True
    assert raised
    fd: int = os.open(root + "/z", O_RDONLY)
    os.close(fd)
    os.remove(root + "/z")
    os.rmdir(root)


def test_rmdir_nonempty_raises_then_succeeds() -> None:
    root: str = _root("rmdir")
    os.mkdir(root)
    os.mkdir(root + "/d")
    _mkfile(root + "/d/f")
    raised: bool = False
    try:
        os.rmdir(root + "/d")
    except OSError:
        raised = True
    assert raised
    os.remove(root + "/d/f")
    os.rmdir(root + "/d")
    os.rmdir(root)


def test_removedirs_prunes_chain() -> None:
    root: str = _root("removedirs")
    os.mkdir(root)
    os.makedirs(root + "/a/b/c")
    # A sentinel file keeps `root` non-empty so the prune walk removes
    # c, b, a and then stops (OSError swallowed) at `root`.
    _mkfile(root + "/keep")
    os.removedirs(root + "/a/b/c")
    raised: bool = False
    try:
        os.rmdir(root + "/a")
    except FileNotFoundError:
        raised = True
    assert raised
    # root survived because it still held "keep".
    os.remove(root + "/keep")
    os.rmdir(root)


def test_renames_moves_and_prunes_source() -> None:
    root: str = _root("renames")
    os.mkdir(root)
    os.mkdir(root + "/p")
    _mkfile(root + "/p/q.txt")
    os.renames(root + "/p/q.txt", root + "/r/s.txt")
    fd: int = os.open(root + "/r/s.txt", O_RDONLY)
    os.close(fd)
    raised: bool = False
    try:
        os.rmdir(root + "/p")
    except FileNotFoundError:
        raised = True
    assert raised
    os.remove(root + "/r/s.txt")
    os.rmdir(root + "/r")
    os.rmdir(root)


def test_rename_over_existing_dest_platform_split() -> None:
    # CPython's own POSIX-vs-Windows split, reproduced by NatPy's rename_:
    # POSIX rename(2) silently replaces an existing dst; Windows
    # (MoveFileExW without MOVEFILE_REPLACE_EXISTING) raises FileExistsError.
    # Branch the expectation on platform.system() so both runs agree.
    root: str = _root("ren_ex")
    os.mkdir(root)
    a: str = root + "/a"
    b: str = root + "/b"
    _mkfile(a)
    _mkfile(b)
    if platform.system() == "Windows":
        raised: bool = False
        try:
            os.rename(a, b)
        except FileExistsError:
            raised = True
        assert raised
        os.remove(a)
        os.remove(b)
    else:
        os.rename(a, b)                       # silently replaces b
        gone: bool = False
        try:
            _ = os.open(a, O_RDONLY)
        except FileNotFoundError:
            gone = True
        assert gone
        os.remove(b)
    os.rmdir(root)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_mkdir_twice_raises_fileexistserror, test_mkdir_twice_raises_fileexistserror.__name__)
    registry.add_test_method(test_makedirs_creates_chain_and_exist_ok, test_makedirs_creates_chain_and_exist_ok.__name__)
    registry.add_test_method(test_remove_then_remove_again_raises_filenotfounderror, test_remove_then_remove_again_raises_filenotfounderror.__name__)
    registry.add_test_method(test_unlink_matches_remove, test_unlink_matches_remove.__name__)
    registry.add_test_method(test_rename_moves_file, test_rename_moves_file.__name__)
    registry.add_test_method(test_replace_over_existing_dest, test_replace_over_existing_dest.__name__)
    registry.add_test_method(test_rmdir_nonempty_raises_then_succeeds, test_rmdir_nonempty_raises_then_succeeds.__name__)
    registry.add_test_method(test_removedirs_prunes_chain, test_removedirs_prunes_chain.__name__)
    registry.add_test_method(test_renames_moves_and_prunes_source, test_renames_moves_and_prunes_source.__name__)
    registry.add_test_method(test_rename_over_existing_dest_platform_split, test_rename_over_existing_dest_platform_split.__name__)
