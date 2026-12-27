# natpy-test: kind=case expect=run
# summary: where a local is declared: walruses in the arm of a conditional that never runs, jumps out of a try with a
#   finally, loops with else, a nested def of a global, unpacking and augmented targets
# exercises: 03-semantics/control-flow.md
from __future__ import annotations

from collections.abc import Callable

from test_registry import ITestRegistry


def show(*xs: object | None) -> str:
    return " ".join([str(x) for x in xs])


HOOK: Callable[[int], int] = lambda n: n


def rebind(k: int) -> int:
    global HOOK

    def HOOK(n: int) -> int:
        return n * k

    return HOOK(2)


class First:
    pass


class Second(First):
    n: int = 5


def dead_first(x: int) -> int:
    r = (y := 1) if isinstance(x, str) else (y := x + 1)
    return r + y


def dead_second(x: int) -> int:
    r = (y := x + 2) if isinstance(x, int) else (y := 7)
    return r + y


def dead_only(x: int) -> str:
    r = 3
    for i in range(2):
        r += (y := 1) if isinstance(x, str) else 0
    y = "later"
    return y + str(r)


def dead_alone(x: int) -> int:
    r = 3 if isinstance(x, int) else (zz := 4)
    return r


def dead_statement(x: int) -> int:
    if isinstance(x, str):
        q = 1
    else:
        q = 2
    while isinstance(x, str):
        w = 3
    return q


def jumps(xs: list[int]) -> str:
    out: list[str] = []
    for x in xs:
        v = "none"
        try:
            if x == 1:
                v = "one"
                continue
            if x == 2:
                v = "two"
                break
            v = str(x)
            if x == 9:
                return "|".join(out) + v
        except ValueError:
            v = "err"
        else:
            w = v + "!"
            out.append(w)
        finally:
            out.append(v if x > 0 else "neg")
    else:
        v = "end"
        out.append(v)
    while len(out) < 9:
        n = len(out)
        if n % 2 == 0:
            m = n
        else:
            m = -n
            out.append(str(m))
            continue
        out.append("e" + str(m))
    return "|".join(out)


def closures(k: int) -> int:
    base = k

    def add(a: int, b: int = base * 2, *, c: int = base) -> int:
        t = a + b + c
        return t

    sub: Callable[[int], int] = lambda a: a - base
    base2 = add(1)
    if base2 > 1000:
        return 0
    del base2
    base2 = 4
    return add(1) + sub(3) + add(1, 2, c=3) + base2


def handlers(xs: list[int]) -> list[str]:
    seen: list[str] = []
    for x in xs:
        label = "a"
        try:
            if x == 0:
                raise KeyError("k") from ValueError("v")
            label = "b"
            _ = 10 // (x - 1)
        except KeyError as e:
            seen.append(label + type(e).__name__)
        except ZeroDivisionError:
            seen.append(label + "z")
        finally:
            seen.append(label)
    return seen


def targets(ps: list[tuple[int, tuple[str, int]]]) -> str:
    total = 0
    d: dict[int, int] = {}
    x: int
    for x, (name, (total)) in ps:
        d[x] = total
        d[x] += len(name)
        a, *rest = [x, total, 3]
        [b, c] = (a, len(rest))
        total += b + c
    last = -1
    assert total > 0, f"{(msg := 'no')}"
    return f"{total} {sorted(d.items())} {[z for z in range(3) if (last := z) > 0]} {last}"


def test_locals_() -> None:
    assert show(dead_first(3), dead_second(3), dead_only(3), dead_alone(1), dead_statement(4)) == ("8 10 later3 3 2")
    assert show(jumps([3, 1, 4, 2, 5]), jumps([3]), jumps([9])) == (
        "3!|3|one|4!|4|two|e6|-7|e8 3!|3|end|-3|e4|-5|e6|-7|e8 9"
    )
    assert show(rebind(5), HOOK(3), closures(5), handlers([0, 1, 2]), targets([(1, ("ab", 2)), (3, ("c", 4))])) == (
        "10 15 24 ['aKeyError', 'a', 'bz', 'b', 'b'] 9 [(1, 4), (3, 5)] [1, 2] 2"
    )


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_locals_, test_locals_.__name__)
