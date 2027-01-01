# natpy-test: kind=case expect=run
# summary: What the patterns of a `match` hold while they run -- user code between two reads (a property, `__eq__`, `__len__`,
#   a guard) that replaces what was read, places that cannot be pointed at, subjects that are module variables or computed,
#   captures renamed among other bindings, enum and optional values, bounded type parameters
# exercises: 03-semantics/pattern-matching.md, 04-compiler-internals/refcount-elision.md

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum, IntEnum, StrEnum
from typing import ClassVar, Final, Protocol, runtime_checkable

from natpy import value_type
from test_registry import ITestRegistry


class Kind(Enum):
    A = "a"
    B = "b"


class Level(IntEnum):
    LOW = 1
    HIGH = 2


class Word(StrEnum):
    GO = "go"
    STOP = "stop"


@dataclass
class Leaf:
    name: str
    kind: Kind = Kind.A
    level: Level = Level.LOW
    word: Word = Word.GO
    maybe: int | None = None
    data: bytes | None = None


@dataclass
class Pair:
    left: Leaf
    right: Leaf | None = None
    flags: list[bool] = field(default_factory=list)
    leaves: list[Leaf] = field(default_factory=list)
    named: dict[str, Leaf] = field(default_factory=dict)
    point: tuple[Leaf, int] = field(default_factory=lambda: (Leaf("t"), 1))
    both: Leaf | None = None


class Swapper:
    """Reading `value` replaces what `part` holds, so nothing read from `part` before may be borrowed across it."""
    part: Pair
    reads: int

    def __init__(self) -> None:
        self.part = Pair(Leaf("first"), Leaf("second"))
        self.reads = 0

    @property
    def value(self) -> int:
        self.reads += 1
        self.part = Pair(Leaf(f"new{self.reads}"))
        return self.reads


class Same:
    """`==` with another replaces the pair of `owner`."""
    __match_args__ = ("tag",)
    tag: str
    owner: Holder | None

    def __init__(self, tag: str, owner: Holder | None = None) -> None:
        self.tag = tag
        self.owner = owner

    def __eq__(self, other: object) -> bool:
        if self.owner is not None:
            self.owner.pair = Pair(Leaf("replaced"))
        return isinstance(other, Same) and other.tag == self.tag

    def __hash__(self) -> int:
        return hash(self.tag)


class Marks:
    ONE: Final[Same] = Same("one")


@dataclass
class Holder:
    pair: Pair
    same: Same


def swapped(s: Swapper) -> str:
    match s:
        case Swapper(part=Pair(left=Leaf(name=a)) as p, value=v, reads=r):
            return f"{a} {p.left.name} {v} {r} {s.part.left.name}"
        case _:
            return "?"


def replaced(h: Holder) -> str:
    match h:
        case Holder(pair=Pair(left=left), same=Marks.ONE):
            return f"{left.name} {h.pair.left.name}"
        case Holder(pair=Pair(left=left)):
            return f"other {left.name}"


def swapped_leaf(s: Swapper) -> str:
    # The leaf is named after `value` ran, and its pair is gone by then.
    match s:
        case Swapper(part=Pair(right=Leaf() as right), value=1):
            return right.name
        case Swapper(part=Pair(left=left)):
            return "left " + left.name


def dropped(p: Pair) -> str:
    match p.left:
        case Leaf(name=n) as leaf if drop(p):
            return f"{n} {leaf.name} {p.left.name}"
        case leaf:
            return "kept " + leaf.name


def drop(p: Pair) -> bool:
    p.left = Leaf("dropped")
    return True


def flags(p: Pair) -> str:
    match p:
        case Pair(flags=[True, second, *rest]):
            return f"T{second}{len(rest)}"
        case Pair(flags=[first]):
            return f"one{first}"
        case Pair(leaves=[Leaf(name=a), Leaf() as b]):
            return a + b.name
        case Pair(named={"k": Leaf(name=k), "o": other}):
            return k + other.name
        case Pair(point=(Leaf(name="t2") as t, n)):
            return f"{t.name}{n}"
        case Pair(both=Leaf(kind=Kind.B, level=Level.HIGH, word=Word.STOP) as c):
            return "all " + c.name
        case Pair(both=Leaf(kind=Kind.B | Kind.A as k, level=Level.LOW)):
            return "kind " + k.name
        case _:
            return "none"


