# natpy-test: kind=case expect=run
# summary: operators declared on an ABC with no fields and on a generic base, `self` as the operand of a dunder called by
#   name, unary dunders returning another type, comparison dunders returning no bool, and lookups in an empty display
# exercises: 03-semantics/operators-dunders.md
from __future__ import annotations

from abc import ABC, abstractmethod

from test_registry import ITestRegistry


class Term(ABC):
    @abstractmethod
    def sql(self) -> str: ...

    def __add__(self, o: Term) -> Term:
        return Lit(self.sql() + "+" + o.sql())

    def __radd__(self, o: int) -> Term:
        return Lit(str(o) + "r+" + self.sql())

    def __sub__(self, o: Term | int) -> Term:
        return Lit(self.sql() + "-" + (o.sql() if isinstance(o, Term) else str(o)))

    def __mul__(self, o: int) -> Term:
        return Lit(self.sql() + "*" + str(o))

    def __truediv__(self, o: Term) -> Term:
        return Lit(self.sql() + "/" + o.sql())

    def __and__(self, o: Term) -> Term:
        return Lit(self.sql() + "&" + o.sql())

    def __lshift__(self, o: Term) -> Term:
        return Lit(self.sql() + "<<" + o.sql())

    def __neg__(self) -> Term:
        return Lit("-" + self.sql())

    def __invert__(self) -> str:
        return "~" + self.sql()

    def __lt__(self, o: Term) -> bool:
        return self.sql() < o.sql()


class Lit(Term):
    v: str

    def __init__(self, v: str) -> None:
        self.v = v

    def sql(self) -> str:
        return self.v


class Over(Term):
    def sql(self) -> str:
        return "over"

    def __add__(self, o: Term) -> Term:
        return Lit("O" + o.sql())


def combine(a: Term, b: Term) -> str:
    return ((a + b) - a * 3).sql()


def test_operators_of_an_interface() -> None:
    a, b = Lit("a"), Lit("b")
    assert (a + b).sql() == "a+b" and (3 + a).sql() == "3r+a" and (a - b).sql() == "a-b" and (a - 4).sql() == "a-4"
    assert (a / b).sql() == "a/b" and (a & b).sql() == "a&b" and (a << b).sql() == "a<<b"
    assert (-a).sql() == "-a" and ~a == "~a" and a < b
    assert (Over() + a).sql() == "Oa" and (a + Over()).sql() == "a+over"
    assert combine(Over(), b) == "Ob-over*3" and combine(a, b) == "a+b-a*3"


class Bag[T]:
    xs: list[T]

    def __init__(self, xs: list[T]) -> None:
        self.xs = xs

    def __add__(self, o: Bag[T]) -> Bag[T]:
        return Bag(self.xs + o.xs)

    def __radd__(self, o: int) -> int:
        return o + len(self.xs)

    def __or__(self, o: T) -> Bag[T]:
        return Bag(self.xs + [o])

    def __neg__(self) -> int:
        return -len(self.xs)

    def __pos__(self) -> str:
        return "+"

    def __invert__(self) -> Bag[T]:
        return self


class Ints(Bag[int]):
    def twice(self) -> list[int]:
        return (self + self).xs


def test_operators_of_a_generic_base() -> None:
    a = Ints([1, 2])
    assert (a + a).xs == [1, 2, 1, 2] and 5 + a == 7 and (a | 3).xs == [1, 2, 3] and a.twice() == [1, 2, 1, 2]
    assert -a == -2 and +a == "+" and (~a).xs == [1, 2]


