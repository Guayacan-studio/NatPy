# natpy-test: kind=case expect=run
# summary: `//`, `%`, `**` and `divmod` of a type parameter constrained to numbers; the None a call returns compared with
#   a number or a tuple and as an operand of `or`; None against an `__eq__` that takes it; `sum`/`min`/`max` over a
#   generator expression whose start or default runs between the iterable and the items; functions and lambdas compared;
#   a closure that uses `cls`
# exercises: 03-semantics/operators-dunders.md, 03-semantics/control-flow.md, 01-type-system/generics.md
from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import ClassVar
from test_registry import ITestRegistry


def arithmetic[T: (int, float)](x: T, y: T) -> str:
    return (f"{x // y} {x % y} {x // 2} {x % 2} {divmod(x, y)} {x / y} {2 // y} {2.5 % y} {x ** 2} {x ** 2.0} {2 ** y} "
            f"{x ** y} {x % y == x - x // y * y}")


def of_seven[T: (int, float)](x: T) -> str:
    return str(divmod(7, x))


def in_place[T: (int, float)](x: T, y: T) -> T:
    x //= y
    x %= 3
    x **= 2
    return x // 1


def class_name[T](x: T) -> str:
    return x.__class__.__name__ + type(x).__name__


def number_class[T: (int, float)](x: T) -> str:
    return x.__class__.__name__


def test_generic_arithmetic() -> None:
    assert number_class(1) == "int" and number_class(1.5) == "float"
    assert arithmetic(7, 2) == "3 1 3 1 (3, 1) 3.5 1 0.5 49 49.0 4 49 True"
    assert arithmetic(-7.5, 2.0) == "-4.0 0.5 -4.0 0.5 (-4.0, 0.5) -3.75 1.0 0.5 56.25 56.25 4.0 56.25 True"
    assert f"{in_place(17, 2)} {in_place(17.5, 2.0)}" == "4 4.0"
    assert of_seven(2) == "(3, 1)" and of_seven(2.5) == "(2.0, 2.0)"
    errors: list[str] = []
    try:
        in_place(1, 0)
    except ZeroDivisionError as e:
        errors.append(str(e))
    try:
        in_place(1.0, 0.0)
    except ZeroDivisionError as e:
        errors.append(str(e))
    assert len(errors) == 2
    assert class_name(1) == "intint" and class_name(1.5) == "floatfloat" and class_name("a") == "strstr"


def nothing() -> None:
    pass


def test_none_results() -> None:
    assert not (1 == nothing()) and nothing() != 1 and not (1.5 == nothing()) and not (nothing() == True)
    assert (1, 2) != nothing() and not (nothing() == (1, 2))
    assert (nothing() or "x") == "x" and (nothing() or 1) == 1 and (nothing() or [1]) == [1]
    assert (nothing() or nothing() or "y") == "y" and (nothing() and 1) is None


def an_object(c: int) -> object | None:
    return "a" if c == 1 else None


def test_none_results_and_handles() -> None:
    x = Loose(1)
    held: Plain | None = Plain()
    none: Plain | None = None
    assert an_object(1) == "a" and "a" == an_object(1) and an_object(0) != "a" and "b" != an_object(1)
    assert not (an_object(1) == nothing()) and an_object(0) == nothing()
    assert not (held == nothing()) and nothing() == none and "a" != nothing() and nothing() != [1] and x == nothing()


class Plain:
    pass


class Loose:
    k: int

    def __init__(self, k: int) -> None:
        self.k = k

    def __eq__(self, o: object | None) -> bool:
        return o is None or (isinstance(o, Loose) and o.k == self.k)


def test_equal_to_none() -> None:
    a = Loose(1)
    x: list[Loose | None] = [a]
    y: list[Loose | None] = [None]
    assert [a] == [None] and x == y and y == x and (a, 1) == (None, 1) and {1: a} == {1: None}
    assert a == nothing() and nothing() == a and not ([Loose(1)] == [Loose(2)])


