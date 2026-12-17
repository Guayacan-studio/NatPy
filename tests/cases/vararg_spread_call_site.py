# natpy-test: kind=case expect=run
# summary: call-site `*seq` unpacking of a runtime `list[T]`/`Sequence[T]`
#   value into a `*args` parameter -- `self.foo(*seq)`, `super().foo(*seq)`,
#   plain-function `f(*seq)`, mixed literal+spread args, multiple spreads,
#   and an empty spread. Regression coverage for a silent-wrong-data bug: a
#   call-site `*expr` spread of a non-literal sequence used to compile
#   without error but pass wrong/empty data at runtime (the vararg
#   parameter's own binding treated the whole `Starred` AST node as a single
#   collected element instead of spreading the sequence's contents).
# exercises: docs/03-semantics/functions-and-calls.md §8 (variadic
#   parameters, call-site argument binding), docs/04-compiler-internals/
#   known-gaps.md (call-site `*expr` spread of a vararg-typed local)

from __future__ import annotations
from test_registry import ITestRegistry


def sum_ints(*values: int) -> int:
    total: int = 0
    for v in values:
        total += v
    return total


def make_seq() -> list[int]:
    out: list[int] = []
    out.append(10)
    out.append(20)
    out.append(30)
    return out


# ---------------------------------------------------------------------------
# Plain free-function call: `f(*seq)`.
# ---------------------------------------------------------------------------


def test_vararg_spread_plain_function() -> None:
    seq: list[int] = make_seq()
    assert sum_ints(*seq) == 60


# ---------------------------------------------------------------------------
# `self.foo(*seq)`: a bound instance-method call.
# ---------------------------------------------------------------------------


class Accumulator:
    total: int

    def __init__(self) -> None:
        self.total = 0

    def add_all(self, *values: int) -> None:
        for v in values:
            self.total += v

    def add_seq(self, seq: list[int]) -> None:
        # not a workaround loop -- exercises the real `self.foo(*seq)` unpack.
        self.add_all(*seq)


def test_vararg_spread_self_method() -> None:
    seq: list[int] = make_seq()
    a: Accumulator = Accumulator()
    a.add_all(*seq)
    assert a.total == 60

    b: Accumulator = Accumulator()
    b.add_seq(seq)
    assert b.total == 60


# ---------------------------------------------------------------------------
# `super().foo(*seq)`: called from an ordinary (non-constructor) method --
# emit_call's dedicated `super().<method>(...)` codegen branch has no
# CallBindingPlan of its own (see its comment), so the spread machinery had
# to be taught to it separately from the general render_vararg_collection path.
# ---------------------------------------------------------------------------


class DerivedAccumulator(Accumulator):
    def add_all_via_super(self, seq: list[int]) -> None:
        super().add_all(*seq)


def test_vararg_spread_super_method() -> None:
    seq: list[int] = make_seq()
    d: DerivedAccumulator = DerivedAccumulator()
    d.add_all_via_super(seq)
    assert d.total == 60


# ---------------------------------------------------------------------------
# Mixed literal args + a spread in the same vararg region, multiple spreads,
# and an empty spread -- call-site argument binding still collects every
# entry in call-site order regardless of shape.
# ---------------------------------------------------------------------------


def test_vararg_spread_mixed_and_multiple() -> None:
    seq: list[int] = make_seq()

    assert sum_ints(1, *seq, 2) == 63
    assert sum_ints(*seq, *seq) == 120

    empty: list[int] = []
    assert sum_ints(*empty) == 0
    assert sum_ints(1, *empty, 2) == 3


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_vararg_spread_plain_function, test_vararg_spread_plain_function.__name__)
    registry.add_test_method(test_vararg_spread_self_method, test_vararg_spread_self_method.__name__)
    registry.add_test_method(test_vararg_spread_super_method, test_vararg_spread_super_method.__name__)
    registry.add_test_method(test_vararg_spread_mixed_and_multiple, test_vararg_spread_mixed_and_multiple.__name__)