def in_loop(items: list[Pair]) -> list[str]:
    out: list[str] = []
    for item in items:
        match item:
            case Pair(left=left, right=Leaf(name=n) as right):
                out.append(left.name + n + right.name)
            case Pair(left=left):
                out.append(left.name)
    return out


def optional(n: int | None, data: bytes | None, m: Same | None, k: Kind | None) -> list[str]:
    out: list[str] = []
    match n:
        case 3:
            out.append(str(n + 1))
        case -1 | 0:
            out.append("low")
        case None:
            out.append("no")
        case _:
            out.append(str(n))
    match data:
        case b"ab":
            out.append(str(len(data)))
        case None | b"":
            out.append("-")
        case _:
            out.append("bytes")
    match m:
        case Marks.ONE:
            out.append("one")
        case Same(t):
            out.append(t)
        case None:
            out.append("nothing")
    match k:
        case Kind.A:
            out.append(k.value)
        case Kind(name="B", value=v):
            out.append(v)
        case _:
            out.append("k")
    return out


COUNT: int = 0
CURRENT: Leaf = Leaf("module")


def module_subject() -> str:
    match COUNT:
        case 0:
            pass
        case _:
            return "changed"
    match CURRENT:
        case Leaf(name="module") as leaf:
            return leaf.name
        case _:
            return "?"


def make(n: int) -> Pair:
    return Pair(Leaf(f"m{n}"), Leaf("r") if n > 1 else None)


def computed(n: int) -> str:
    match make(n).right:
        case Leaf(name=x):
            return x
        case None:
            return "no right"


def outer(x: Leaf | Pair, y: int) -> str:
    def inner() -> str:
        match y:
            case 1:
                return "one"
            case other:
                return str(other)
    match x:
        case Leaf():
            return inner()
        case Pair():
            return "pair " + inner()


TOTAL: int = 0


def renamed(o: object | None, m: dict[str, int], s: str) -> str:
    """Two cases bind `v`, among every other way of naming a variable."""
    global TOTAL
    match o:
        case int(v):
            TOTAL += v
            return f"i{v}"
        case str(v):
            match v:
                case "x":
                    return "x"
                case v:
                    pass
            try:
                return f"n{int(v)}"
            except ValueError as e:
                return type(e).__name__
        case _:
            pass
    match m:
        case {"a": 1, **rest}:
            return f"rest {len(rest)}"
        case {"a": w}:
            return f"w{w}"
    match s:
        case w:
            return w


def displays(xs: list[int], a: int, b: str) -> list[str]:
    out: list[str] = []
    match a, b:
        case (1, _) | (_, "b"):
            out.append("either")
        case (2, n) | (_, n):
            out.append(n)
    match a, b:
        case (0, _) | (_, _):
            out.append("any")
    match a, b:
        case (1, *rest):
            out.append(f"{len(rest)}")
        case tuple() as t:
            out.append(str(t[0]))
    match a, b:
        case both:
            out.append(both[1])
    return out


class Shape[T]:
    pass


@dataclass
class Box[T](Shape[T]):
    item: T


def boxed[S: Shape[int]](s: S) -> int:
    match s:
        case Box(n):
            return n
        case _:
            return -1


def held_box[S: Shape[int]](s: S) -> int:
    match s:
        case Box() as b:
            return b.item
        case _:
            return -1


class Labeled:
    label: str

    def __init__(self, label: str) -> None:
        self.label = label


@runtime_checkable
class Numbered(Protocol):
    def number_of_label(self) -> int: ...


class Tag(Labeled, Numbered):
    def number_of_label(self) -> int:
        return len(self.label)


def number(x: Labeled) -> int:
    """`Numbered` and the declared class are unrelated: the object is both."""
    match x:
        case Numbered() as n:
            return n.number_of_label()
        case _:
            return -1


class Speaker(ABC):
    @abstractmethod
    def say(self) -> str: ...


class Source[T](ABC):
    @abstractmethod
    def give(self) -> T: ...


class Parrot(Speaker, Source[Leaf]):
    def say(self) -> str:
        return "hi"

    def give(self) -> Leaf:
        return Leaf("nut")

    def number_of_label(self) -> int:
        return 2


