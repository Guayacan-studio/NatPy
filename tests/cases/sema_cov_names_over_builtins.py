# natpy-test: kind=case expect=run
# summary: names of builtins and of typing functions the module defines itself, and union members beside a
#   `global`
# exercises: 03-semantics/modules.md §3, 01-type-system/unions.md §5
from __future__ import annotations

from test_registry import ITestRegistry

COUNT: int = 0


def cast() -> int:
    return 7


def test_a_function_named_like_a_typing_one() -> None:
    assert cast() == 7


def test_a_local_named_like_a_builtin_class() -> None:
    float = 3
    assert float + 1 == 4


def shown(p: str | int) -> str:
    global COUNT
    COUNT += 1
    if isinstance(p, int):
        p = str(p + 1)
    return p


def test_a_member_rebound_beside_a_global() -> None:
    before = COUNT
    assert shown(1) == "2"
    assert shown("a") == "a"
    assert COUNT == before + 2


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_a_function_named_like_a_typing_one, test_a_function_named_like_a_typing_one.__name__)
    registry.add_test_method(test_a_local_named_like_a_builtin_class, test_a_local_named_like_a_builtin_class.__name__)
    registry.add_test_method(test_a_member_rebound_beside_a_global, test_a_member_rebound_beside_a_global.__name__)
