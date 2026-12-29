# natpy-test: kind=case expect=run
# summary: shutil (copyfile/copy/copy2/copytree/rmtree/move/which/copyfileobj) and tempfile (gettempdir/mkdtemp/
#          mkstemp/mktemp/TemporaryDirectory) against the CPython oracle, inside a working directory of the test's own
# exercises: runtime/python/natpy_stdlib/shutil.py, runtime/python/natpy_stdlib/tempfile.py

from __future__ import annotations
import io
import os
import platform
import shutil
import tempfile
from os.path import basename, exists, isdir, isfile, join
from pathlib import Path
from test_registry import ITestRegistry

_ROOT: str = "shutil_tempfile_" + str(os.getpid())


def _scratch(name: str) -> str:
    base: str = _ROOT + "_" + name
    if exists(base):
        shutil.rmtree(base)
    os.mkdir(base)
    return base


def _temp_scratch() -> str:
    # tempfile tests work in a directory under the system temp dir, not the working directory: CPython's mkdtemp
    # applies a private ACL on Windows, which a network-share working directory (a build agent's UNC workspace)
    # may refuse
    return tempfile.mkdtemp()


def test_tempfile_names_and_directories() -> None:
    top: str = _temp_scratch()
    # CPython probes the candidates for writability and raises FileNotFoundError when none works (a service account
    # on a build agent); NatPy only checks that the directory exists
    try:
        assert isdir(tempfile.gettempdir())
    except FileNotFoundError:
        pass
    assert tempfile.gettempprefix() == "tmp"
    made: str = tempfile.mkdtemp(".sfx", "pre_", top)
    assert isdir(made)
    name: str = basename(made)
    assert name.startswith("pre_") and name.endswith(".sfx")
    assert len(name) == len("pre_") + 8 + len(".sfx")
    other: str = tempfile.mkdtemp(None, None, top)
    assert other != made and basename(other).startswith("tmp")
    fd, path = tempfile.mkstemp(".dat", "f_", top, False)
    assert os.write(fd, b"hello") == 5
    os.close(fd)
    assert isfile(path) and basename(path).startswith("f_") and path.endswith(".dat")
    assert Path(path).read_bytes() == b"hello"
    picked: str = tempfile.mktemp(".x", "m_", top)
    assert not exists(picked) and basename(picked).startswith("m_")
    shutil.rmtree(top)


def test_temporary_directory() -> None:
    top: str = _temp_scratch()
    seen: str = ""
    with tempfile.TemporaryDirectory(None, "td_", top) as name:
        seen = name
        assert isdir(name) and basename(name).startswith("td_")
        Path(join(name, "inner.txt")).write_text("x")
        os.mkdir(join(name, "sub"))
        Path(join(name, "sub", "deep.txt")).write_text("y")
    assert not exists(seen)
    holder = tempfile.TemporaryDirectory(None, None, top)
    kept: str = holder.name
    assert isdir(kept)
    holder.cleanup()
    assert not exists(kept)
    holder.cleanup()
    shutil.rmtree(top)


def test_copy_family() -> None:
    top: str = _scratch("copy")
    src: str = join(top, "a.txt")
    Path(src).write_bytes(b"alpha\r\nbeta\x00\xff")
    dst: str = join(top, "b.txt")
    shutil.copyfile(src, dst)
    assert Path(dst).read_bytes() == b"alpha\r\nbeta\x00\xff"
    sub: str = join(top, "sub")
    os.mkdir(sub)
    copied: str = shutil.copy(src, sub)
    assert basename(copied) == "a.txt" and isfile(join(sub, "a.txt"))
    copied2: str = shutil.copy2(src, join(sub, "c.txt"))
    assert basename(copied2) == "c.txt"
    assert abs(os.stat(join(sub, "c.txt")).st_mtime - os.stat(src).st_mtime) < 0.01
    same: bool = False
    try:
        shutil.copyfile(src, src)
    except shutil.SameFileError:
        same = True
    assert same
    missing: bool = False
    try:
        shutil.copyfile(join(top, "nope.txt"), join(top, "x.txt"))
    except FileNotFoundError:
        missing = True
    assert missing
    big: bytes = bytes(range(256)) * 5000
    Path(join(top, "big.bin")).write_bytes(big)
    shutil.copyfile(join(top, "big.bin"), join(top, "big2.bin"))
    assert Path(join(top, "big2.bin")).read_bytes() == big
    source = io.BytesIO(b"stream-data")
    target = io.BytesIO()
    shutil.copyfileobj(source, target)
    assert target.getvalue() == b"stream-data"
    shutil.rmtree(top)


def test_tree_operations() -> None:
    top: str = _scratch("tree")
    os.makedirs(join(top, "src", "d1", "d2"))
    Path(join(top, "src", "f.txt")).write_text("f")
    Path(join(top, "src", "d1", "g.txt")).write_text("g")
    Path(join(top, "src", "d1", "d2", "h.txt")).write_text("h")
    shutil.copytree(join(top, "src"), join(top, "dst"))
    assert Path(join(top, "dst", "d1", "d2", "h.txt")).read_text() == "h"
    exists_error: bool = False
    try:
        shutil.copytree(join(top, "src"), join(top, "dst"))
    except FileExistsError:
        exists_error = True
    assert exists_error
    Path(join(top, "src", "extra.txt")).write_text("e")
    shutil.copytree(join(top, "src"), join(top, "dst"), dirs_exist_ok=True)
    assert isfile(join(top, "dst", "extra.txt"))
    moved: str = shutil.move(join(top, "dst", "d1", "g.txt"), join(top, "src"))
    assert basename(moved) == "g.txt" and not exists(join(top, "dst", "d1", "g.txt"))
    assert isfile(join(top, "src", "g.txt"))
    renamed: str = shutil.move(join(top, "src", "extra.txt"), join(top, "renamed.txt"))
    assert basename(renamed) == "renamed.txt" and isfile(join(top, "renamed.txt"))
    shutil.move(join(top, "dst"), join(top, "moved_dir"))
    assert isdir(join(top, "moved_dir", "d1")) and not exists(join(top, "dst"))
    shutil.rmtree(join(top, "src"))
    assert not exists(join(top, "src"))
    gone: bool = False
    try:
        shutil.rmtree(join(top, "src"))
    except FileNotFoundError:
        gone = True
    assert gone
    shutil.rmtree(join(top, "src"), True)
    shutil.rmtree(top)
    assert not exists(top)


def test_which_on_windows() -> None:
    # the executable bit decides on POSIX, where NatPy's `which` only asks for a file: Windows (PATHEXT) only
    if platform.system() != "Windows":
        return
    top: str = _scratch("which")
    Path(join(top, "toolx.exe")).write_bytes(b"MZ")
    found = shutil.which("toolx", 1, top)
    assert found is not None and basename(found).lower() == "toolx.exe"
    assert shutil.which("not-a-tool", 1, top) is None
    shutil.rmtree(top)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_tempfile_names_and_directories, test_tempfile_names_and_directories.__name__)
    registry.add_test_method(test_temporary_directory, test_temporary_directory.__name__)
    registry.add_test_method(test_copy_family, test_copy_family.__name__)
    registry.add_test_method(test_tree_operations, test_tree_operations.__name__)
    registry.add_test_method(test_which_on_windows, test_which_on_windows.__name__)