def abstract(o: object, s: Speaker | None, g: Source[Leaf] | None) -> str:
    out = ""
    match o:
        case Numbered() as n if s is None:
            out += str(n.number_of_label())
        case Speaker() as q:
            out += q.say()
        case _:
            out += "?"
    match s:
        case Numbered(number_of_label=m) as n:
            out += str(n.number_of_label() + m())
        case Speaker(say=m):
            out += m()
        case None:
            out += "-"
    match g:
        case Source(give=m) as source:
            out += m().name + source.give().name
        case None:
            out += "-"
    return out


def ends[Q: Sequence[int]](q: Q) -> int:
    match q:
        case [first, *_, last]:
            return first + last
        case _:
            return 0


def none_or[T](x: T, y: str) -> str:
    match x:
        case None:
            return "None"
        case _:
            return y


def truth(b: bool) -> str:
    match b:
        case int():
            return f"int {b}"


def anything(p: Pair | None) -> str:
    match p:
        case None:
            return "None"
        case object():
            return "object"


class Table(Mapping[str, Leaf]):
    """Another Mapping: each access makes a new value."""
    asked: list[str]

    def __init__(self) -> None:
        self.asked = []

    def __getitem__(self, key: str) -> Leaf:
        if key == "z":
            raise KeyError(key)
        self.asked.append(key)
        return Leaf(key * 2)

    def __contains__(self, key: object) -> bool:
        return key != "z"

    def __iter__(self) -> Iterator[str]:
        yield "k"

    def __len__(self) -> int:
        return 25


def table(t: Table) -> str:
    match t:
        case {"z": _}:
            return "z"
        case {"a": Leaf(name=n), "b": b}:
            return n + b.name 
        case _:
            return "?"


def commands(w: str | None, word: Word) -> list[int]:
    """Enough strings to be searched by length, with patterns among them that compare no string."""
    out: list[int] = []
    match w:
        case "a" | "b" | "c":
            out.append(1)
        case "aa" | "bb" if len(out) == 0:
            out.append(2)
        case None:
            out.append(3)
        case "ccc" | "ddd":
            out.append(4)
        case str() as other if other.startswith("q"):
            out.append(5)
        case "eeee" | "aa":
            out.append(6)
        case _:
            out.append(7)
    match word:
        case "go" if w == "a":
            out.append(10)
        case Word.STOP:
            out.append(11)
        case Word.GO:
            out.append(12)
    return out


class Tuned:
    kind: ClassVar[str] = "tuned"
    LEVEL: Final = 3
    size: int

    def __init__(self, size: int) -> None:
        self.size = size


def nested_last(p: Pair) -> str:
    match p.right:
        case None:
            return "none"
        case right:
            match right.maybe:
                case None:
                    return right.name
                case n:
                    return right.name + str(n)


def last_nested(k: Kind | None, w: str) -> str:
    """The `else` of a chain that holds another `match` and nothing else."""
    out = ""
    match k:
        case Kind.A:
            out = "A"
        case _:
            match w:
                case "x":
                    out = "x"
                case "y":
                    out = "y"
                case _:
                    out = "z"
    return out


def either(x: Leaf | Pair | int) -> str:
    """Each arm keeps the alternatives its own type has."""
    match x:
        case Leaf(name="a") | Pair():
            return "a or pair"
        case Leaf(maybe=1) | Pair(right=None):
            return "leaf 1"
        case Leaf(name=n):
            return n
        case int():
            return "int"


def code(x: str | int) -> int:
    match x:
        case "a" | "b" | "c" | 1:
            return 1
        case "aa" | "bb" | "cc" | 2:
            return 2
        case "d" | "e" | "f":
            return 3
        case _:
            return 0


def text_of(o: object) -> int:
    if isinstance(o, str):
        match o:
            case "a" | "b" | "c" | "d":
                return 1
            case "aa" | "bb" | "cc" | "dd":
                return 2
            case _:
                return 3
    match o:
        case range() as r:
            return len(r) * 10
        case Kind.B:
            return 4
        case Leaf(maybe=Level.HIGH, kind=Kind.B) as leaf:
            return len(leaf.name) + 5
        case Tuned(kind="tuned", LEVEL=3, size=n):
            return n
        case int(1) | float(0.5):
            return 7
        case _:
            return 0


