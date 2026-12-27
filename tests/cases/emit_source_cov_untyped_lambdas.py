# natpy-test: kind=case expect=run
# summary: lambdas whose parameters nothing gives a type: ones no call reaches, over every shape whose lowering asks
#   for a type, and ones called where they are written, whose truth, class, items and members only C++ finds
# exercises: 03-semantics/functions-and-calls.md, 03-semantics/dunder-methods.md
from __future__ import annotations

from test_registry import ITestRegistry


class C:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __matmul__(self, o: C) -> int:
        return self.n * o.n


def never_run(q: list[int]) -> int:
    f0 = lambda s: [c for c in s]
    f1 = lambda s: {c: c for c in s if c}
    f2 = lambda s: {c for c in s}
    f3 = lambda s: set(s)
    f4 = lambda s: sum(x for x in s)
    f5 = lambda s: any(x for x in s)
    f6 = lambda s: tuple(x for x in s)
    f7 = lambda s: dict((x, 1) for x in s)
    f8 = lambda s: divmod(s, 2)
    f10 = lambda s: s is q
    f11 = lambda s: s @ s
    f12 = lambda s: 1 in s
    f13 = lambda s: s.strip(1)
    f14 = lambda s: list(s)
    f15 = lambda s: s[1:2]
    f16 = lambda s: s in (1, 2)
    f17 = lambda s: (1, 2) in s
    f18 = lambda s: s[(1, 2)]
    f19 = lambda s: s is None
    return len(q)


def run_untyped() -> list[object]:
    return [(lambda s: not s)([]), (lambda s: 1 if s else 2)(""), (lambda s: str(type(s)))(3), (lambda s: s[0])([4]), (lambda s: s.count(1))([1, 1]),
            (lambda s: (x := s) + x)(2), (lambda s: (s, s))(1), (lambda s: s < 4)(3), (lambda s: s.n)(C(5)), (lambda s: s or s)(0) == 0]


def test_untyped_lambdas() -> None:
    assert never_run([1]) == 1
    assert str(run_untyped()) == '[True, 2, "<class \'int\'>", 4, 2, 4, (1, 1), True, 5, True]'
    assert C(2) @ C(3) == 6


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_untyped_lambdas, test_untyped_lambdas.__name__)
