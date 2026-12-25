# natpy-test: kind=case expect=run
# summary: a generator is not one of its items: generators of ranges, enum members, tuples, value types, lists and objects
#   through loops, displays, `+=`, slices, conditionals, `next`, `zip` and `max`, and generators stored into every kind of
#   nullable slot
# exercises: 03-semantics/control-flow.md, 01-type-system/nullability.md
from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from enum import IntEnum, StrEnum

from natpy import value_type
from test_registry import ITestRegistry


class Level(IntEnum):
    LOW = 1
    HIGH = 5


class Mode(StrEnum):
    ON = "on"
    OFF = "off"


@value_type
@dataclass
class Pt:
    x: int


def ranges(a: range, b: range) -> Iterator[range]:
    yield a
    yield b
    yield a


def ranges_twice(a: range, b: range) -> Iterator[range]:
    yield from ranges(a, b)
    yield b


def use_ranges(a: range, b: range) -> list[object]:
    last = b
    for x in ranges(a, b):
        last = x
    xs = [a]
    xs += ranges(a, b)
    xs.extend(ranges(b, a))
    xs[0:1] = ranges(b, b)
    it = ranges(a, b) if len(xs) > 2 else ranges(b, a)
    ks = [ranges(a, b), ranges(b, a)]
    ys: Iterable[range] | None = ranges(a, b)
    return [last == a, len(list(ranges_twice(a, b))), list(ranges(a, b)) == [a, b, a], len(xs), next(it) == a, [next(k) == b for k in ks],
            len(list(ys)), [x == b for x in ranges(a, b)], [x == y for x, y in zip(ranges(a, b), ranges(b, a))], tuple(ranges(a, b))[1] == b,
            max(ranges(a, b), key=lambda q: 1 if q == b else 0) == b, any(x == b for x in ranges(a, a)), len([*ranges(a, b), a])]


def levels(a: Level, b: Level) -> Iterator[Level]:
    yield a
    yield b
    yield a


def levels_twice(a: Level, b: Level) -> Iterator[Level]:
    yield from levels(a, b)
    yield b


def use_levels(a: Level, b: Level) -> list[object]:
    last = b
    for x in levels(a, b):
        last = x
    xs = [a]
    xs += levels(a, b)
    xs.extend(levels(b, a))
    xs[0:1] = levels(b, b)
    it = levels(a, b) if len(xs) > 2 else levels(b, a)
    ks = [levels(a, b), levels(b, a)]
    ys: Iterable[Level] | None = levels(a, b)
    return [last == a, len(list(levels_twice(a, b))), list(levels(a, b)) == [a, b, a], len(xs), next(it) == a, [next(k) == b for k in ks],
            len(list(ys)), [x == b for x in levels(a, b)], [x == y for x, y in zip(levels(a, b), levels(b, a))], tuple(levels(a, b))[1] == b,
            max(levels(a, b), key=lambda q: 1 if q == b else 0) == b, any(x == b for x in levels(a, a)), len([*levels(a, b), a])]


def modes(a: Mode, b: Mode) -> Iterator[Mode]:
    yield a
    yield b
    yield a


def modes_twice(a: Mode, b: Mode) -> Iterator[Mode]:
    yield from modes(a, b)
    yield b


def use_modes(a: Mode, b: Mode) -> list[object]:
    last = b
    for x in modes(a, b):
        last = x
    xs = [a]
    xs += modes(a, b)
    xs.extend(modes(b, a))
    xs[0:1] = modes(b, b)
    it = modes(a, b) if len(xs) > 2 else modes(b, a)
    ks = [modes(a, b), modes(b, a)]
    ys: Iterable[Mode] | None = modes(a, b)
    return [last == a, len(list(modes_twice(a, b))), list(modes(a, b)) == [a, b, a], len(xs), next(it) == a, [next(k) == b for k in ks],
            len(list(ys)), [x == b for x in modes(a, b)], [x == y for x, y in zip(modes(a, b), modes(b, a))], tuple(modes(a, b))[1] == b,
            max(modes(a, b), key=lambda q: 1 if q == b else 0) == b, any(x == b for x in modes(a, a)), len([*modes(a, b), a])]


def objects(a: object, b: object) -> Iterator[object]:
    yield a
    yield b
    yield a


def objects_twice(a: object, b: object) -> Iterator[object]:
    yield from objects(a, b)
    yield b


def use_objects(a: object, b: object) -> list[object]:
    last = b
    for x in objects(a, b):
        last = x
    xs = [a]
    xs += objects(a, b)
    xs.extend(objects(b, a))
    xs[0:1] = objects(b, b)
    it = objects(a, b) if len(xs) > 2 else objects(b, a)
    ks = [objects(a, b), objects(b, a)]
    ys: Iterable[object] | None = objects(a, b)
    return [last == a, len(list(objects_twice(a, b))), list(objects(a, b)) == [a, b, a], len(xs), next(it) == a, [next(k) == b for k in ks],
            len(list(ys)), [x == b for x in objects(a, b)], [x == y for x, y in zip(objects(a, b), objects(b, a))], tuple(objects(a, b))[1] == b,
            max(objects(a, b), key=lambda q: 1 if q == b else 0) == b, any(x == b for x in objects(a, a)), len([*objects(a, b), a])]


def tuples(a: tuple[int, str], b: tuple[int, str]) -> Iterator[tuple[int, str]]:
    yield a
    yield b
    yield a


def tuples_twice(a: tuple[int, str], b: tuple[int, str]) -> Iterator[tuple[int, str]]:
    yield from tuples(a, b)
    yield b