def quoted(o: object) -> int:
    match o:
        case str("a") | str("b") | str("c") | str("d"):
            return 1
        case str("aa") | str("bb") | str("cc") | str("dd"):
            return 2
        case _:
            return 3


def items(ps: list[Pair], named: dict[str, Leaf], leaves: Sequence[Leaf]) -> str:
    out = ""
    match ps[0]:
        case Pair(left=Leaf(name=a)):
            out += a
    match named["k"]:
        case Leaf(name=b):
            out += b
    match leaves:
        case [Leaf(name=c), Leaf(kind=Kind.B, name=d)]:
            out += c + d
        case _:
            out += "-"
    return out


def narrowed(p: Pair) -> str:
    if p.right is None or p.both is None:
        return "none"
    match p.right:
        case Leaf(name=n):
            pass
    match p.both.kind:
        case Kind.A:
            return n + "A"
        case Kind.B:
            return n + "B"


@dataclass
class Tagged:
    leaf: Leaf
    tag: object


def tagged(t: Tagged) -> str:
    match t:
        case Tagged(tag=Kind.B, leaf=Leaf(name=n)):
            return n
        case Tagged(tag=Level.LOW | Kind.A, leaf=leaf):
            return "low " + leaf.name
        case _:
            return "?"


def ignored_values(t: tuple[bool, dict[str, str], list[int]], d: dict[str, list[str]]) -> str:
    """A key whose value is `_` is only looked for, whatever is read next."""
    match t:
        case (True, {"a": x, "b": _}, [_, y]):
            return x + str(y)
        case (_, {"b": _}, [z, *_]):
            return "b" + str(z)
        case _:
            pass
    match d:
        case {"k": _, "l": [first]}:
            return first
        case _:
            return "?"


def data_of(p: Pair) -> int:
    if p.both is None:
        return -1
    match p.both.data:
        case None:
            return 0
        case data:
            return len(data)


def rebinds(p: Pair, leaf: Leaf) -> str:
    """The captures replace a parameter and a local, which may release what they held."""
    last = Leaf("start")
    match p:
        case Pair(left=leaf, right=Leaf() as last):
            pass
        case Pair(left=last):
            pass
    return leaf.name + last.name


@value_type
@dataclass
class Spot:
    x: int


class Known:
    """Values that a pattern names: a container, a tuple, one that may be None."""
    ITEMS: ClassVar[list[int]] = [1, 2]
    ORIGIN: ClassVar[tuple[int, int]] = (0, 0)
    MAYBE: ClassVar[int | None] = 3
    RAW: ClassVar[bytes] = b"raw"


def known(xs: list[int] | None, t: tuple[int, int] | None, n: int | None, b: bytes | None) -> str:
    out = ""
    match xs:
        case Known.ITEMS:
            out += "items "
        case _:
            out += "- "
    match t:
        case Known.ORIGIN:
            out += "origin "
        case _:
            out += "- "
    match n:
        case Known.MAYBE:
            out += "maybe "
        case _:
            out += "- "
    match b:
        case Known.RAW:
            out += "raw" + str(len(b))
        case _:
            out += "-"
    return out


def spot_of(s: Spot | None) -> str:
    match s:
        case Spot(x=1):
            return "one"
        case whole if whole is None:
            return "none"
        case Spot(x=x):
            return str(x)
        case _:
            return "?"


def own_subject(s: Spot | None) -> str:
    """Captures that bind the subject's own name again, while later cases still read the subject."""
    match s:
        case s if s is None:
            return "none"
        case Spot(x=1) as s:
            return "one" + str(s.x)
        case Spot(x=x):
            return str(x)
        case _:
            return "?"


@dataclass
class Packet:
    size: int
    data: bytes
    leaf: Leaf


def replaces(p: Packet, data: bytes, first: Leaf) -> str:
    """Captures that replace what may run no code when it goes, and what may."""
    last = Leaf("start")
    match p:
        case Packet(size=Level.HIGH, data=data, leaf=first):
            pass
        case Packet(leaf=Leaf() as last, data=data):
            pass
    match p:
        case Packet(leaf=Leaf(maybe=None) as last, size=Level.LOW, data=data):
            pass
        case _:
            pass
    return f"{first.name} {last.name} {len(data)}"


