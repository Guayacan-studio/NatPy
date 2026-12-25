# natpy-test: kind=case expect=run
# summary: members reached through generics: `__call__` and operators of generic classes (inherited ones, and ones with
#   type parameters of their own), members of a bounded or constrained `T` whatever class stands for it, generic methods in
#   a lambda, and `except` of a generic exception class
# exercises: 01-type-system/generics.md, 03-semantics/operators-dunders.md, 02-runtime-library/exceptions.md
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from natpy import value_type
from test_registry import ITestRegistry


class Stage[I, O]:
    fn: Callable[[I], O]

    def __init__(self, fn: Callable[[I], O]) -> None:
        self.fn = fn

    def __call__(self, items: list[I]) -> list[O]:
        return [self.fn(i) for i in items]


class Named[O](Stage[str, O]):
    pass


class Runner:
    stage: Stage[str, int]

    def __init__(self, stage: Stage[str, int]) -> None:
        self.stage = stage


def size(s: str) -> int:
    return len(s)


def apply[A, B](st: Stage[A, B], x: A) -> B:
    return st([x])[0]


def test_call_dunder_of_generic_classes() -> None:
    st: Stage[str, int] = Stage(size)
    out = st(["a", "bcd"])
    assert out[1] + 1 == 4 and [n * 2 for n in out] == [2, 6]
    named: Named[int] = Named(size)
    first = named(["xy"])[0]
    assert first + 1 == 3 and Runner(st).stage(["abc"])[0] - 1 == 2 and [st][0](["q"])[0] == 1
    assert apply(st, "four") + 1 == 5


class Pipe[A]:
    v: A

    def __init__(self, v: A) -> None:
        self.v = v

    def __rshift__[B](self, nxt: Pipe[B]) -> Pipe[B]:
        return nxt

    def __or__[B](self, fn: Callable[[A], B]) -> Pipe[B]:
        return Pipe(fn(self.v))

    def __truediv__[B](self, other: B) -> Pipe[tuple[A, B]]:
        return Pipe((self.v, other))

    def __radd__[B](self, other: B) -> tuple[B, A]:
        return (other, self.v)

    def twice[B](self, fn: Callable[[A], B]) -> Pipe[tuple[B, B]]:
        done = self | fn
        return self >> Pipe((done.v, done.v))


class SubPipe(Pipe[int]):
    pass


class Par:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __rshift__(self, fn: Callable[[int], int]) -> Par:
        return Par(fn(self.n))


class Bag[T]:
    def __or__(self, other: Bag[T]) -> Bag[T]:
        return other


class Ints(Bag[int]):
    lo: int = 0


def double(x: int) -> int:
    return 2 * x


def test_operators_with_type_parameters() -> None:
    p = Pipe(1) >> Pipe("a")
    assert p.v == "a" and (Pipe(1) >> SubPipe(7)).v + 1 == 8 and (SubPipe(1) >> p).v.upper() == "A"
    assert (Pipe(3) | double).v + 1 == 7 and (Pipe(3) | (lambda x: str(x + 1))).v + "!" == "4!"
    assert (Pipe(3) | double | str).v == "6" and (Pipe(3) / "x").v == (3, "x") and ("l" + Pipe(3)) == ("l", 3)
    assert Pipe(4).twice(double).v == (8, 8)
    assert (Par(3) >> double).n == 6 and (Par(3) >> (lambda x: x - 1)).n == 2
    assert isinstance(Ints() | Ints(), Ints)


class Keyed(Protocol):
    @property
    def key(self) -> str: ...


class Weighted(Keyed, Protocol):
    unit: str

    def weight(self) -> int: ...


class Plain:
    key: str = "plain"
    unit: str = "g"

    def weight(self) -> int:
        return 1


class Computed:
    unit: str = "kg"

    @property
    def key(self) -> str:
        return "prop"

    def weight(self) -> int:
        return 2


