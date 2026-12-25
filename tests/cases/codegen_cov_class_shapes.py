# natpy-test: kind=case expect=run
# summary: class declarations of every shape a header takes: overrides that collect a base's parameters, take more
#   keywords or return less; generators that are private, class methods, or members of an exception or a diamond;
#   dataclasses over classes with an `__init__`, a comparison or a `__repr__` of their own; value types with constants,
#   hashed fields of every kind and generic methods; enums with quotes, methods and none at all; type parameters
#   with several bounds; generic methods reached through a base; abstract static methods
# exercises: 01-type-system/classes-inheritance.md, 01-type-system/dataclasses.md, 01-type-system/generics.md,
#   03-semantics/functions-and-calls.md
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator
from dataclasses import dataclass, field
from enum import Enum, IntEnum
from typing import ClassVar, final

from natpy import value_type
from test_registry import ITestRegistry


# --- overrides ---------------------------------------------------------------------------------------------------------
class Base:
    tag: str

    def __init__(self, tag: str) -> None:
        self.tag = tag

    def pair(self, a: int, b: int) -> str:
        return f"{self.tag} {a} {b}"

    def rest(self, a: int, *more: int) -> str:
        return f"{self.tag} {a} {len(more)}"

    def keyed(self, *, k: int, j: int = 2) -> str:
        return f"{self.tag} {k} {j}"

    def options(self, a: int, **more: int) -> str:
        return f"{self.tag} {a} {sorted(more)}"

    def value(self) -> object:
        return self.tag

    def spread(self) -> object:
        return [self.tag]

    def walk(self) -> Iterator[int]:
        return iter([1, 2])


class Collects(Base):
    def pair(self, *all: int) -> str:
        return f"collected {len(all)} {sum(all)}"

    def rest(self, *more: int) -> str:
        return f"collected {sum(more)}"

    def keyed(self, *, k: int, j: int = 3, extra: int = 4) -> str:
        return f"more {k} {j} {extra}"

    def options(self, a: int, **more: int) -> str:
        return f"more {a} {sorted(more)}"

    def value(self) -> int:
        return 7

    def spread(self) -> tuple[int, str]:
        return (1, "x")

    def walk(self) -> Iterator[int]:
        yield 10
        yield 20


class Again(Collects):
    def pair(self, *all: int) -> str:
        return "again " + super().pair(*all)

    def walk(self) -> Iterator[int]:
        for k in super().walk():
            yield k + 1


def through_base(b: Base) -> list[str]:
    return [b.pair(1, 2), b.rest(1), b.rest(1, 2, 3), b.keyed(k=1), b.keyed(k=1, j=9), b.options(1), b.options(1, z=2),
            str(b.value()), str(b.spread()), str(sum([k for k in b.walk()]))]


# --- generators --------------------------------------------------------------------------------------------------------
class Steps(ABC):
    @abstractmethod
    def steps(self) -> Iterator[int]: ...


class Left(Steps):
    pass


class Right(Steps):
    pass


class Both(Left, Right):
    def steps(self) -> Iterator[int]:
        yield 1
        yield from self._more()

    def _more(self) -> Iterator[int]:
        yield 2

    @classmethod
    def upto(cls, n: int) -> Iterator[int]:
        yield from range(n)

    @staticmethod
    def twice(n: int) -> Iterator[int]:
        yield n
        yield n


class Trouble(ValueError):
    def parts(self) -> Iterator[str]:
        yield "a"
        yield str(self)


# --- dataclasses -------------------------------------------------------------------------------------------------------
class Plain:
    count: int

    def __init__(self) -> None:
        self.count = 4

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Plain)

    def __lt__(self, other: Plain) -> bool:
        return self.count < other.count

    def __hash__(self) -> int:
        return 5


@dataclass
class OverPlain(Plain):
    x: int

    def __repr__(self) -> str:
        return f"own {self.x}"


@dataclass(order=True)
class Rank:
    a: int
    b: str = "b"


@dataclass(order=True)
class Rank2(Rank):
    c: float = 1.5


@dataclass(init=False)
class ByHand:
    a: int

    def __init__(self, a: int) -> None:
        self.a = a * 2


@dataclass
class OverByHand(ByHand):
    b: int = 3


class OverRank(Rank):
    def shown(self) -> str:
        return f"{self.a} {self.b}"


class OverOverRank(OverRank):
    pass


@dataclass(repr=False)
class Quiet:
    a: int = field(default=1, compare=False)
    b: list[int] = field(default_factory=list)


# --- value types -------------------------------------------------------------------------------------------------------
class Suit(Enum):
    CLUBS = 1
    HEARTS = 2


