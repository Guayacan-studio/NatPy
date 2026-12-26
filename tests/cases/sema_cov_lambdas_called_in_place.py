# natpy-test: kind=case expect=run
# summary: a lambda called where it stands takes the types of its arguments, keywords and literal defaults, as one bound to a name or returned by another does
# exercises: 03-semantics/control-flow.md, 03-semantics/functions-and-calls.md
from __future__ import annotations

from typing import Callable

from test_registry import ITestRegistry

order: list[int] = []


def noted(n: int) -> int:
    order.append(n)
    return n


class Scale:
    by: int

    def __init__(self) -> None:
        self.by = (lambda q: q * 2)(4)

    def of(self, d: dict[str, int]) -> int:
        return (lambda k: d[k] * self.by)("a")

    def own(self) -> int:
        return (lambda s, t: s.by + t)(t=2, s=self)


AT_MODULE: list[int] = (lambda s: [s, 1])(3)


def types(n: int, x: float, a: Scale | None) -> str:
    text = f"{(lambda s: s or 1)(n)} {(lambda s: s ** 2)(n)} {(lambda s: s ** 2)(x)} {(lambda s: s / 2)(n)}"
    return text + f" {(lambda s: s.by if s is not None else -1)(a)}"


def test_displays_and_iterables() -> None:
    assert (lambda xs: [x * 2 for x in xs])([1, 2]) == [2, 4]
    assert (lambda s: len(s))([]) == 0
    assert (lambda d: d["a"])({"a": 3}) == 3 and (lambda s: s.upper())("a") == "A"
    assert (lambda s: sum(s))(x for x in [1, 2]) == 3 and (lambda s: list(s))(range(2)) == [0, 1]
    assert (lambda f: f(1))(noted) == 1
    assert (lambda ys: sorted(ys, key=lambda y: -y))([3, 1, 2]) == [3, 2, 1]
    assert [(lambda i: i * i)(i) for i in [1, 2, 3]] == [1, 4, 9]


def test_keywords_and_defaults() -> None:
    order.clear()
    assert (lambda s, t, u: s - t + u)(noted(9), u=noted(2), t=noted(5)) == 6
    assert order == [9, 2, 5]
    assert (lambda s, t, k=-1: s - t + k)(t=noted(1), s=noted(3)) == 1 and order[3:] == [1, 3]
    assert (lambda s, k=2: s * k)(3) == 6 and (lambda s, k=2: s * k)(3, k=4) == 12
    assert (lambda s, /, *, k=2: s * k)(3) == 6 and (lambda *, k: k)(k=7) == 7
    assert (lambda n=None: 0 if n is None else 1)() == 0
    minus = lambda s, t: s - t
    assert minus(t=1, s=5) == 4 and minus(5, t=2) == 3


def test_none_arguments() -> None:
    assert (lambda s: s if s is not None else 0)(None) == 0 and (lambda s: s or 3)(None) == 3
    is_none = lambda s: s is None
    assert is_none(None) and not is_none(3) and not is_none("a")


def test_nested_and_returned() -> None:
    assert (lambda s: (lambda t: t.upper())(s))("q") == "Q" and (lambda s: (lambda: s)())(3) == 3
    assert (lambda s: lambda t: t + s)(1)(2) == 3
    assert (lambda s: lambda t: lambda u: s + t * u)(1)(2)(3) == 7
    assert (lambda a: lambda b, c: a + b - c)(1)(c=2, b=9) == 8
    held = (lambda s: lambda t: t * s)(3)
    assert held(2) == 6
    typed: Callable[[int], int] = (lambda s: lambda t: t * s)(3)
    assert typed(5) == 15


def test_types_of_the_arguments() -> None:
    assert types(0, 1.5, None) == "1 0 2.25 0.0 -1"
    assert types(3, 2.5, Scale()) == "3 9 6.25 1.5 8"
    assert AT_MODULE == [3, 1]
    assert Scale().of({"a": 2}) == 16 and Scale().own() == 10


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_types_of_the_arguments, test_types_of_the_arguments.__name__)
    registry.add_test_method(test_displays_and_iterables, test_displays_and_iterables.__name__)
    registry.add_test_method(test_keywords_and_defaults, test_keywords_and_defaults.__name__)
    registry.add_test_method(test_none_arguments, test_none_arguments.__name__)
    registry.add_test_method(test_nested_and_returned, test_nested_and_returned.__name__)