class Frac:
    n: float

    def __init__(self, n: float) -> None:
        self.n = n

    def __truediv__(self, o: Frac | float) -> Frac:
        return Frac(self.n / (o.n if isinstance(o, Frac) else o))

    def __rtruediv__(self, o: float) -> Frac:
        return Frac(o) / self

    def __floordiv__(self, o: Frac) -> float:
        return self.n // o.n

    def __getitem__(self, o: Frac | float) -> float:
        return self.n + (o.n if isinstance(o, Frac) else o)

    def __divmod__(self, o: Frac) -> float:
        return self.n + o.n

    def by_name(self, o: float) -> list[float]:
        return [(Frac(o) / self).n, Frac(o) // self, Frac(o)[self], divmod(Frac(o), self), (self / self).n]

    def in_dict(self, d: dict[Frac, Frac]) -> int:
        d[self] = self
        n = len(d) + int(d[self].n)
        del d[self]
        return n + len(d)


def test_self_as_operand() -> None:
    f = Frac(4.0)
    assert f.by_name(8.0) == [2.0, 2.0, 12.0, 12.0, 1.0] and (1.0 / f).n == 0.25 and f.in_dict({}) == 5


class Cond:
    s: str

    def __init__(self, s: str) -> None:
        self.s = s

    def __and__(self, o: Cond) -> Cond:
        return Cond(f"({self.s} AND {o.s})")

    def __bool__(self) -> bool:
        return "x" not in self.s


class Col:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name

    def __lt__(self, v: object) -> Cond:
        return Cond(f"{self.name} < {v}")

    def __gt__(self, v: object) -> Cond:
        return Cond(f"{self.name} > {v}")

    def __ge__(self, v: int) -> Cond:
        return Cond(f"{self.name} >= {v}")

    def __eq__(self, v: object) -> Cond:
        return Cond(f"{self.name} = {v}")

    def __str__(self) -> str:
        return self.name

    def both(self, o: Col) -> Cond:
        return (self < o) & (o == self)


class SubCol(Col):
    pass


class Rank:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __lt__(self, o: Rank) -> int:
        return o.n - self.n

    def __le__(self, o: Rank) -> list[int]:
        return [self.n, o.n]

    def __ne__(self, o: object) -> str:
        return "ne"


class Fluent[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def __gt__(self, o: T) -> list[T]:
        return [self.v, o]


def test_comparisons_returning_no_bool() -> None:
    c, x = Col("age"), Col("x")
    assert ((c >= 18) & (c < 65)).s == "(age >= 18 AND age < 65)"
    e = c < 5
    assert e.s == "age < 5" and (3 < c).s == "age > 3" and (c == 5).s == "age = 5" and (c == x).s == "age = x"
    assert (c == SubCol("s")).s == "s = age" and (SubCol("q") < c).s == "q < age"
    assert c.both(x).s == "(age < x AND x = age)"
    # As a condition, negated or in a chain, its truth decides.
    seen: list[str] = []
    for k in [c, x]:
        if k < 3:
            seen.append(k.name)
        while k < 3 and len(seen) < 2:
            seen.append("w")
    assert seen == ["age", "w"]
    assert not (x < 1) and bool(c < 1) and not bool(x == 1) and (x != 1) and not (c != 1)
    assert [k.name for k in [c, x] if k < 4] == ["age"]
    assert 1 < c < 5 and not (1 < x < 5)
    picked: Cond = c < 3 if len(seen) > 5 else c > 4
    assert picked.s == "age > 4"
    a, b = Rank(1), Rank(4)
    assert (a < b) + 1 == 4 and (a <= b) == [1, 4] and (a != b) == "ne" and (1 if a < a else 2) == 2
    assert (Fluent(3) > 4) == [3, 4] and (Fluent("a") > "b") == ["a", "b"]


def test_empty_displays() -> None:
    missing: list[str] = []
    for i in range(4):
        try:
            if i == 0:
                {}["a"]
            elif i == 1:
                del {}[2.5]
            elif i == 2:
                {}[(1, 2)]
            else:
                [][0]
        except KeyError as e:
            missing.append(str(e))
        except IndexError:
            missing.append("index")
    assert missing == ["'a'", "2.5", "(1, 2)", "index"]
    assert {}.get(1) is None and 1 not in {} and "a" not in {} and 3 not in []


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_operators_of_an_interface, test_operators_of_an_interface.__name__)
    registry.add_test_method(test_operators_of_a_generic_base, test_operators_of_a_generic_base.__name__)
    registry.add_test_method(test_self_as_operand, test_self_as_operand.__name__)
    registry.add_test_method(test_comparisons_returning_no_bool, test_comparisons_returning_no_bool.__name__)
    registry.add_test_method(test_empty_displays, test_empty_displays.__name__)
