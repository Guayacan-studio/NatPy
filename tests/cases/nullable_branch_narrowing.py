# natpy-test: kind=case expect=run
# summary: `is None` narrowing in a ternary's else arm and in the `else:` of a non-exiting
#   `if x is None:` (value-type optional and reference), and `None` bound into generic/variadic
#   nullable slots (`list[int | None].append(None)`, `*args: int | None`, `**kwargs: int | None`,
#   `dict[str, int | None]` item assignment), and a ternary whose narrowed arm is non-nullable while
#   the other arm is a `T | None` of the same type (`a if a is not None else b` stays nullable).
from __future__ import annotations
from test_registry import ITestRegistry


class Box:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v


def twice(x: int) -> int:
    return x * 2


def val(b: Box) -> int:
    return b.v


def flow(n: int | None, b: Box | None) -> str:
    a: int = -1 if n is None else twice(n) + n
    c: int = 0 if b is None else val(b) + b.v
    out: str = str(a) + "," + str(c)
    if n is None:
        out = out + ",none"
    else:
        out = out + "," + str(twice(n) + n)
    if b is None:
        out = out + ",nobox"
    else:
        out = out + "," + str(val(b))
    return out


def show(*args: int | None) -> str:
    out: str = ""
    for a in args:
        out = out + ("-" if a is None else str(a)) + ","
    return out


def count_kw(**kwargs: int | None) -> int:
    n: int = 0
    for k in kwargs:
        if kwargs[k] is None:
            n += 1
    return n


def test_branch_narrowing() -> None:
    assert flow(3, Box(4)) == "9,8,9,4"
    assert flow(None, None) == "-1,0,none,nobox"


def test_none_into_nullable_slots() -> None:
    ys: list[int | None] = []
    ys.append(3)
    ys.append(None)
    ns: list[Box | None] = []
    ns.append(None)
    d: dict[str, int | None] = {}
    d["a"] = None
    assert len(ys) == 2 and ys[1] is None and ns[0] is None and d["a"] is None
    assert show(1, None, 4) == "1,-,4,"
    assert count_kw(a=None, b=2, c=None) == 2


class _Fallback:
    default: float | None

    def __init__(self) -> None:
        self.default = None

    def pick(self, given: float | None) -> str:
        chosen = given if given is not None else self.default
        return "none" if chosen is None else str(chosen)


def _first_of(a: int | None, b: int | None) -> int | None:
    return a if a is not None else b


def test_ternary_keeps_other_arm_nullable() -> None:
    assert _Fallback().pick(None) == "none"
    assert _Fallback().pick(2.5) == "2.5"
    assert _first_of(None, None) is None
    assert _first_of(None, 4) == 4
    assert _first_of(1, None) == 1


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_ternary_keeps_other_arm_nullable, test_ternary_keeps_other_arm_nullable.__name__)
    registry.add_test_method(test_branch_narrowing, test_branch_narrowing.__name__)
    registry.add_test_method(test_none_into_nullable_slots, test_none_into_nullable_slots.__name__)