def use_tuples(a: tuple[int, str], b: tuple[int, str]) -> list[object]:
    last = b
    for x in tuples(a, b):
        last = x
    xs = [a]
    xs += tuples(a, b)
    xs.extend(tuples(b, a))
    xs[0:1] = tuples(b, b)
    it = tuples(a, b) if len(xs) > 2 else tuples(b, a)
    ks = [tuples(a, b), tuples(b, a)]
    ys: Iterable[tuple[int, str]] | None = tuples(a, b)
    return [last == a, len(list(tuples_twice(a, b))), list(tuples(a, b)) == [a, b, a], len(xs), next(it) == a, [next(k) == b for k in ks],
            len(list(ys)), [x == b for x in tuples(a, b)], [x == y for x, y in zip(tuples(a, b), tuples(b, a))], tuple(tuples(a, b))[1] == b,
            max(tuples(a, b), key=lambda q: 1 if q == b else 0) == b, any(x == b for x in tuples(a, a)), len([*tuples(a, b), a])]


def points(a: Pt, b: Pt) -> Iterator[Pt]:
    yield a
    yield b
    yield a


def points_twice(a: Pt, b: Pt) -> Iterator[Pt]:
    yield from points(a, b)
    yield b


def use_points(a: Pt, b: Pt) -> list[object]:
    last = b
    for x in points(a, b):
        last = x
    xs = [a]
    xs += points(a, b)
    xs.extend(points(b, a))
    xs[0:1] = points(b, b)
    it = points(a, b) if len(xs) > 2 else points(b, a)
    ks = [points(a, b), points(b, a)]
    ys: Iterable[Pt] | None = points(a, b)
    return [last == a, len(list(points_twice(a, b))), list(points(a, b)) == [a, b, a], len(xs), next(it) == a, [next(k) == b for k in ks],
            len(list(ys)), [x == b for x in points(a, b)], [x == y for x, y in zip(points(a, b), points(b, a))], tuple(points(a, b))[1] == b,
            max(points(a, b), key=lambda q: 1 if q == b else 0) == b, any(x == b for x in points(a, a)), len([*points(a, b), a])]


def lists(a: list[int], b: list[int]) -> Iterator[list[int]]:
    yield a
    yield b
    yield a


def lists_twice(a: list[int], b: list[int]) -> Iterator[list[int]]:
    yield from lists(a, b)
    yield b


def use_lists(a: list[int], b: list[int]) -> list[object]:
    last = b
    for x in lists(a, b):
        last = x
    xs = [a]
    xs += lists(a, b)
    xs.extend(lists(b, a))
    xs[0:1] = lists(b, b)
    it = lists(a, b) if len(xs) > 2 else lists(b, a)
    ks = [lists(a, b), lists(b, a)]
    ys: Iterable[list[int]] | None = lists(a, b)
    return [last == a, len(list(lists_twice(a, b))), list(lists(a, b)) == [a, b, a], len(xs), next(it) == a, [next(k) == b for k in ks],
            len(list(ys)), [x == b for x in lists(a, b)], [x == y for x, y in zip(lists(a, b), lists(b, a))], tuple(lists(a, b))[1] == b,
            max(lists(a, b), key=lambda q: 1 if q == b else 0) == b, any(x == b for x in lists(a, a)), len([*lists(a, b), a])]


def test_items() -> None:
    print(use_ranges(range(3), range(1, 5)))
    print(use_levels(Level.HIGH, Level.LOW))
    print(use_modes(Mode.ON, Mode.OFF))
    print(use_objects("o", 5))
    print(use_tuples((1, "a"), (2, "b")))
    print(use_points(Pt(1), Pt(2)))
    print(use_lists([1], [2, 3]))


def upto(n: int) -> Iterator[int]:
    for i in range(n):
        yield i


def s(x: str) -> Iterator[str]:
    yield x


def take(a: Iterable[int] | None, b: Iterator[int] | None = None) -> int:
    return (0 if a is None else sum(a)) + (0 if b is None else sum(b))


def give(n: int) -> Iterable[int] | None:
    if n == 0:
        return None
    return upto(n)


def give2(n: int) -> Iterator[float] | None:
    return None


def give3(n: int) -> Iterable[int]:
    return upto(n)


class Holder:
    it: Iterable[int] | None
    both: Iterator[int] | None
    names: Iterable[str] | None

    def __init__(self, n: int) -> None:
        self.it = upto(n)
        self.both = None
        self.names = s("k")
        self.both = upto(n + 1)


def into_nullable_slots() -> object:
    a: Iterable[int] | None = None
    a = upto(3)
    n = take(a) + take(upto(4)) + take(upto(2), upto(3)) + take(None, b=upto(5))
    xs: list[Iterable[int] | None] = [upto(2), None]
    xs.append(upto(3))
    xs[1] = upto(4)
    d: dict[str, Iterable[int] | None] = {"a": upto(2)}
    d["b"] = upto(3)
    for x in xs:
        n += take(x)
    e = d["b"]
    f = give(3)
    h = Holder(3)
    t: tuple[Iterable[int] | None, int] = (upto(3), 1)
    c: Iterable[int] | None = upto(2) if n > 0 else None
    return [n, take(e), take(f), take(h.it), take(h.both), take(t[0]), take(c), sum(give3(3)), give(0) is None, give2(1) is None]


def test_nullable_slots() -> None:
    print(into_nullable_slots())


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_items, test_items.__name__)
    registry.add_test_method(test_nullable_slots, test_nullable_slots.__name__)