LOG: list[str] = []


def note(s: str, v: int) -> int:
    LOG.append(s)
    return v


def source(xs: list[int]) -> list[int]:
    LOG.append("s")
    return xs


def logged(x: object) -> str:
    text = f"{x} {''.join(LOG)}"
    LOG.clear()
    return text


def test_order_of_defaults() -> None:
    assert logged(max((note(str(x), x) for x in source([1, 2])), default=note("d", 0))) == "2 sd12"
    assert logged(min((note(str(x), x) for x in range(note("a", 1), note("b", 3))), default=note("d", 0))) == "1 abd12"
    assert logged(max((x for x in source([])), default=note("d", 5))) == "5 sd"
    assert logged(sum((note(str(x), x) for x in source([1, 2])), note("d", 10))) == "13 sd12"
    assert logged(sum((note(str(x), x) for x in source([1, 2])), start=note("d", 10))) == "13 sd12"
    assert logged(sum((x * 0.5 for x in source([1, 2])), float(note("d", 10)))) == "11.5 sd"
    assert logged(max((v for v in {1: source([3])[0]}.values()), default=note("d", 0))) == "3 sd"
    assert logged(max((str(x) for x in source([1, 2])), default=str(note("d", 9)))) == "2 sd"
    assert logged(max((x for x in source([1, 2])), key=lambda q: -q, default=note("d", 0))) == "1 sd"
    assert logged(max([x for x in source([1, 2])], default=note("d", 0))) == "2 sd"
    assert logged(note("o", 1) + max((note(str(x), x) for x in source([1, 2])), default=note("d", 0)) + note("e", 1)) == "4 osd12e"


def numbered(n: int) -> Iterator[int]:
    LOG.append("g")
    for i in range(n):
        yield i


def maybe(c: bool) -> int | None:
    return 5 if c else None


def test_order_of_defaults_of_generators() -> None:
    assert logged(next((x for x in numbered(note("n", 3)) if x > 1), note("d", 9))) == "2 ndg"
    assert logged(max((x for x in numbered(note("n", 3)) if x > 1), default=note("d", 9))) == "2 ndg"
    assert logged(sum((x for x in numbered(note("n", 3)) if x > 0), note("d", 9))) == "12 ndg"
    g = numbered(3)
    assert logged(max((x for x in g), default=note("d", 9))) == "2 dg"
    assert max(*[1, 2]) == 2 and max((x for x in [1]), default=maybe(True)) == 1
    assert logged(sum((x for x in [0.5]), note("q", 1))) == "1.5 q"


def first(x: int) -> int:
    return x


def second(x: int) -> int:
    return x


def test_same_function() -> None:
    f = lambda x: x + 1
    g = lambda x: x + 2
    assert f == f and f != g and not (f == g) and f(1) + g(1) == 5
    assert first == first and first != second and not (first == f)


class Klass:
    LIM: ClassVar[int] = 3

    @classmethod
    def small(cls) -> int:
        return cls.LIM

    @classmethod
    def go(cls) -> int:
        f: Callable[[], int] = lambda: cls.LIM

        def g() -> int:
            return cls.LIM + cls.small()
        return f() + g() + (lambda: cls.small())() + sum(cls.LIM for _ in range(2))


def test_closure_reads_cls() -> None:
    assert Klass.go() == 18


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_generic_arithmetic, test_generic_arithmetic.__name__)
    registry.add_test_method(test_none_results, test_none_results.__name__)
    registry.add_test_method(test_none_results_and_handles, test_none_results_and_handles.__name__)
    registry.add_test_method(test_order_of_defaults_of_generators, test_order_of_defaults_of_generators.__name__)
    registry.add_test_method(test_equal_to_none, test_equal_to_none.__name__)
    registry.add_test_method(test_order_of_defaults, test_order_of_defaults.__name__)
    registry.add_test_method(test_same_function, test_same_function.__name__)
    registry.add_test_method(test_closure_reads_cls, test_closure_reads_cls.__name__)
