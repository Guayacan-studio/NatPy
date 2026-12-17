# natpy-test: kind=case expect=run
# summary: @overload signatures bind statically, each compiled from the one
#   implementation (functions-and-calls.md §11 -- overload_dispatch.py covers
#   it in depth); `typing.ContextManager` and `typing.SupportsIndex` as
#   real interfaces a user class implements (one @abstractmethod each) --
#   not erased-to-object markers anymore. `LiteralString` is gone entirely
#   (NatPy can't track literal-string-ness). `IO` is a real class in io.py.
# exercises: 05-stdlib/modules.md wave 0 (typing gaps),
#   01-type-system/classes-inheritance.md

from __future__ import annotations
from test_registry import ITestRegistry
from typing import overload, ContextManager, SupportsIndex


# ---- overload ----

@overload
def combine(a: int, b: int) -> int: ...
@overload
def combine(a: str, b: str) -> str: ...
def combine(a: int | str, b: int | str) -> int | str:
    # Checked and emitted once per stub above: `int + int` and `str + str`.
    return a + b


class Counter:
    @overload
    def bump(self) -> int: ...
    def bump(self) -> int:
        return 1


def test_overload() -> None:
    assert combine(1, 2) == 3
    assert combine("a", "b") == "ab"
    c: Counter = Counter()
    assert c.bump() == 1


# ---- ContextManager / SupportsIndex as real interfaces ----

class typing_overload_and_markers__Idx(SupportsIndex):
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __index__(self) -> int:
        return self.n


class typing_overload_and_markers__Guard(ContextManager):
    entered: int
    exited: int

    def __init__(self) -> None:
        self.entered = 0
        self.exited = 0

    def __enter__(self) -> object:
        self.entered = self.entered + 1
        return self

    def __exit__(self, exc_type: object | None, exc_value: object | None, traceback: object | None) -> bool:
        self.exited = self.exited + 1
        return False


def typing_overload_and_markers__use_index(si: SupportsIndex) -> int:
    return si.__index__()


def test_supports_index_interface() -> None:
    idx: typing_overload_and_markers__Idx = typing_overload_and_markers__Idx(5)
    assert typing_overload_and_markers__use_index(idx) == 5
    assert isinstance(idx, SupportsIndex)


def test_context_manager_interface() -> None:
    g: typing_overload_and_markers__Guard = typing_overload_and_markers__Guard()
    with g:
        assert g.entered == 1
        assert g.exited == 0
    assert g.exited == 1
    assert isinstance(g, ContextManager)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_overload, test_overload.__name__)
    registry.add_test_method(test_supports_index_interface, test_supports_index_interface.__name__)
    registry.add_test_method(test_context_manager_interface, test_context_manager_interface.__name__)
