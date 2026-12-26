# natpy-test: kind=case expect=run
# summary: displays, constructors and generic calls built as their slot asks, joined branches with a `None` part, union
#   members decided per copy, and wrappers with locals of their own
# exercises: 01-type-system/generics.md §5, 01-type-system/unions.md §5, 02-runtime-library/tuple.md §6,
#   03-semantics/function-decorators.md §6
from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from functools import wraps

from test_registry import ITestRegistry


class Animal:
    name: str

    def __init__(self, name: str = "animal") -> None:
        self.name = name


class Cat(Animal):
    pass


def as_list[T](xs: Iterable[T]) -> list[T]:
    return list(xs)


def one[T](x: T) -> list[T]:
    return [x]


def first_of[X, Y = int](x: X, y: Y | None = None) -> list[X]:
    return [x]


def boxed_pair[T](a: T, b: T) -> dict[T, T]:
    return {a: b}


def ticks() -> Iterable[int]:
    yield 1
    yield 2


def test_containers_take_the_element_type_of_their_slot() -> None:
    n = 2
    objects: list[object] = list(range(n))
    assert objects == [0, 1]
    ordered: list[object] = sorted([2, 1])
    ordered.append("z")
    assert ordered == [1, 2, "z"]
    mixed: set[object] = set((1, "a"))
    assert mixed == {1, "a"}
    empty: set[int] = set(())
    assert len(empty) == 0
    pairs: tuple[tuple[int, ...], ...] = tuple([(1, 2), (3,)])
    assert pairs == ((1, 2), (3,)) and sum(len(p) for p in pairs) == 3
    slots: list[int | None] = [None] * n
    slots[0] = 4
    assert slots == [4, None]
    lengths: Mapping[str, Sequence[float]] = {k: [1, 2] for k in ["a"]}
    assert lengths["a"][0] / 4 == 0.25
    cats: list[Animal] = [Cat(c) for c in "ab"]
    cats.append(Animal())
    assert [c.name for c in cats] == ["a", "b", "animal"]


def test_generic_calls_take_the_type_arguments_of_their_slot() -> None:
    halves: list[float] = one(1)
    halves.append(0.5)
    assert halves == [1.0, 0.5]
    floats: list[float] = as_list([1, 2])
    assert floats[1] / 4 == 0.5
    lazy: list[float] = as_list(i for i in [1, 2])
    assert lazy[1] / 4 == 0.5
    defaulted: list[float] = first_of(3)
    defaulted.append(1.5)
    assert defaulted == [3.0, 1.5]
    table: dict[float, float] = boxed_pair(1, 2)
    table[0.5] = 0.25
    assert table[1] / 4 == 0.5 and table[0.5] == 0.25


def test_branches_fill_in_each_other() -> None:
    for c in (True, False):
        a = (1, None) if c else (2, "b")
        assert a == ((1, None) if c else (2, "b"))
        b = [(1, None), (None, "a")] if c else [(3, "c")]
        assert len(b) == (2 if c else 1)
        known = (1, 2)
        d = (1, None) if c else known
        assert d[1] is None if c else d[1] == 2
        e = [[], [1]] if c else [[2, 3]]
        e[0].append(5)
        assert e[0] == ([5] if c else [2, 3, 5])


def width(p: str | list[int] | bool) -> int:
    if isinstance(p, list):
        p = len(p) > 1
    if isinstance(p, str):
        p = p == "wide"
    if isinstance(p, bool):
        return 2 if p else 1
    return 0


def spelled(p: str | Animal, times: int) -> str:
    if not isinstance(p, Animal):
        shout: Callable[[str], str] = lambda p: p + "!"
        p = Animal(shout(p))

    def named(p: str) -> str:
        return p * times

    return named(p.name)


def test_union_members_decided_per_copy() -> None:
    assert [width("wide"), width("x"), width([1, 2]), width([1]), width(True), width(False)] == [2, 1, 2, 1, 2, 1]
    assert spelled("a", 2) == "a!a!" and spelled(Cat("b"), 1) == "b"


def counted[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        calls = 0
        bump = lambda n: n + 1
        calls = bump(calls)
        assert calls == 1
        return func(*args, **kwargs)

    return wrapper


@counted
def add(a: int, b: int = 3) -> int:
    return a + b


def test_a_wrapper_calls_a_lambda_of_its_own() -> None:
    assert add(1) == 4 and add(1, b=1) == 2


def test_a_lambda_reads_the_names_around_its_comprehensions() -> None:
    scale = 3
    grid = lambda: [a * b * scale for a in [1, 2] for b in [a, 10] if b != 2]
    assert grid() == [3, 30, 60]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(
        test_containers_take_the_element_type_of_their_slot,
        test_containers_take_the_element_type_of_their_slot.__name__,
    )
    registry.add_test_method(
        test_generic_calls_take_the_type_arguments_of_their_slot,
        test_generic_calls_take_the_type_arguments_of_their_slot.__name__,
    )
    registry.add_test_method(test_branches_fill_in_each_other, test_branches_fill_in_each_other.__name__)
    registry.add_test_method(test_union_members_decided_per_copy, test_union_members_decided_per_copy.__name__)
    registry.add_test_method(
        test_a_wrapper_calls_a_lambda_of_its_own, test_a_wrapper_calls_a_lambda_of_its_own.__name__
    )
    registry.add_test_method(
        test_a_lambda_reads_the_names_around_its_comprehensions,
        test_a_lambda_reads_the_names_around_its_comprehensions.__name__,
    )
