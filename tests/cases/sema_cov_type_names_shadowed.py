# natpy-test: kind=case expect=run
# summary: a class of the program named like a typing form or a library marker is that class, subscripted or not
from __future__ import annotations

from test_registry import ITestRegistry


class Union[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v


class Any:
    k: int = 5


class Generic:
    k: int = 6


class BaseException:
    k: int = 7


class Flag:
    k: int = 8


def own_classes(a: Union[int], b: Any, c: Generic, d: BaseException, e: Flag) -> list[int]:
    return [a.v, b.k, c.k, d.k, e.k]


def test_own_classes_named_like_forms() -> None:
    assert own_classes(Union(4), Any(), Generic(), BaseException(), Flag()) == [4, 5, 6, 7, 8]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_own_classes_named_like_forms, test_own_classes_named_like_forms.__name__)
