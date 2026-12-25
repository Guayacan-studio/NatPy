# natpy-test: kind=case expect=run
# summary: the typing forms under any import spelling, generic aliases and type values of the builtins
from __future__ import annotations

import builtins
import collections
import collections.abc
import enum
import typing
from types import NoneType, TracebackType
from typing import Any as Whatever
from typing import Callable as Fn
from typing import LiteralString as Text
from typing import Never, NoReturn
from typing import Optional as Maybe
from typing import Union as Either

from test_registry import ITestRegistry


def renamed(a: Maybe[int], b: Fn[[int], int], c: Either[int, None], d: Whatever, e: Text) -> str:
    return f"{a} {b(1)} {c} {d} {e}"


def qualified(
    a: typing.Optional[int],
    b: typing.Callable[[int], int],
    c: typing.Union[int, None],
    d: typing.Any,
    e: collections.abc.Callable[[int], int],
    f: builtins.tuple[int, str],
    g: builtins.type[int],
    h: collections.OrderedDict[int, int],
    i: collections.abc.Sequence[int],
) -> str:
    return f"{a} {b(1)} {c} {d} {e(2)} {f} {g is int} {len(h)} {len(i)}"


def test_forms_under_other_names() -> None:
    assert renamed(None, lambda x: x + 1, 2, "any", "text") == "None 2 2 any text"
    pairs: collections.OrderedDict[int, int] = collections.OrderedDict()
    pairs[1] = 2
    shown = qualified(3, lambda x: x * 2, None, 1.5, lambda x: x - 1, (1, "a"), int, pairs, [1, 2])
    assert shown == "3 2 None 1.5 1 (1, 'a') True 1 2"


type Id[T] = T
type Perhaps[T] = T | None
type Row[T] = list[Perhaps[T]]
type Index[K, V] = dict[K, list[V]]


class Point:
    x: int

    def __init__(self, x: int) -> None:
        self.x = x


def through_aliases(a: Id[int], b: Id[bool], c: Id[float], d: Id[Point], e: Perhaps[int], f: Perhaps[Perhaps[str]], g: Row[int], h: Index[str, int]) -> str:
    return f"{a} {b} {c} {d.x} {e} {f} {g} {h['k']}"


def is_missing[T](x: Perhaps[T], row: Row[T]) -> bool:
    return x is None and len(row) == 1


def test_generic_aliases() -> None:
    assert through_aliases(1, True, 1.5, Point(2), None, "s", [1, None], {"k": [3]}) == "1 True 1.5 2 None s [1, None] [3]"
    assert is_missing(None, ["a"])
    assert not is_missing("b", ["a"])


def never() -> Never:
    raise ValueError("never")


def no_return() -> NoReturn:
    raise KeyError("no return")


def checked(x: int) -> int:
    if x > 0:
        return x
    if x < 0:
        never()
    no_return()


def test_functions_that_never_return() -> None:
    assert checked(1) == 1
    for x, message in [(-1, "never"), (0, "'no return'")]:
        try:
            checked(x)
        except Exception as e:
            assert str(e) == message


class Guard:
    seen: list[str]

    def __init__(self) -> None:
        self.seen = []

    def __enter__(self) -> Guard:
        return self

    def __exit__(self, kind: type[Exception] | None, value: Exception | None, trace: TracebackType | None) -> bool:
        self.seen.append(f"{kind is ValueError} {value} {kind is None}")
        return True


def nothing(x: NoneType) -> bool:
    return x is None


def test_types_module_names() -> None:
    guard = Guard()
    with guard:
        raise ValueError("v")
    assert guard.seen == ["True v False"]
    assert nothing(None)


def names(a: type[int], b: type[bool], c: type[float], d: type[KeyError], e: type[object], f: type[None] | None) -> list[bool]:
    return [a is int, b is bool, c is float, d is KeyError, e is object, f is None]


def test_type_values_of_builtins() -> None:
    assert names(int, bool, float, KeyError, object, None) == [True] * 6


def repeated(a: int | int, b: int | None | None, c: (int | None) | int, d: object | int, e: int | None | object) -> str:
    return f"{a} {b} {c} {d} {e}"


def test_repeated_union_members() -> None:
    assert repeated(1, None, 2, "s", None) == "1 None 2 s None"


class Defaulted[T = int, U = str]:
    a: T
    b: U

    def __init__(self, a: T, b: U) -> None:
        self.a = a
        self.b = b


def default_arguments(x: Defaulted, y: Defaulted[float]) -> str:
    return f"{x.a + 1} {x.b.upper()} {y.a} {y.b.upper()}"


def test_default_type_arguments() -> None:
    assert default_arguments(Defaulted(1, "a"), Defaulted[float](1.5, "b")) == "2 A 1.5 B"


class Color(enum.Enum):
    RED = 1


class Level(enum.IntEnum):
    LOW = 1


class Mode(enum.StrEnum):
    READ = "r"


def same_member[T: enum.Enum](x: T) -> T:
    return x


def same_level[T: enum.IntEnum](x: T) -> T:
    return x


def same_mode[T: enum.StrEnum](x: T) -> T:
    return x


def test_enum_bounds() -> None:
    assert same_member(Color.RED) == Color.RED
    assert same_level(Level.LOW) == Level.LOW
    assert same_mode(Mode.READ) == Mode.READ


def unevaluated(a: object[int], b: ValueError[str], c: str[int], d: Id[int, str], e: Id[int | None], f: Id[object], g: Id[Fn[[int], int]], h: Perhaps[int] | None) -> str:
    return f"{a} {b} {c} {d} {e} {f} {g(1)} {h}"


def counting() -> Iterator[int]:
    yield 1
    yield 2


def test_annotations_cpython_never_reads() -> None:
    assert unevaluated(1, ValueError("v"), "s", 2, None, "o", lambda x: x + 1, None) == "1 v s 2 None o 2 None"
    assert list(counting()) == [1, 2]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_forms_under_other_names, test_forms_under_other_names.__name__)
    registry.add_test_method(test_generic_aliases, test_generic_aliases.__name__)
    registry.add_test_method(test_functions_that_never_return, test_functions_that_never_return.__name__)
    registry.add_test_method(test_types_module_names, test_types_module_names.__name__)
    registry.add_test_method(test_type_values_of_builtins, test_type_values_of_builtins.__name__)
    registry.add_test_method(test_repeated_union_members, test_repeated_union_members.__name__)
    registry.add_test_method(test_default_type_arguments, test_default_type_arguments.__name__)
    registry.add_test_method(test_enum_bounds, test_enum_bounds.__name__)
    registry.add_test_method(test_annotations_cpython_never_reads, test_annotations_cpython_never_reads.__name__)