@value_type
@dataclass(frozen=True)
class Val:
    key: str
    unit: str

    def weight(self) -> int:
        return 3


@value_type
@dataclass(frozen=True)
class ValComputed:
    unit: str

    @property
    def key(self) -> str:
        return "vp"

    def weight(self) -> int:
        return 4


def show[T: Weighted](x: T) -> str:
    return x.key + str(x.weight()) + x.unit


def keys[T: Keyed](xs: list[T]) -> list[str]:
    read: Callable[[T], str] = lambda t: t.key
    return sorted(x.key for x in xs) + [read(x) for x in xs]


def arm[T: (Plain, Computed)](x: T) -> str:
    return x.key + str(x.weight())


def value_arm[T: (Val, ValComputed)](x: T) -> str:
    return x.key + str(x.weight())


class Shape:
    w: int = 2

    @property
    def area(self) -> int:
        return self.w * 2

    @property
    def side(self) -> int:
        return self.w

    @side.setter
    def side(self, v: int) -> None:
        self.w = v


class Square(Shape):
    @property
    def area(self) -> int:
        return self.w * self.w


class BadKey:
    @property
    def key(self) -> str:
        raise ValueError("no key")


def grown[T: Shape](xs: list[T]) -> int:
    n = 0
    for x in xs:
        x.side = x.side + 1
        x.side += 1
        n += x.area
    return n


def read_key[T: Keyed](x: T) -> str:
    try:
        return x.key
    except ValueError as e:
        return "failed: " + str(e)


def test_members_of_a_type_parameter() -> None:
    assert show(Plain()) == "plain1g" and show(Computed()) == "prop2kg"
    assert show(Val("v", "u")) == "v3u" and show(ValComputed("u")) == "vp4u"
    assert keys([Plain()]) == ["plain", "plain"] and keys([Val("b", ""), Val("a", "")]) == ["a", "b", "b", "a"]
    assert arm(Plain()) == "plain1" and arm(Computed()) == "prop2"
    assert value_arm(Val("v", "")) == "v3" and value_arm(ValComputed("")) == "vp4"
    assert grown([Square(), Square()]) == 32 and grown([Shape()]) == 8
    assert read_key(BadKey()) == "failed: no key" and read_key(Plain()) == "plain"


def check[T](v: T, prop: Callable[[T], bool]) -> bool:
    return prop(v)


def test_generic_methods_of_a_lambda_parameter() -> None:
    assert check(["a", "b"], lambda ws: ws.index("b") == 1)
    assert check([3, 1], lambda ws: [w for w in ws if ws.index(w) == 0] == [3])
    assert check(Pipe(2), lambda p: (p >> Pipe("z")).v == "z" and (p | double).v == 4)
    assert check([Pipe(2)], lambda ps: ps[0].twice(double).v == (4, 4))


class CycleError[N](Exception):
    nodes: list[N]

    def __init__(self, nodes: list[N]) -> None:
        super().__init__("cycle")
        self.nodes = nodes


class LongCycleError[N](CycleError[N]):
    pass


class IntCycleError(CycleError[int]):
    pass


class Tagged[T](ValueError):
    pass


def fail[N](xs: list[N]) -> None:
    if len(xs) > 2:
        raise LongCycleError(xs)
    if len(xs) > 1:
        raise CycleError(xs)
    raise Tagged[N]("short")


def caught(xs: list[str]) -> str:
    try:
        fail(xs)
    except LongCycleError as e:
        return "long " + str(e)
    except CycleError as e:
        return type(e).__name__ + " " + str(e)
    except (Tagged, KeyError) as e:
        return "tagged " + str(e)
    return "none"


def test_except_of_a_generic_class() -> None:
    assert caught(["a", "b"]) == "CycleError cycle" and caught(["a", "b", "c"]) == "long cycle"
    assert caught(["a"]) == "tagged short"
    try:
        raise IntCycleError([1])
    except CycleError as e:
        assert isinstance(e, IntCycleError) and e.nodes == [1]
    try:
        try:
            raise KeyError("k")
        except CycleError:
            assert False
    except LookupError as e:
        assert str(e) == "'k'"
    try:
        fail([1])
    except ValueError as e:
        assert str(e) == "short"


