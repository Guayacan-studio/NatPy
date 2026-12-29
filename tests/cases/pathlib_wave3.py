# natpy-test: kind=case expect=run
# summary: pathlib.Path -- construction, `/` join, string properties
#          (name/stem/suffix/suffixes/parts/anchor/is_absolute), parent/
#          parents, with_name/with_suffix/with_stem, filesystem queries
#          (exists/is_file/is_dir/stat/samefile), mutation (mkdir/rmdir/
#          unlink/rename/replace), text/bytes I/O, iterdir/glob -- every
#          assertion a byte-for-byte match against real-CPython `pathlib`
#          behavior (differential) except where the module docstring
#          documents a deliberate deviation.
# exercises: runtime/python/natpy_stdlib/pathlib.py

from __future__ import annotations
import os
import platform
from pathlib import Path, PurePosixPath
from test_registry import ITestRegistry

# POSIX-only, matching `os.path`/`pathlib.py`'s own scope (see their module
# docstrings) -- the differential oracle on Windows is `ntpath`, which
# `pathlib.py` deliberately does not implement (`PureWindowsPath` behaves
# like `PurePosixPath` there). `test_discovery` registers nothing on Windows.
_POSIX: bool = platform.system() != "Windows"


def _root(tag: str) -> str:
    return "pathlib_wave3_" + str(os.getpid()) + "_" + tag


def test_construction_and_join() -> None:
    assert str(Path("a", "b")) == "a/b"
    assert str(Path("a/b")) == "a/b"
    assert str(Path("a//b")) == "a/b"
    assert str(Path("a/./b")) == "a/b"
    assert str(Path("")) == "."
    assert str(Path(".")) == "."
    assert str(Path("a", "/b")) == "/b"
    assert str(Path("/a", "b")) == "/a/b"
    assert Path("a") / "b" == Path("a/b")
    assert str(Path("/a") / "b") == "/a/b"
    assert str(Path("/a") / "/b") == "/b"
    assert str(Path("a") / "b" / "c") == "a/b/c"
    assert Path("a") / Path("b") == Path("a/b")
    assert "a" / Path("b") == Path("a/b")
    assert str("/x" / Path("y") / Path("z")) == "/x/y/z"


def test_str_and_fspath() -> None:
    p: Path = Path("a/b.txt")
    assert str(p) == "a/b.txt"
    assert p.__fspath__() == "a/b.txt"
    assert os.fspath(p) == "a/b.txt"


def test_eq_and_hash() -> None:
    assert Path("a/b") == Path("a/b")
    assert Path("a/b") != Path("a/c")
    assert hash(Path("a/b")) == hash(Path("a/b"))
    s: set[Path] = set()
    s.add(Path("a/b"))
    s.add(Path("a/b"))
    assert len(s) == 1


def test_name_stem_suffix_suffixes() -> None:
    p: Path = Path("a/b.tar.gz")
    assert p.name == "b.tar.gz"
    assert p.stem == "b.tar"
    assert p.suffix == ".gz"
    assert p.suffixes == [".tar", ".gz"]
    assert Path("a/.bashrc").name == ".bashrc"
    assert Path("a/.bashrc").stem == ".bashrc"
    assert Path("a/.bashrc").suffix == ""
    assert len(Path("a/.bashrc").suffixes) == 0
    assert Path("noext").suffix == ""
    assert Path("/").name == ""


def test_parts_and_anchor_and_is_absolute() -> None:
    # `list(...)` on both sides: real CPython's `.parts` is a tuple, NatPy's
    # is a plain `list[str]` (documented deviation, module docstring) --
    # normalizing through `list()` keeps this assertion valid under both.
    assert list(Path("/a/b").parts) == ["/", "a", "b"]
    assert list(Path("a/b").parts) == ["a", "b"]
    assert len(Path(".").parts) == 0
    assert Path("/a/b").anchor == "/"
    assert Path("a/b").anchor == ""
    assert Path("/a").is_absolute()
    assert not Path("a").is_absolute()


