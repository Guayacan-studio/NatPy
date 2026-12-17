# natpy-test: kind=case expect=run
# summary: `object()` builds a fresh featureless instance -- an unannotated local, a bare `Final`
#   module variable and a sentinel default (a free function's and a class method's) -- and a module
#   variable named by a method's parameter default is visible in the class body that declares it.
# exercises: docs/01-type-system/memory-model.md (`object`), docs/03-semantics/functions-and-calls.md §6 (defaults)

from __future__ import annotations

from typing import Final

from test_registry import ITestRegistry


object_sentinel___UNSPECIFIED: Final = object()


def object_sentinel__describe(result: object | None = object_sentinel___UNSPECIFIED) -> str:
    if result is object_sentinel___UNSPECIFIED:
        return "unspecified"
    if result is None:
        return "none"
    return "value"


class object_sentinel__Closer:
    closed: int

    def __init__(self) -> None:
        self.closed = 0

    def close(self, result: object | None = object_sentinel___UNSPECIFIED) -> str:
        self.closed += 1
        if result is object_sentinel___UNSPECIFIED:
            return "unspecified"
        if result is None:
            return "none"
        return "value"


def test_local_object_is_unique() -> None:
    a = object()
    b = object()
    assert a is a
    assert a is not b
    assert a is not object_sentinel___UNSPECIFIED


def test_function_default_tells_omitted_from_none() -> None:
    assert object_sentinel__describe() == "unspecified"
    assert object_sentinel__describe(None) == "none"
    assert object_sentinel__describe(3) == "value"
    assert object_sentinel__describe(object_sentinel___UNSPECIFIED) == "unspecified"


def test_method_default_tells_omitted_from_none() -> None:
    c = object_sentinel__Closer()
    assert c.close() == "unspecified"
    assert c.close(None) == "none"
    assert c.close("done") == "value"
    assert c.closed == 3


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_local_object_is_unique, test_local_object_is_unique.__name__)
    registry.add_test_method(
        test_function_default_tells_omitted_from_none, test_function_default_tells_omitted_from_none.__name__
    )
    registry.add_test_method(
        test_method_default_tells_omitted_from_none, test_method_default_tells_omitted_from_none.__name__
    )