@dataclass
class Crate:
    packet: Packet


def replaces_inside(c: Crate, data: bytes) -> str:
    """A capture is bound while what holds it is still to be read."""
    last = Leaf("start")
    match c:
        case Crate(packet=Packet(size=1, data=data, leaf=last)):
            pass
        case Crate(packet=Packet(leaf=Leaf() as last, data=data)):
            pass
    return f"{last.name} {len(data)}"


def total[M: dict[str, int]](m: M) -> int:
    match m:
        case {"a": a, "b": b}:
            return a + b
        case {"a": a}:
            return a
        case _:
            return 0


def is_b[T](x: T) -> bool:
    match x:
        case Kind.B:
            return True
        case _:
            return False


def test_nested_and_decided() -> None:
    a = Leaf("a")
    b = Leaf("b", Kind.B, maybe=4)
    assert [nested_last(Pair(a)), nested_last(Pair(a, a)), nested_last(Pair(a, b))] == ["none", "a", "b4"]
    assert [last_nested(Kind.A, ""), last_nested(None, "x"), last_nested(None, "y"), last_nested(Kind.B, "")] == ["A", "x", "y", "z"]
    assert [either(a), either(Leaf("c", maybe=1)), either(b), either(Pair(a)), either(3)] == ["a or pair", "leaf 1", "b", "a or pair", "int"]
    assert [code("b"), code("cc"), code("f"), code(""), code(1), code(2), code(3)] == [1, 2, 3, 0, 1, 2, 0]
    assert [text_of("c"), text_of("cc"), text_of("x"), text_of(range(3)), text_of(Kind.B), text_of(Tuned(9))] == [1, 2, 3, 30, 4, 9]
    assert [text_of(Leaf("bb", Kind.B, maybe=2)), text_of(1), text_of(0.5), text_of(None or 2)] == [7, 7, 7, 0]
    assert [quoted("d"), quoted("aa"), quoted("zz"), quoted(4)] == [1, 2, 3, 3]
    assert items([Pair(a)], {"k": b}, [a, b]) == "abab" and items([Pair(b)], {"k": a}, [a]) == "ba-"
    assert [narrowed(Pair(a)), narrowed(Pair(a, b, both=a)), narrowed(Pair(a, a, both=b))] == ["none", "bA", "aB"]
    assert [rebinds(Pair(a, b), Leaf("p")), rebinds(Pair(b), Leaf("p"))] == ["ab", "pb"]
    assert [tagged(Tagged(a, Kind.B)), tagged(Tagged(a, 1)), tagged(Tagged(b, Kind.A)), tagged(Tagged(b, "s"))] == ["a", "low a", "low b", "?"]
    assert ignored_values((True, {"a": "x", "b": ""}, [1, 2]), {}) == "x2" and ignored_values((False, {"b": ""}, [3]), {}) == "b3"
    assert ignored_values((True, {}, []), {"k": [], "l": ["f"]}) == "f" and ignored_values((True, {}, []), {"k": []}) == "?"
    assert [data_of(Pair(a)), data_of(Pair(a, both=a)), data_of(Pair(a, both=Leaf("d", data=b"abc")))] == [-1, 0, 3]
    assert known([1, 2], (0, 0), 3, b"raw") == "items origin maybe raw3" and known(None, None, None, None) == "- - - -"
    assert known([1], (0, 1), 4, b"r") == "- - - -"
    assert [spot_of(Spot(1)), spot_of(None), spot_of(Spot(7))] == ["one", "none", "7"]
    assert [own_subject(None), own_subject(Spot(1)), own_subject(Spot(7))] == ["none", "one1", "7"]
    assert replaces(Packet(2, b"ab", a), b"", Leaf("f")) == "a start 2"
    assert replaces(Packet(1, b"abc", a), b"", Leaf("f")) == "f a 3"
    assert [replaces_inside(Crate(Packet(n, b"abc", a)), b"") for n in (1, 2)] == ["a 3", "a 3"]
    assert [total({"a": 1, "b": 2}), total({"a": 5}), total({"c": 1})] == [3, 5, 0]
    assert is_b(Kind.B) and not is_b(Kind.A)
    xs = [1, 2, 3]
    rest: list[object] = list(xs[1:])
    assert rest == [2, 3]