class Reporter(Protocol):
    def line(self, x: int = 1, n: float = 3.5, *, k: int = 2, s: str = "s") -> str: ...
    def total(self, a: int, *rest: int) -> int: ...
    def show(self, a: object, b: str | None = "q") -> str: ...


class ByName:
    def line(self, x: int = 1, n: float = 3.5, *, k: int = 2, s: str = "s") -> str:
        return f"{x} {n} {k} {s}"

    def total(self, a: int, *rest: int) -> int:
        return a + sum(rest)

    def show(self, a: object, b: str | None = "q") -> str:
        return f"{a} {b}"


class ReporterChild(ByName):
    pass


@value_type
@dataclass
class Compact:
    a: int

    def line(self, x: int = 1, n: float = 3.5, *, k: int = 2, s: str = "s") -> str:
        return f"c{x} {n} {k} {s}"

    def total(self, a: int, *rest: int) -> int:
        return self.a + a + sum(rest)

    def show(self, a: object, b: str | None = "q") -> str:
        return f"{a} {b}"


class Putter[U](Protocol):
    def put(self, u: U, n: int = 1, w: U | None = None) -> str: ...


class Slot[U]:
    u: U

    def __init__(self, u: U) -> None:
        self.u = u

    def put(self, u: U, n: int = 1, w: U | None = None) -> str:
        return f"{self.u} {u} {n} {w}"


def report[T: Reporter](t: T) -> list[str]:
    return [t.line(), t.line(n=4.5, x=3), t.line(1, 3.5, k=5), t.line(2, 0.5, s="z", k=1), str(t.total(1)),
            str(t.total(1, 2, 3)), t.show(3), t.show("x", None), t.show(t.total(2), b="w")]


def report_child[T: ByName](t: T) -> list[str]:
    return [t.line(n=4.5), t.line(k=5), t.line(2, s="z")]


def put_ints[T: Putter[int]](t: T) -> list[str]:
    return [t.put(3), t.put(u=2, n=5), t.put(3, 1, w=4)]


def put_strs[T: Slot[str]](t: T) -> list[str]:
    return [t.put("a"), t.put("b", w="c"), t.put(u="d", n=5)]


def test_keyword_arguments_on_a_type_parameter() -> None:
    assert report(ByName()) == ["1 3.5 2 s", "3 4.5 2 s", "1 3.5 5 s", "2 0.5 1 z", "1", "6", "3 q", "x None", "2 w"]
    assert report(Compact(10))[1:6] == ["c3 4.5 2 s", "c1 3.5 5 s", "c2 0.5 1 z", "11", "16"]
    assert report_child(ReporterChild()) == ["1 4.5 2 s", "1 3.5 5 s", "2 3.5 2 z"]
    assert put_ints(Slot[int](0)) == ["0 3 1 None", "0 2 5 None", "0 3 1 4"]
    assert put_strs(Slot[str]("s")) == ["s a 1 None", "s b 1 c", "s d 5 None"]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_call_dunder_of_generic_classes, test_call_dunder_of_generic_classes.__name__)
    registry.add_test_method(test_operators_with_type_parameters, test_operators_with_type_parameters.__name__)
    registry.add_test_method(test_members_of_a_type_parameter, test_members_of_a_type_parameter.__name__)
    registry.add_test_method(test_generic_methods_of_a_lambda_parameter, test_generic_methods_of_a_lambda_parameter.__name__)
    registry.add_test_method(test_except_of_a_generic_class, test_except_of_a_generic_class.__name__)
    registry.add_test_method(test_keyword_arguments_on_a_type_parameter, test_keyword_arguments_on_a_type_parameter.__name__)