@value_type
@dataclass(frozen=True)
class Key:
    LIMIT: ClassVar[int] = 9
    flag: bool
    raw: bytes
    suit: Suit
    pair: tuple[int, str]
    ratio: float = 0.5
    note: str = field(default="", compare=False)

    @staticmethod
    def make(flag: bool, *, raw: bytes = b"r") -> Key:
        return Key(flag, raw, Suit.HEARTS, (1, "p"))

    def with_note(self, note: str, *, loud: bool = False) -> Key:
        return Key(self.flag, self.raw, self.suit, self.pair, self.ratio, note + ("!" if loud else ""))


@value_type
@dataclass(frozen=True)
class Outer:
    key: Key
    keys: tuple[Key, int]


@value_type
@dataclass(repr=False)
class Hidden[T]:
    v: T

    @staticmethod
    def of(n: int) -> Hidden[int]:
        return Hidden(n)

    def put[U](self, other: U) -> tuple[T, U]:
        return (self.v, other)

    def same(self, *, twice: bool = False) -> list[T]:
        return [self.v, self.v] if twice else [self.v]


# --- enums -------------------------------------------------------------------------------------------------------------
class Quote(Enum):
    SINGLE = "it's"
    DOUBLE = 'say "x"'
    BOTH = "it's \"x\""
    SLASH = "a\\b"


class Alias(Enum):
    ONE = 1
    TWO = 2

    @staticmethod
    def first() -> Alias:
        return Alias.ONE

    @classmethod
    def last(cls) -> Alias:
        return Alias.TWO

    def scaled(self, *, by: int = 10) -> int:
        return self.value * by

    def __hash__(self) -> int:
        return 3


class Nothing(Enum):
    pass


class Level(IntEnum):
    LOW = 1
    HIGH = 2


# --- type parameters ---------------------------------------------------------------------------------------------------
class Holder(object):
    v: int

    def __init__(self, v: int) -> None:
        self.v = v


class Bag[T]:
    items: list[T]

    def __init__(self) -> None:
        self.items = []

    def add(self, v: T) -> Bag[T]:
        self.items.append(v)
        return self


def message[E: Exception](e: E) -> str:
    return f"{type(e).__name__} {e}"


def class_name[T](v: T) -> str:
    return type(v).__name__


def is_trouble[E: Exception](e: E) -> bool:
    return type(e) is Trouble


def join_both[A: Base, B: Holder](a: A, b: B) -> str:
    return a.pair(b.v, b.v)


def of_value[K: Key](k: K) -> bool:
    return k.flag


def count_all[T](first: T, *more: T) -> int:
    return 1 + len(more)


def bags(*all: Bag[int]) -> int:
    return sum([len(b.items) for b in all])


def shown(x: object = b"raw", y: object = "text", z: object = 1.5) -> str:
    return f"{x} {y} {z}"


class Visitor:
    seen: list[str]

    def __init__(self) -> None:
        self.seen = []

    def visit[T, U](self, a: T, b: U) -> None:
        self.seen.append(f"visit {a} {b}")

    def pick[T, U](self, a: T, b: U) -> T:
        return a


class Loud(Visitor):
    def visit[T, U](self, a: T, b: U) -> None:
        self.seen.append(f"VISIT {b} {a}")

    def pick[T, U](self, a: T, b: U) -> T:
        self.seen.append("pick")
        return a


class Factory(ABC):
    @staticmethod
    @abstractmethod
    def build(n: int, *, times: int = 2) -> int: ...

    @staticmethod
    @abstractmethod
    def reset() -> None: ...

    @classmethod
    @abstractmethod
    def named(cls) -> str: ...


@final
class Real(Factory):
    @staticmethod
    def build(n: int, *, times: int = 2) -> int:
        return n * times

    @staticmethod
    def reset() -> None:
        notes.append("reset")

    @classmethod
    def named(cls) -> str:
        return "real"


notes: list[str] = []


def visits(v: Visitor) -> str:
    v.visit(1, "a")
    v.visit("b", 2.5)
    return f"{v.pick(3, 4)} {v.pick('q', 1)} {v.seen}"


def test_overrides() -> None:
    assert through_base(Base("b")) == (
        ['b 1 2', 'b 1 0', 'b 1 2', 'b 1 2', 'b 1 9', 'b 1 []', "b 1 ['z']", 'b', "['b']", '3'])
    assert through_base(Collects("c")) == [
        'collected 2 3',
        'collected 1',
        'collected 6',
        'more 1 3 4',
        'more 1 9 4',
        'more 1 []',
        "more 1 ['z']",
        '7',
        "(1, 'x')",
        '30',
    ]
    assert through_base(Again("a")) == [
        'again collected 2 3',
        'collected 1',
        'collected 6',
        'more 1 3 4',
        'more 1 9 4',
        'more 1 []',
        "more 1 ['z']",
        '7',
        "(1, 'x')",
        '32',
    ]
    assert Collects("c").keyed(k=1, extra=6) + Again("a").pair() == 'more 1 3 6again collected 0 0'


