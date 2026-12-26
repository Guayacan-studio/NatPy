# natpy-test: kind=case expect=run
# summary: classes over an exception and mixins in any order, generic ones too, and an explicit object base
# exercises: 02-runtime-library/exceptions.md §5
from __future__ import annotations

from test_registry import ITestRegistry


def show(*xs: object | None) -> str:
    return " ".join([str(x) for x in xs])


class A(object):
    def __eq__(self, o: object) -> bool:
        return True

    def __hash__(self) -> int:
        return 1


class M1:
    pass


class M2:
    pass


class B(M1, M2, object):
    pass


class Ex(ValueError, M1):
    pass


class Ex2(M1, ValueError):
    pass


class Ex3(Ex, M2):
    n: int = 3


class G[T](ValueError):
    pass


class G2(G[int], M1):
    pass


class G3[T](G[T], M1):
    v: int = 1


class E4(KeyError):
    pass


class O(
    object,
):
    x: int = 2


def test_b() -> None:
    assert show(
        A() == A(), hash(A()), Ex("a"), Ex2("b"), Ex3("c").n, G2("d"), G3[int]("x").v, type(E4("q")).__name__, O().x
    ) == ("True 1 a b 3 d 1 E4 2")


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_b, test_b.__name__)
