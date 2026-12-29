# natpy-test: kind=case expect=run
# summary: every way to reach the nested module `os.path` -- `import os` + `os.path.f()`, `import os.path`,
#          `from os import path`, `import os as o` + `o.path.f()`, `import os.path as osp`, and a
#          module-qualified constant (`os.path.sep`) -- all bind the same module
# exercises: 03-semantics/modules.md (§2a), runtime/python/natpy_stdlib/os/path.py
from __future__ import annotations

import os
import os as o
import os.path as osp
import platform
from os import path
from os import path as path_alias
from test_registry import ITestRegistry

# The assertions spell POSIX results (`a/b`, `/`); `ntpath` answers differently, and the point of
# the fixture is which module each spelling reaches, not the Windows path rules.
_POSIX: bool = platform.system() != "Windows"


def test_attribute_chain() -> None:
    assert os.path.join("a", "b") == "a/b"
    assert os.path.basename("/x/y.txt") == "y.txt"
    assert os.path.dirname("/x/y.txt") == "/x"
    assert os.path.splitext("f.tar") == ("f", ".tar")
    assert os.path.isabs("/x") and not os.path.isabs("x")
    assert os.path.sep == "/"


def test_alias_chain() -> None:
    assert o.path.join("a", "b") == "a/b"
    assert o.getcwd() == os.getcwd()


def test_dotted_alias() -> None:
    assert osp.join("c", "d") == "c/d"
    assert osp.sep == os.path.sep


def test_from_import_submodule() -> None:
    assert path.join("e", "f") == "e/f"
    assert path_alias.normpath("a/../b") == "b"
    joined = path.join("g", "h")
    assert path.split(joined) == ("g", "h")


def test_discovery(registry: ITestRegistry) -> None:
    if not _POSIX:
        return  # POSIX-only fixture; see the comment above
    registry.add_test_method(test_attribute_chain, test_attribute_chain.__name__)
    registry.add_test_method(test_alias_chain, test_alias_chain.__name__)
    registry.add_test_method(test_dotted_alias, test_dotted_alias.__name__)
    registry.add_test_method(test_from_import_submodule, test_from_import_submodule.__name__)