def test_user_code_between_reads() -> None:
    assert swapped(Swapper()) == "first first 1 1 new1"
    assert [swapped_leaf(Swapper())] == ["second"]
    for tag, expected in [("one", "one replaced"), ("two", "other replaced")]:
        holder = Holder(Pair(Leaf(tag)), Same(tag))
        holder.same.owner = holder
        assert replaced(holder) == expected
    assert dropped(Pair(Leaf("x"))) == "x x dropped"
    t = Table()
    assert table(t) == "aabb" and t.asked == ["a", "b"]


def test_places() -> None:
    a = Leaf("a")
    b = Leaf("b", Kind.B, Level.HIGH, Word.STOP)
    assert flags(Pair(a, None, [True, False, True])) == "TFalse1"
    assert flags(Pair(a, None, [False])) == "oneFalse"
    assert flags(Pair(a, None, [], [a, b])) == "ab"
    assert flags(Pair(a, None, [], [], {"k": a, "o": b})) == "ab"
    assert flags(Pair(a, None, [], [], {}, (Leaf("t2"), 7))) == "t27"
    assert flags(Pair(a, both=b)) == "all b" and flags(Pair(a, both=a)) == "kind A" and flags(Pair(a)) == "none"
    assert in_loop([Pair(a, b), Pair(b), Pair(b, a)]) == ["abb", "b", "baa"]


def test_optional_values() -> None:
    assert optional(3, b"ab", Same("one"), Kind.A) == ["4", "2", "one", "a"]
    assert optional(0, b"", Same("two"), Kind.B) == ["low", "-", "two", "b"]
    assert optional(None, None, None, None) == ["no", "-", "nothing", "k"]
    assert optional(9, b"abc", None, None) == ["9", "bytes", "nothing", "k"]


def test_subjects() -> None:
    assert module_subject() == "module" and [computed(1), computed(2)] == ["no right", "r"]
    assert [outer(Leaf("a"), 1), outer(make(1), 2)] == ["one", "pair 2"]
    assert displays([1], 1, "z") == ["either", "any", "1", "z"]
    assert displays([1, 2, 3], 2, "z") == ["z", "any", "2", "z"]
    assert [renamed(4, {}, ""), renamed("x", {}, ""), renamed("7", {}, ""), renamed("q", {}, "")] == ["i4", "x", "n7", "ValueError"]
    assert [renamed(None, {"a": 1, "b": 2}, ""), renamed(None, {"a": 5}, ""), renamed(None, {}, "s")] == ["rest 1", "w5", "s"]
    assert TOTAL == 4


def test_type_parameters() -> None:
    assert [boxed(Box(4)), boxed(Shape[int]()), held_box(Box(5)), held_box(Shape[int]())] == [4, -1, 5, -1]
    assert [number(Tag("abc")), number(Labeled("abc"))] == [3, -1]
    parrot = Parrot()
    assert [abstract(parrot, None, None), abstract(parrot, parrot, parrot), abstract(1, None, None)] == ["2--", "hi4nutnut", "?--"]
    assert [ends([1, 2, 3]), ends([1])] == [4, 0]
    none: str | None = None
    assert [none_or(none, "a"), none_or(1, "a"), none_or("x", "b")] == ["None", "a", "b"]
    assert [truth(True), anything(None), anything(make(1))] == ["int True", "None", "object"]


def test_words() -> None:
    assert commands("a", Word.GO) == [1, 10] and commands("bb", Word.GO) == [2, 12] and commands(None, Word.STOP) == [3, 11]
    assert [commands(w, Word.STOP)[0] for w in ["ddd", "qq", "eeee", "zzzz", ""]] == [4, 5, 6, 7, 7]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_user_code_between_reads, test_user_code_between_reads.__name__)
    registry.add_test_method(test_nested_and_decided, test_nested_and_decided.__name__)
    registry.add_test_method(test_places, test_places.__name__)
    registry.add_test_method(test_optional_values, test_optional_values.__name__)
    registry.add_test_method(test_subjects, test_subjects.__name__)
    registry.add_test_method(test_type_parameters, test_type_parameters.__name__)
    registry.add_test_method(test_words, test_words.__name__)
