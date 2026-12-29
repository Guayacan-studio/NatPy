# natpy-test: kind=case expect=run
# summary: os and shutil at their edges -- the process environment, descriptors and pipes that fail, os.popen's stream,
#   renames that prune, walk over links and missing directories, which, and copies, moves and deletions that are refused
# exercises: runtime/python/natpy_stdlib/os.py, runtime/python/natpy_stdlib/shutil.py

from __future__ import annotations
import io
import os
import os.path
import platform
import shutil
from typing import Callable
from test_registry import ITestRegistry

_POSIX: bool = platform.system() != "Windows"


def _root(tag: str) -> str:
    return "stdlib_cov_os_" + str(os.getpid()) + "_" + tag


def _sh(command: str) -> None:
    os.popen(command).close()


def _write(path: str, text: str) -> None:
    with io.open(path, "w") as f:
        f.write(text)


def _read(path: str) -> str:
    with io.open(path) as f:
        return f.read()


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
    except IsADirectoryError:
        return "IsADirectoryError"
    except shutil.SameFileError:
        return "SameFileError"
    except shutil.Error as e:
        return "Error: " + str(e)
    except OSError as e:
        return "OSError " + str(e.errno)
    return "nothing"


def test_environment() -> None:
    os.environ["STDLIB_COV"] = "a=b"
    assert "a=b" in list(os.environ.values()) and ("STDLIB_COV", "a=b") in list(os.environ.items())
    os.putenv("STDLIB_COV", "direct")
    assert os.environ["STDLIB_COV"] == "a=b"
    os.unsetenv("STDLIB_COV")
    del os.environ["STDLIB_COV"]
    assert "STDLIB_COV" not in os.environ
    assert _error(lambda: os.putenv("", "x")) == "OSError 22"
    assert _error(lambda: os.unsetenv("a=b")) == "OSError 22"


def test_working_directory() -> None:
    before: str = os.getcwd()
    gone: str = os.path.abspath(_root("cwd"))
    os.mkdir(gone)
    os.chdir(gone)
    os.rmdir(gone)
    result: str = _error(lambda: os.getcwd())
    os.chdir(before)
    assert result == "FileNotFoundError"
    assert _error(lambda: os.chdir(gone)) == "FileNotFoundError"


def test_descriptors() -> None:
    r, w = os.pipe()
    assert os.write(w, b"") == 0 and os.write(w, b"abc") == 3
    assert os.read(r, 0) == b"" and os.read(r, 2) == b"ab" and os.read(r, 9) == b"c"
    assert _error(lambda: os.read(r, -1)) == "OSError 22"
    os.close(w)
    assert os.read(r, 1) == b""
    os.close(r)
    assert _error(lambda: os.read(r, 1)) == "OSError 9" and _error(lambda: os.write(r, b"x")) == "OSError 9"
    assert _error(lambda: os.fsync(r)) == "OSError 9" and _error(lambda: os.close(r)) == "OSError 9"
    assert _error(lambda: os.kill(999999999, 0)) == "OSError 3"
    os.sync()


def test_popen() -> None:
    p = os.popen("printf 'a\\r\\nb\\rc\\n\\nlast'")
    assert p.readline() == "a\n" and p.readline() == "b\n"
    assert p.readline() == "c\n"
    rest: str = p.read()
    assert p.close() is None and p.close() is None
    assert rest == "\nlast"
    cr = os.popen("printf 'a\\rb\\r\\nc\\r'")
    assert cr.readline() == "a\n" and cr.read() == "b\nc\n"
    cr.close()
    end = os.popen("printf 'x\\r'")
    assert end.readline() == "x\n" and end.readline() == ""
    end.close()
    path: str = _root("popen")
    q = os.popen("cat > " + path, "w")
    assert q.write("") == 0 and q.write("to the child") == 12
    q.close()
    assert _read(path) == "to the child"
    os.remove(path)
    assert os.popen("exit 3").close() == 768
    assert _error(lambda: p.read()) == _error(lambda: p.readline()) == "ValueError: I/O operation on closed file."
    assert _error(lambda: q.write("x")) == "ValueError: I/O operation on closed file."
    assert _error(lambda: os.popen("true", "x")) == "ValueError: invalid mode 'x'"


