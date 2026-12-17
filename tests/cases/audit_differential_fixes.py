# natpy-test: kind=case expect=run
# summary: shapes a differential CPython-vs-NatPy audit found miscompiled -- `raise Cls` with a bare exception class (and `from Cls`), `x is Enum.MEMBER` (also nullable), exact `int ** int` above 2**53 (and `**=`), a literal negative exponent typed float, 3-argument `pow`, `int(s, base)`, and list slice assignment / deletion with stop < start
# exercises: 02-runtime-library/exceptions.md, 03-semantics/operators-dunders.md, 01-type-system/value-vs-reference.md, 02-runtime-library/collections.md

from __future__ import annotations
from enum import Enum
from test_registry import ITestRegistry


class AuditError(Exception):
    pass


def raise_bare(kind: int) -> int:
    if kind == 0:
        raise ValueError
    if kind == 1:
        raise AuditError
    if kind == 2:
        raise KeyError from AuditError
    return kind


def test_raise_bare_class() -> None:
    seen: list[str] = []
    for kind in range(4):
        try:
            raise_bare(kind)
            seen.append("none")
        except ValueError as e:
            seen.append("value:" + repr(e))
        except AuditError as e:
            seen.append("audit:" + str(len(e.args)))
        except KeyError as e:
            seen.append("key:" + repr(e.__cause__))
    assert seen == ["value:ValueError()", "audit:0", "key:AuditError()", "none"]


class Kind(Enum):
    A = 1
    B = 2


class Holder:
    kind: Kind

    def __init__(self, kind: Kind) -> None:
        self.kind = kind


def maybe_kind(i: int) -> Kind | None:
    if i == 0:
        return None
    return Kind.A if i == 1 else Kind.B


def test_enum_identity() -> None:
    h = Holder(Kind.B)
    k = Kind.A
    assert k is Kind.A and k is not Kind.B
    assert h.kind is Kind.B and not (h.kind is Kind.A)
    got: list[bool] = []
    for i in range(3):
        x = maybe_kind(i)
        got.append(x is Kind.A)
        got.append(x is None)
        got.append(Kind.B is x)
    assert got == [False, True, False, True, False, False, False, False, True]


def ipow(a: int, b: int) -> int:
    return a ** b


def test_int_pow_exact() -> None:
    assert 3 ** 39 == 4052555153018976267
    assert ipow(7, 22) == 3909821048582988049
    assert ipow(-3, 39) == -4052555153018976267
    assert ipow(10, 18) + 1 == 1000000000000000001
    x = 3
    x **= 39
    assert x == 4052555153018976267
    assert pow(3, 39) == 4052555153018976267
    assert 2 ** -1 == 0.5 and pow(2, -2) == 0.25


def test_pow_mod() -> None:
    assert pow(3, 4, 5) == 1
    assert pow(2, 100, 1000007) == 698635
    assert pow(-3, 3, 7) == 1 and pow(3, 3, -7) == -1 and pow(3, -1, 7) == 5 and pow(5, 0, 1) == 0
    for args in [(2, -1, 4), (2, 3, 0)]:
        try:
            pow(args[0], args[1], args[2])
            assert False
        except ValueError:
            pass


def int_or_error(s: str, base: int) -> str:
    try:
        return str(int(s, base))
    except ValueError:
        return "error"


def test_int_base() -> None:
    assert int("ff", 16) == 255 and int("0b101", 0) == 5 and int("777", 8) == 511 and int("z", 36) == 35
    assert int("12") == 12
    cases: list[tuple[str, int]] = [("0x1F", 16), ("0x1F", 0), ("017", 0), ("00", 0), (" -0b1_01 ", 0),
                                    ("1__0", 10), ("1_", 10), ("0x_ff", 16), ("12", 2), ("", 10), ("10", 37),
                                    ("-9223372036854775808", 10), ("Ff", 16)]
    got = [int_or_error(s, b) for s, b in cases]
    assert got == ["31", "31", "error", "0", "-5", "error", "error", "255", "error", "error", "error",
                   "-9223372036854775808", "255"]


def test_slice_assign_reversed_bounds() -> None:
    results: list[list[int]] = []
    for lo, hi in [(4, 2), (5, 0), (-1, 1), (2, -5)]:
        a = [3, 1, 2, 2, 2, 6]
        a[lo:hi] = [7, 8]
        results.append(a)
    assert results == [[3, 1, 2, 2, 7, 8, 2, 6], [3, 1, 2, 2, 2, 7, 8, 6], [3, 1, 2, 2, 2, 7, 8, 6],
                       [3, 1, 7, 8, 2, 2, 2, 6]]
    b = [1, 2, 3, 4, 5]
    del b[3:1]
    assert b == [1, 2, 3, 4, 5]


def best_move(k: int) -> tuple[int, tuple[int, int] | None]:
    if k == 0:
        return 0, None
    return k, (k, k + 1)


def first_or_none(k: int) -> tuple[float | None, str]:
    if k == 0:
        return None, "none"
    return k * 0.5, "some"


def test_tuple_display_none_into_value_slot() -> None:
    score, mv = best_move(0)
    assert score == 0 and mv is None
    score, mv = best_move(3)
    assert mv is not None and mv[1] == 4
    assert first_or_none(0)[0] is None and first_or_none(2) == (1.0, "some")
    t: tuple[int, int | None] = (1, None)
    assert t[1] is None and t[0] == 1


class OrderLog:
    calls: list[str]
    items: list[int]

    def __init__(self) -> None:
        self.calls = []
        self.items = [0, 0, 0]

    def i(self, x: int) -> int:
        self.calls.append("i" + str(x))
        return x

    def s(self, x: str) -> str:
        self.calls.append("s" + x)
        return x

    def lst(self) -> list[int]:
        self.calls.append("lst")
        return self.items


