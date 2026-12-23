# natpy-test: kind=case expect=run
# summary: orderings no class defines, objects ordered by what they hold, paths, int-or-float values computed with,
#   variadic parameters of several types
# exercises: 03-semantics/operators-dunders.md, 02-runtime-library/tuple.md, 01-type-system/unions.md
from __future__ import annotations

from pathlib import Path

from test_registry import ITestRegistry


class Plain:
    n: int = 0


class Ranked:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __lt__(self, o: Ranked) -> bool:
        return self.n < o.n


def plain_less(a: Plain, b: Plain) -> bool:
    return a < b


def ranked_le(a: Ranked, b: Ranked) -> bool:
    return a <= b


def test_orderings_nobody_defines() -> None:
    seen: list[str] = []
    for k in range(3):
        try:
            if k == 0:
                plain_less(Plain(), Plain())
            elif k == 1:
                ranked_le(Ranked(1), Ranked(2))
            else:
                sorted([Plain(), Plain()])
        except TypeError as e:
            seen.append(str(e))
    assert seen == [
        "'<' not supported between instances of 'Plain' and 'Plain'",
        "'<=' not supported between instances of 'Ranked' and 'Ranked'",
        "'<' not supported between instances of 'Plain' and 'Plain'",
    ]
    assert Ranked(1) < Ranked(2) and not Ranked(1) > Ranked(2) and sorted([Ranked(3), Ranked(1)])[0].n == 1


def test_objects_and_paths() -> None:
    xs: list[object] = [3, 1.5, True]
    ys: list[object] = ["b", "a"]
    assert sorted(xs) == [True, 1.5, 3] and sorted(ys) == ["a", "b"]
    ps = [Path("b"), Path("a.b"), Path("a/c")]
    assert [p.as_posix() for p in sorted(ps)] == ["a/c", "a.b", "b"] and Path("a") <= Path("a") and Path("b") > Path("a")


def computed(size: float, n: float | None, k: int) -> float:
    return max(size or 1, 0.5) + round(n or 0, 1) + abs(n or 2) + (size if size > 1 else k)


def test_int_or_float_in_arithmetic() -> None:
    size = 0.0
    assert computed(0.0, None, 3) == 6.0 and computed(2.0, 1.26, 1) == 6.56
    assert (size or 1) > 0.5 and 3 > (size or 2) and (size or 1) == 1
    y: float = size or 1
    assert y * 2 == 2.0 and repr(size or 1) == "1"


def show(*xs: int | str, **kw: int | None) -> str:
    n = 0
    for x in xs:
        if isinstance(x, int):
            n += x
    return ",".join(str(x) for x in xs) + f"/{n}/{sorted(kw)}/{kw.get('a')}"


def test_variadic_union() -> None:
    assert show(1, 2) == "1,2/3/[]/None" and show("a", 3, "b") == "a,3,b/3/[]/None" and show(a=1, b=None) == "/0/['a', 'b']/1"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_orderings_nobody_defines, test_orderings_nobody_defines.__name__)
    registry.add_test_method(test_objects_and_paths, test_objects_and_paths.__name__)
    registry.add_test_method(test_int_or_float_in_arithmetic, test_int_or_float_in_arithmetic.__name__)
    registry.add_test_method(test_variadic_union, test_variadic_union.__name__)