def test_rename_and_prune() -> None:
    root: str = _root("prune")
    os.makedirs(root + "/a/b")
    os.makedirs(root + "/keep")
    _write(root + "/a/b/f", "x")
    pid: str = str(os.getpid())
    _write("stdlib_cov_os_plain" + pid, "y")
    os.renames("stdlib_cov_os_plain" + pid, "stdlib_cov_os_moved" + pid)
    os.remove("stdlib_cov_os_moved" + pid)
    os.renames(root + "/a/b/f", root + "/new/g")
    assert os.path.exists(root + "/new/g") and not os.path.exists(root + "/a")
    os.mkdir("stdlib_cov_os_alone" + pid)
    os.removedirs("stdlib_cov_os_alone" + pid)
    assert _error(lambda: os.rename(root + "/no", root + "/x")) == "FileNotFoundError"
    assert _error(lambda: os.replace(root + "/no", root + "/x")) == "FileNotFoundError"
    assert _error(lambda: os.utime(root + "/no")) == "FileNotFoundError"
    assert _error(lambda: os.utime(root + "/no", (1.0, 2.0))) == "FileNotFoundError"
    shutil.rmtree(root)


def _walked(top: str, follow: bool) -> list[str]:
    out: list[str] = []
    for where, dirs, files in os.walk(top, followlinks=follow):
        out.append(where[len(top):] + ":" + ",".join(sorted(dirs)) + ":" + ",".join(sorted(files)))
    return sorted(out)


def test_scan_and_walk() -> None:
    root: str = _root("walk")
    os.makedirs(root + "/d/e")
    _write(root + "/f", "")
    _sh("ln -s d " + root + "/l; ln -s no " + root + "/broken; ln -s f " + root + "/lf")
    assert _walked(root, False) == ["/d/e::", "/d:e:", ":d,l:broken,f,lf"]
    assert _walked(root, True) == ["/d/e::", "/d:e:", "/l/e::", "/l:e:", ":d,l:broken,f,lf"]
    assert _walked(root + "/none", False) == []
    kinds: list[str] = []
    for e in os.scandir(root + "/"):
        kinds.append(f"{e.name} {e.is_dir():d}{e.is_file():d}{e.is_symlink():d} {e.path == root + '/' + e.name}")
    assert sorted(kinds) == ["broken 001 True", "d 100 True", "f 010 True", "l 101 True", "lf 011 True"]
    device: list[os.DirEntry] = [e for e in os.scandir("/dev") if e.name == "null"]
    assert not device[0].is_dir() and not device[0].is_file() and not device[0].is_symlink()
    for e in os.scandir(root):
        break
    assert os.readlink(root + "/l") == "d" and _error(lambda: os.readlink(root + "/f")) == "OSError 22"
    shutil.rmtree(root)


def test_which() -> None:
    root: str = _root("which")
    os.makedirs(root + "/one")
    os.makedirs(root + "/two")
    _write(root + "/two/tool", "")
    _sh("chmod +x " + root + "/two/tool")
    search: str = root + "/one:" + root + "/one:" + root + "/two"
    assert shutil.which("tool", path=search) == root + "/two/tool"
    assert shutil.which("tool", path=root + "/one") is None and shutil.which("tool", path="") is None
    assert shutil.which(root + "/two/tool") == root + "/two/tool" and shutil.which(root + "/no") is None
    assert shutil.which("sh") is not None
    shutil.rmtree(root)