def test_min_max_evaluate_each_argument_once() -> None:
    log = OrderLog()
    a = max(log.i(1), log.i(2))
    b = min(log.i(3), log.i(4), log.i(0))
    c = max(9, max(a, log.i(5)))
    assert (a, b, c) == (2, 0, 9)
    assert log.calls == ["i1", "i2", "i3", "i4", "i0", "i5"]


def test_store_and_membership_evaluation_order() -> None:
    log = OrderLog()
    d: dict[str, int] = {}
    d[log.s("k")] = log.i(1)
    log.lst()[log.i(2)] = log.i(7)
    assert log.calls == ["i1", "sk", "i7", "lst", "i2"]
    assert d == {"k": 1} and log.items == [0, 0, 7]
    log.calls.clear()
    assert log.s("q") in log.s("aqb") and log.s("z") not in log.s("y")
    assert log.calls == ["sq", "saqb", "sz", "sy"]


def test_float_floordiv_mod_and_center() -> None:
    assert 1.0 // 0.1 == 9.0 and divmod(1.0, 0.1)[0] == 9.0
    assert str(1e10 % -2.0) == "-0.0" and str(0.0 // -2.0) == "-0.0" and str(-0.0 % 3.0) == "0.0"
    assert -7.5 // 2.0 == -4.0 and -7.5 % 2.0 == 0.5 and 7.5 % -2.0 == -0.5
    assert "abc".center(4) == "abc " and "-0.10".center(12, ".") == "...-0.10...." and "ab".center(5, "*") == "**ab*"


class Named:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name


def make_named(name: str) -> Named:
    return Named(name + "!")


def words(s: str) -> tuple[str, str]:
    head, _, tail = s.partition(" ")
    return head, tail


def test_hoisted_subexpressions_of_temporaries() -> None:
    # Each shape hoists its operands into locals; an element read out of a temporary tuple (or a field read
    # through a temporary handle) must be held by value, not by a reference into the destroyed temporary.
    s = "ab cd"
    t = (s.partition(" ")[1], words(s)[1], len(s))
    assert t == (" ", "cd", 5)
    u = (make_named("x").name, words("p q")[0].upper())
    assert u == ("x!", "P")
    v = words("")[0] or make_named("y").name
    assert v == "y!"
    assert "a" < words("m z")[0] < make_named("n").name
    assert "{}-{}".format(words("k v")[1], make_named("w").name) == "v-w!"
    assert words("e f")[1] in words("f g")
    first, second = (words("1 2")[1], make_named("3").name)
    assert first + second == "23!"


def pair_text(t: tuple[int, int | None]) -> str:
    a, b = t
    return f"{a}:{b}"


class PairBox:
    pair: tuple[str, float | None]

    def __init__(self) -> None:
        self.pair = ("x", None)


class Stack[T]:
    items: list[T]

    def __init__(self) -> None:
        self.items = []

    def push(self, x: T) -> None:
        self.items.append(x)

    def peek(self) -> T | None:
        return self.items[-1] if self.items else None


def test_tuple_none_into_every_value_slot() -> None:
    # A None tuple element into a value-typed `X | None` slot through an argument, a field, list.append and a
    # dict store; a generic `T | None` ternary with a tuple T; sorting tuples that hold a nullable value.
    assert pair_text((1, None)) == "1:None" and pair_text((2, 3)) == "2:3"
    xs: list[tuple[int, int | None]] = []
    xs.append((3, None))
    xs.append((2, 5))
    assert xs[0][1] is None and sorted(xs) == [(2, 5), (3, None)]
    b = PairBox()
    assert b.pair[1] is None
    b.pair = ("y", None)
    assert b.pair == ("y", None) and ("y", None) == b.pair
    d: dict[str, tuple[int, int | None]] = {}
    d["b"] = (2, None)
    d["a"] = (1, 4)
    assert sorted(d.items()) == [("a", (1, 4)), ("b", (2, None))]
    s: Stack[tuple[str, int]] = Stack()
    assert s.peek() is None
    s.push(("a", 1))
    top = s.peek()
    assert top is not None and top[1] == 1
    zs: list[tuple[int, int | None]] = [(1, None), (2, 5)]
    assert zs == [(1, None), (2, 5)] and [(1, None)] == zs[:1] and zs[0][1] is None
    ns: list[int | None] = [None]
    assert ns == [None] and [None] == ns


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_tuple_none_into_every_value_slot, test_tuple_none_into_every_value_slot.__name__)
    registry.add_test_method(test_hoisted_subexpressions_of_temporaries, test_hoisted_subexpressions_of_temporaries.__name__)
    registry.add_test_method(test_float_floordiv_mod_and_center, test_float_floordiv_mod_and_center.__name__)
    registry.add_test_method(test_min_max_evaluate_each_argument_once, test_min_max_evaluate_each_argument_once.__name__)
    registry.add_test_method(test_store_and_membership_evaluation_order, test_store_and_membership_evaluation_order.__name__)
    registry.add_test_method(test_tuple_display_none_into_value_slot, test_tuple_display_none_into_value_slot.__name__)
    registry.add_test_method(test_raise_bare_class, test_raise_bare_class.__name__)
    registry.add_test_method(test_enum_identity, test_enum_identity.__name__)
    registry.add_test_method(test_int_pow_exact, test_int_pow_exact.__name__)
    registry.add_test_method(test_pow_mod, test_pow_mod.__name__)
    registry.add_test_method(test_int_base, test_int_base.__name__)
    registry.add_test_method(test_slice_assign_reversed_bounds, test_slice_assign_reversed_bounds.__name__)