def test_parent_and_parents() -> None:
    assert str(Path("a/b/c").parent) == "a/b"
    assert str(Path("a").parent) == "."
    assert str(Path(".").parent) == "."
    assert str(Path("/").parent) == "/"
    assert str(Path("/a").parent) == "/"
    parents: list[Path] = Path("a/b/c").parents
    assert len(parents) == 3
    assert str(parents[0]) == "a/b"
    assert str(parents[1]) == "a"
    assert str(parents[2]) == "."
    abs_parents: list[Path] = Path("/a/b").parents
    assert len(abs_parents) == 2
    assert str(abs_parents[0]) == "/a"
    assert str(abs_parents[1]) == "/"


def test_with_name_with_suffix_with_stem() -> None:
    assert str(Path("a/b.txt").with_name("c.py")) == "a/c.py"
    assert str(Path("a/b.txt").with_suffix(".md")) == "a/b.md"
    assert str(Path("a/b.txt").with_suffix("")) == "a/b"
    assert str(Path("a/b.tar.gz").with_suffix(".zip")) == "a/b.tar.zip"
    assert str(Path("a/b.txt").with_stem("c")) == "a/c.txt"


def test_resolve() -> None:
    cwd: str = os.getcwd()
    resolved: Path = Path("a/b").resolve()
    assert str(resolved) == cwd + "/a/b"
    assert Path("/x/y").resolve() == Path("/x/y")


def test_filesystem_queries_and_mkdir_rmdir() -> None:
    root: str = _root("fsq")
    p: Path = Path(root)
    assert not p.exists()
    p.mkdir()
    assert p.exists()
    assert p.is_dir()
    assert not p.is_file()
    assert not p.is_symlink()
    st: os.stat_result = p.stat()
    assert st.st_size >= 0
    p.rmdir()
    assert not p.exists()


def test_mkdir_parents_and_exist_ok() -> None:
    root: str = _root("mkdir_parents")
    deep: Path = Path(root) / "a" / "b"
    deep.mkdir(0o777, True, False)
    assert deep.is_dir()
    try:
        deep.mkdir()
        assert False
    except FileExistsError:
        pass
    deep.mkdir(0o777, False, True)  # exist_ok swallows the FileExistsError
    deep.rmdir()
    (Path(root) / "a").rmdir()
    Path(root).rmdir()


def test_unlink_missing_ok() -> None:
    root: str = _root("unlink")
    p: Path = Path(root)
    p.write_text("x")
    p.unlink()
    assert not p.exists()
    p.unlink(True)  # missing_ok=True: no raise
    try:
        p.unlink()
        assert False
    except FileNotFoundError:
        pass


def test_rename_and_replace() -> None:
    root: str = _root("rename")
    src: Path = Path(root + "_src")
    dst: Path = Path(root + "_dst")
    src.write_text("hello")
    renamed: Path = src.rename(dst)
    assert str(renamed) == str(dst)
    assert not src.exists()
    assert dst.exists()
    other: Path = Path(root + "_other")
    other.write_text("y")
    replaced: Path = dst.replace(other)
    assert str(replaced) == str(other)
    assert other.read_text() == "hello"
    other.unlink()


def test_samefile() -> None:
    root: str = _root("samefile")
    p: Path = Path(root)
    p.write_text("z")
    assert p.samefile(root)
    assert p.samefile(Path(root))
    p.unlink()


def test_read_write_text_and_bytes() -> None:
    root: str = _root("io")
    p: Path = Path(root)
    p.write_text("hello world")
    assert p.read_text() == "hello world"
    n: int = p.write_bytes(b"\x00\x01\x02")
    assert n == 3
    assert p.read_bytes() == b"\x00\x01\x02"
    p.unlink()


def test_iterdir() -> None:
    root: str = _root("iterdir")
    Path(root).mkdir()
    (Path(root) / "a.txt").write_text("1")
    (Path(root) / "b.txt").write_text("2")
    names: list[str] = []
    for child in Path(root).iterdir():
        names.append(child.name)
    names.sort()
    assert names == ["a.txt", "b.txt"]
    (Path(root) / "a.txt").unlink()
    (Path(root) / "b.txt").unlink()
    Path(root).rmdir()