def test_copy() -> None:
    root: str = _root("copy")
    os.makedirs(root + "/tree/in")
    _write(root + "/a", "aaa")
    _write(root + "/tree/in/b", "b")
    out: io.BytesIO = io.BytesIO()
    shutil.copyfileobj(io.BytesIO(b"abcdefg"), out, 3)
    assert out.getvalue() == b"abcdefg"
    _sh("ln " + root + "/a " + root + "/hard")
    assert _error(lambda: shutil.copyfile(root + "/a", root + "/hard")) == "SameFileError"
    assert _error(lambda: shutil.copyfile(root + "/no", root + "/x")) == "FileNotFoundError"
    assert _error(lambda: shutil.copyfile(root + "/no", root + "/a")) == "FileNotFoundError"
    assert _error(lambda: shutil.copyfile(root + "/tree", root + "/x")) == "IsADirectoryError"
    assert _error(lambda: shutil.copyfile(root + "/a", root + "/no/x")) == "FileNotFoundError"
    assert _error(lambda: shutil.copyfile("/dev/null", root + "/z")) == "nothing"
    assert shutil.copy(root + "/a", root + "/tree") == root + "/tree/a"
    shutil.copytree(root + "/tree", root + "/tree2")
    assert _read(root + "/tree2/in/b") == "b"
    assert _error(lambda: shutil.copytree(root + "/tree", root + "/tree2")) == "FileExistsError"
    shutil.rmtree(root)


def test_remove_tree() -> None:
    root: str = _root("remove")
    os.makedirs(root + "/d")
    _write(root + "/d/f", "")
    _sh("cd " + root + " && ln -s d l && mkdir e && ln -s ../d e/l")
    assert _error(lambda: shutil.rmtree(root + "/l")).startswith("OSError")
    shutil.rmtree(root + "/l", ignore_errors=True)
    assert os.path.islink(root + "/l")
    shutil.rmtree(root + "/e")
    assert os.path.exists(root + "/d/f")
    shutil.rmtree(root + "/none", ignore_errors=True)
    assert _error(lambda: shutil.rmtree(root + "/none")) == "FileNotFoundError"
    shutil.rmtree(root)


def test_move() -> None:
    root: str = _root("move")
    os.makedirs(root + "/d/sub")
    os.makedirs(root + "/shut")
    _write(root + "/d/f", "f")
    _write(root + "/f", "other")
    _write(root + "/shut/g", "old")
    assert _error(lambda: shutil.move(root + "/f", root + "/d")) == \
        "Error: Destination path '" + root + "/d/f' already exists"
    # A directory never moves into itself, nor is it lost.
    assert _error(lambda: shutil.move(root + "/d", root + "/d/sub")).startswith("Error: Cannot move a directory")
    assert _error(lambda: shutil.move(root + "/d", root + "/d/x")).startswith("Error: Cannot move a directory")
    assert _read(root + "/d/f") == "f"
    assert _error(lambda: shutil.move(root + "/no", root + "/x")) == "FileNotFoundError"
    # Renaming into a directory that takes no new names fails, writing to a file in it does not.
    _sh("chmod 555 " + root + "/shut")
    assert shutil.move(root + "/f", root + "/shut/g") == root + "/shut/g"
    assert _read(root + "/shut/g") == "other" and not os.path.exists(root + "/f")
    _sh("chmod 755 " + root + "/shut")
    # A rename does not make the directories above its target, the copy that replaces it does.
    assert shutil.move(root + "/d", root + "/made/here/d") == root + "/made/here/d"
    assert _read(root + "/made/here/d/f") == "f" and not os.path.exists(root + "/d")
    os.rename(root + "/made/here/d", root + "/d")
    # Another device, where the system has one at hand.
    if os.path.isdir("/dev/shm"):
        away: str = "/dev/shm/" + root
        shutil.move(root + "/d", away)
        assert _read(away + "/f") == "f" and not os.path.exists(root + "/d")
        shutil.rmtree(away)
    shutil.rmtree(root)


def test_discovery(registry: ITestRegistry) -> None:
    if _POSIX:
        registry.add_test_method(test_environment, test_environment.__name__)
        registry.add_test_method(test_working_directory, test_working_directory.__name__)
        registry.add_test_method(test_descriptors, test_descriptors.__name__)
        registry.add_test_method(test_popen, test_popen.__name__)
        registry.add_test_method(test_rename_and_prune, test_rename_and_prune.__name__)
        registry.add_test_method(test_scan_and_walk, test_scan_and_walk.__name__)
        registry.add_test_method(test_which, test_which.__name__)
        registry.add_test_method(test_copy, test_copy.__name__)
        registry.add_test_method(test_remove_tree, test_remove_tree.__name__)
        registry.add_test_method(test_move, test_move.__name__)
