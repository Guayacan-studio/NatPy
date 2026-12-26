# natpy-test: kind=case expect=run
# summary: isinstance() against a bare tuple of an exception, a class value, a generator, a callable and a type parameter,
#   its operand's effects kept and run once; the class of a callable and of a generator; `is` of an object or a type
#   parameter and an enum member or a bool, which runs no `__eq__`
# exercises: 01-type-system/runtime-type-info.md, 03-semantics/operators-dunders.md
from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from enum import Enum, IntEnum, StrEnum
from test_registry import ITestRegistry


class A:
    def m(self) -> int:
        return 1


class B(A):
    pass


class E(ValueError):
    pass


class Color(Enum):
    RED = 1
    BLUE = 2


class Level(IntEnum):
    LOW = 1


class Tag(StrEnum):
    X = "x"


class Equal:
    asked: list[int]

    def __init__(self) -> None:
        self.asked = []

    def __eq__(self, o: object) -> bool:
        self.asked.append(1)
        return True

    def __hash__(self) -> int:
        return 1


def note(log: list[str], n: int) -> int:
    log.append("ran")
    return n


def gen(n: int) -> Iterator[int]:
    yield n


def objects(n: int) -> Iterator[A]:
    yield A()


def pair(log: list[str]) -> Sequence[int]:
    log.append("ran")
    return (1, 2)


def twice(x: int) -> int:
    return x * 2


def bare_tuple() -> list[bool]:
    e = ValueError("x")
    e2: Exception = E("z")
    t: type[A] = B
    a = A()
    o: object = (1, 2)
    s: Sequence[int] = [1]
    x: tuple[int, ...] = (1, 2)
    cb: Callable[[int], int] = twice
    return [
        isinstance(e, tuple), isinstance(e, (tuple, ValueError)), isinstance(e, (tuple, KeyError)),
        isinstance(e, (tuple, A)), isinstance(e2, tuple), isinstance(e2, (tuple, E)), isinstance(t, tuple),
        isinstance(t, (tuple, A)), isinstance(a, (tuple, A)), isinstance(a, (tuple, B)), isinstance(o, (tuple, A)),
        isinstance(s, tuple), isinstance(s, (tuple, A)), isinstance(x, tuple), isinstance("a", (tuple, str)),
        isinstance(cb, tuple), isinstance(cb, (tuple, A)),
    ]


def of_param[T](t: T) -> list[bool]:
    return [isinstance(t, int), isinstance(t, (A, str)), isinstance(t, tuple), isinstance(t, (tuple, A))]


def effects() -> list[str]:
    log: list[str] = []
    log.append(str(isinstance(gen(note(log, 1)), A)))
    log.append(str(isinstance(objects(note(log, 1)), A)))
    log.append(str(isinstance(gen(note(log, 1)), int)))
    log.append(str(isinstance(gen(note(log, 1)), (tuple, range))))
    log.append(str(isinstance(pair(log), tuple)))
    log.append(str(isinstance(pair(log), (tuple, str))))
    return log


def kept_generator() -> list[int]:
    z = gen(3)
    assert not isinstance(z, tuple) and not isinstance(z, (A, str)) and not isinstance(z, (int, range))
    assert isinstance(z, object) and type(z) is type(gen(1)) and type(z) is not type(1)
    return list(z)


def classes() -> list[str]:
    cb: Callable[[int], int] = twice
    f: Callable[[int], int] = lambda n: n
    maybe: Callable[[int], int] | None = twice
    bound: Callable[[], int] = A().m
    names = [type(cb).__name__, cb.__class__.__name__, type(f).__name__, type(lambda: 1).__name__]
    names += [type(twice).__name__, type(bound).__name__, str(type(cb) is type(f)), str(type(cb) is type(1))]
    if maybe is not None:
        names.append(type(maybe).__name__)
    return names


def is_red(o: object) -> list[bool]:
    return [o is Color.RED, o is not Color.RED, Color.RED is o, o is Color.BLUE, o is True, True is o]


def is_red_t[T](t: T) -> list[bool]:
    return [t is Color.RED, t is not Color.RED, Color.RED is t, t is True]


def members() -> list[bool]:
    q = Equal()
    low: object = Level.LOW
    x: object = Tag.X
    other: object = "other"
    out = is_red(q) + is_red_t(q) + is_red(Color.RED) + is_red_t(Color.RED) + is_red(1) + is_red_t("a")
    out += [low is Level.LOW, x is Tag.X, x is Level.LOW, low is Tag.X, q is Tag.X]  # type: ignore[comparison-overlap]
    out.append(other is Tag.X)
    assert q.asked == []
    return out


def test_class_tests() -> None:
    assert str(bare_tuple()) == str([
        False, True, False, False, False, True, False, False, True, False, True, False, False, True, True, False, False])
    assert of_param(1) == [True, False, False, False]
    assert of_param("s") == [False, True, False, False]
    assert of_param((1, 2)) == [False, False, True, True]
    assert of_param(B()) == [False, True, False, True]
    assert str(effects()) == ("['ran', 'False', 'ran', 'False', 'ran', 'False', 'ran', 'False', 'ran', 'True', 'ran', "
                              "'True']")
    assert kept_generator() == [3]
    assert str(classes()) == ("['function', 'function', 'function', 'function', 'function', 'method', 'True', 'False', "
                              "'function']")
    t, f = True, False
    assert members() == [
        f, t, f, f, f, f, f, t, f, f, t, f, t, f, f, f, t, f, t, f, f, t, f, f, f, f, f, t, f, f, t, t, f, f, f, f]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_class_tests, test_class_tests.__name__)