def test_generators() -> None:
    both = Both()
    steps: Steps = both
    assert [[k for k in steps.steps()], [k for k in Both.upto(3)], [k for k in Both.twice(4)]] == (
        [[1, 2], [0, 1, 2], [4, 4]])
    assert [p for p in Trouble("bad").parts()] == ['a', 'bad']


def test_dataclasses() -> None:
    assert f"{OverPlain(3)} {OverPlain(3) == OverPlain(3)} {OverPlain(3).x}" == 'own 3 True 3'
    assert [Rank(1) < Rank(2), Rank2(1, "a") < Rank2(1, "b"), Rank2(1) >= Rank2(1), Rank2(2) > Rank2(1), Rank2(1) <= Rank2(0)] == (
        [True, True, True, True, False])
    assert f"{Rank2(1)} {ByHand(4).a} {OverByHand(5).b} {OverRank(1).shown()} {OverOverRank(1, 'z').shown()}" == (
        "Rank2(a=1, b='b', c=1.5) 8 3 1 b 1 z")
    assert [Quiet(1) == Quiet(2), Quiet(1, [3]) == Quiet(1)] == [True, False]


def test_value_types() -> None:
    k = Key.make(True)
    seen = {k: 1, k.with_note("n"): 2, Key.make(False, raw=b"z"): 3}
    assert f"{len(seen)} {seen[k]} {Key.LIMIT} {k.with_note('n', loud=True).note} {hash(k) == hash(k.with_note('m'))}" == (
        '2 2 9 n! True')
    assert len({Outer(k, (k, 1)): 1, Outer(k, (k, 2)): 2, Outer(k, (k, 1)): 3}) == 2
    assert f"{Hidden.of(3).v} {Hidden('a').put(2)} {Hidden(2).same()} {Hidden(2).same(twice=True)}" == (
        "3 ('a', 2) [2] [2, 2]")


def test_enums() -> None:
    assert [repr(q) for q in Quote] + [q.value for q in Quote] == [
        '<Quote.SINGLE: "it\'s">',
        '<Quote.DOUBLE: \'say "x"\'>',
        '<Quote.BOTH: \'it\\\'s "x"\'>',
        "<Quote.SLASH: 'a\\\\b'>",
        "it's",
        'say "x"',
        'it\'s "x"',
        'a\\b',
    ]
    assert f"{Alias(1)} {Alias.first()} {Alias.last()} {Alias.TWO.scaled()} {Alias.TWO.scaled(by=3)} {hash(Alias.ONE)}" == (
        'Alias.ONE Alias.ONE Alias.TWO 20 6 3')
    assert len([n for n in Nothing]) + len([a for a in Alias]) + Level.HIGH == 4


def test_type_parameters() -> None:
    assert message(Trouble("t")) + message(KeyError("k")) == "Trouble tKeyError 'k'"
    assert join_both(Collects("c"), Holder(4)) + str(of_value(Key.make(True))) + str(count_all(1, 2, 3)) == (
        'collected 2 8True3')
    assert bags(Bag[int]().add(1), Bag[int]().add(2).add(3)) + len(Bag[str]().add("a").items) == 4
    assert [class_name(1), class_name(2.5), class_name(True), class_name("s"), class_name([1]), class_name(Holder(1))] == (
        ['int', 'float', 'bool', 'str', 'list', 'Holder'])
    assert [is_trouble(Trouble("t")), is_trouble(ValueError("t")), is_trouble(KeyError("t"))] == [True, False, False]
    assert shown() == "b'raw' text 1.5"
    assert visits(Visitor()) == "3 q ['visit 1 a', 'visit b 2.5']"
    assert visits(Loud()) == "3 q ['VISIT a 1', 'VISIT 2.5 b', 'pick', 'pick']"


def test_abstract_statics() -> None:
    Real.reset()
    assert [Real.build(3), Real.build(3, times=5), len(notes)] == [6, 15, 1]
    assert Real.named() == 'real'


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_overrides, test_overrides.__name__)
    registry.add_test_method(test_generators, test_generators.__name__)
    registry.add_test_method(test_dataclasses, test_dataclasses.__name__)
    registry.add_test_method(test_value_types, test_value_types.__name__)
    registry.add_test_method(test_enums, test_enums.__name__)
    registry.add_test_method(test_type_parameters, test_type_parameters.__name__)
    registry.add_test_method(test_abstract_statics, test_abstract_statics.__name__)