def test_glob_star_and_question_and_bracket() -> None:
    root: str = _root("glob")
    Path(root).mkdir()
    (Path(root) / "a.txt").write_text("1")
    (Path(root) / "b.txt").write_text("2")
    (Path(root) / "c.log").write_text("3")
    star: list[str] = []
    for m in Path(root).glob("*.txt"):
        star.append(m.name)
    star.sort()
    assert star == ["a.txt", "b.txt"]
    q: list[str] = []
    for m in Path(root).glob("?.txt"):
        q.append(m.name)
    q.sort()
    assert q == ["a.txt", "b.txt"]
    bracket: list[str] = []
    for m in Path(root).glob("[ab].txt"):
        bracket.append(m.name)
    bracket.sort()
    assert bracket == ["a.txt", "b.txt"]
    (Path(root) / "a.txt").unlink()
    (Path(root) / "b.txt").unlink()
    (Path(root) / "c.log").unlink()
    Path(root).rmdir()


def test_glob_recursive_double_star() -> None:
    root: str = _root("glob_rec")
    Path(root).mkdir()
    (Path(root) / "sub").mkdir()
    (Path(root) / "top.txt").write_text("1")
    (Path(root) / "sub" / "nested.txt").write_text("2")
    found: list[str] = []
    for m in Path(root).glob("**/*.txt"):
        found.append(m.name)
    found.sort()
    assert found == ["nested.txt", "top.txt"]
    (Path(root) / "top.txt").unlink()
    (Path(root) / "sub" / "nested.txt").unlink()
    (Path(root) / "sub").rmdir()
    Path(root).rmdir()


def test_pure_posix_path_is_opaque_identifier() -> None:
    a: PurePosixPath = PurePosixPath("x", "y")
    assert str(a) == "x/y"


def test_discovery(registry: ITestRegistry) -> None:
    if not _POSIX:
        return  # POSIX-only fixture; see the module docstring above
    registry.add_test_method(test_construction_and_join, test_construction_and_join.__name__)
    registry.add_test_method(test_str_and_fspath, test_str_and_fspath.__name__)
    registry.add_test_method(test_eq_and_hash, test_eq_and_hash.__name__)
    registry.add_test_method(test_name_stem_suffix_suffixes, test_name_stem_suffix_suffixes.__name__)
    registry.add_test_method(test_parts_and_anchor_and_is_absolute, test_parts_and_anchor_and_is_absolute.__name__)
    registry.add_test_method(test_parent_and_parents, test_parent_and_parents.__name__)
    registry.add_test_method(test_with_name_with_suffix_with_stem, test_with_name_with_suffix_with_stem.__name__)
    registry.add_test_method(test_resolve, test_resolve.__name__)
    registry.add_test_method(test_filesystem_queries_and_mkdir_rmdir, test_filesystem_queries_and_mkdir_rmdir.__name__)
    registry.add_test_method(test_mkdir_parents_and_exist_ok, test_mkdir_parents_and_exist_ok.__name__)
    registry.add_test_method(test_unlink_missing_ok, test_unlink_missing_ok.__name__)
    registry.add_test_method(test_rename_and_replace, test_rename_and_replace.__name__)
    registry.add_test_method(test_samefile, test_samefile.__name__)
    registry.add_test_method(test_read_write_text_and_bytes, test_read_write_text_and_bytes.__name__)
    registry.add_test_method(test_iterdir, test_iterdir.__name__)
    registry.add_test_method(test_glob_star_and_question_and_bracket, test_glob_star_and_question_and_bracket.__name__)
    registry.add_test_method(test_glob_recursive_double_star, test_glob_recursive_double_star.__name__)
    registry.add_test_method(test_pure_posix_path_is_opaque_identifier, test_pure_posix_path_is_opaque_identifier.__name__)
