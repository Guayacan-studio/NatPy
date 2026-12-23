# natpy-test: kind=case expect=run
# summary: `self`, and values of any type, as operands of an operator, an in-place operator, a subscript, a call, a
#   display or a comparison whose parameter or slot is an `object`.
# exercises: 03-semantics/operators-dunders.md, 04-compiler-internals/conversion-ir.md

from __future__ import annotations

from dataclasses import dataclass

from natpy import value_type
from test_registry import ITestRegistry


class selfop__Node:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __iadd__(self, o: selfop__Node) -> selfop__Node:
        self.n += o.n
        return self

    def __add__(self, o: selfop__Node) -> selfop__Node:
        return selfop__Node(self.n + o.n)

    def add_to(self, total: selfop__Node) -> selfop__Node:
        total += self
        return total

    def plus(self, total: selfop__Node) -> int:
        return (total + self).n * 100 + (self + total).n


class selfop__Sink:
    seen: list[object]

    def __init__(self) -> None:
        self.seen = []

    def __add__(self, o: object) -> int:
        self.seen.append(o)
        return len(self.seen)

    def __iadd__(self, o: object) -> selfop__Sink:
        self.seen.append(o)
        return self

    def __getitem__(self, o: object) -> bool:
        return o is self.seen[0]

    def __setitem__(self, o: object, v: object) -> None:
        self.seen.append(o)
        self.seen.append(v)

    def __call__(self, o: object) -> bool:
        return o is self.seen[0]

    def __contains__(self, o: object | None) -> bool:
        return o is None or o in self.seen


def selfop__same(o: object, p: object | None = None) -> bool:
    return o is p


class selfop__Giver:
    o: object

    def __init__(self) -> None:
        self.o = self

    def give(self, s: selfop__Sink) -> None:
        s += self
        count = s + self
        assert count == 2
        s[self] = self
        s.seen[0] = self
        assert s[self] and s(self) and self in s and None in s and 3 not in s
        assert len(s.seen) == 4 and all(x is self for x in s.seen)

    def store(self) -> None:
        xs: list[object] = [self, (self, 1)]
        d: dict[str, object] = {"a": self}
        ys = xs + [self]
        o: object = self
        t: tuple[object, int] = (self, 1)
        u: object = self if len(xs) > 0 else 3
        assert xs[0] is self and d["a"] is self and ys[2] is self and o is self and t[0] is self and u is self
        assert self.o is self and selfop__same(self, self) and self in xs and xs.index(self) == 0


@value_type
@dataclass(frozen=True)
class selfop__Value:
    n: int

    def give(self, s: selfop__Sink) -> int:
        s += self
        xs: list[object] = [self]
        assert xs[0] == s.seen[0]
        return s + self


def test_self_as_operand() -> None:
    total = selfop__Node(1)
    assert selfop__Node(4).add_to(total).n == 5 and total.n == 5
    assert selfop__Node(2).plus(total) == 707
    selfop__Giver().give(selfop__Sink())
    selfop__Giver().store()
    assert selfop__Value(3).give(selfop__Sink()) == 2


class selfop__Log:
    n: int
    last: object | None

    def __init__(self) -> None:
        self.n = 0
        self.last = None

    def __add__(self, o: object) -> str:
        return f"add {o}"

    def __radd__(self, o: object) -> str:
        return f"radd {o}"

    def __mul__(self, o: object | None) -> str:
        return f"mul {o}"

    def __iadd__(self, o: object | None) -> selfop__Log:
        self.last = o
        return self

    def __lt__(self, o: object) -> bool:
        return isinstance(o, int)

    def __divmod__(self, o: object) -> str:
        return f"divmod {o}"

    def __lshift__(self, o: object) -> selfop__Log:
        self.n += 1
        return self


def selfop__multiply(g: selfop__Log, x: int | None, s: str | None) -> str:
    return f"{g * x} {g * s} {g * None}"


def test_any_value_as_object_operand() -> None:
    g = selfop__Log()
    assert g + 1 == "add 1" and g + "a" == "add a" and g + 1.5 == "add 1.5" and g + True == "add True"
    assert g + (1, "x") == "add (1, 'x')" and g + [1, 2] == "add [1, 2]"
    assert 1 + g == "radd 1" and "s" + g == "radd s" and [3] + g == "radd [3]" and 2.5 + g == "radd 2.5"
    assert selfop__multiply(g, None, "q") == "mul None mul q mul None"
    assert selfop__multiply(g, 4, None) == "mul 4 mul None mul None"
    g += 5
    assert str(g.last) == "5"
    g += None
    assert g.last is None
    assert g < 3 and not g < "a" and divmod(g, 4) == "divmod 4" and (g << 1 << "a" << [2]).n == 3


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_self_as_operand, test_self_as_operand.__name__)
    registry.add_test_method(test_any_value_as_object_operand, test_any_value_as_object_operand.__name__)
