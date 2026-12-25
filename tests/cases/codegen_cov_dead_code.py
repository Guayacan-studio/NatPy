# natpy-test: kind=case expect=run
# summary: statements that can never run, after a `return`, a `raise`, a `break`, a `continue`, a loop without end, or an
#   `if` or `try` whose every arm leaves: they compile, whatever they read, and change nothing. A `yield` among them
#   still makes its function a generator
# exercises: 04-compiler-internals/noexcept-inference.md, 03-semantics/control-flow.md
from __future__ import annotations

from collections.abc import Iterator

from test_registry import ITestRegistry


log: list[str] = []


class N:
    v: int
    next: N | None

    def __init__(self, v: int) -> None:
        self.v = v
        self.next = None
        return
        self.v = 9


def dead_after_return(n: N) -> int:
    return n.v
    m = n
    while m.v > 0:
        m = N(m.v)
        print(m.v)
    return m.v


def dead_after_loop(n: N) -> int:
    while True:
        k = n
        if k.v > 0:
            return k.v
    j = n
    for i in range(3):
        print(j.v)
    return j.v


def dead_after_raise(n: N, xs: list[N]) -> int:
    try:
        raise ValueError("x")
        n = xs[0]
    except ValueError:
        return n.v
        q = xs[0]
        return q.v
    finally:
        log.append("finally")


def dead_break(xs: list[N]) -> int:
    t = 0
    for x in xs:
        t += x.v
        continue
        y = x
        t += y.v
    for x in xs:
        break
        t += x.v
    else:
        t += 1
    return t


def dead_if(n: N) -> int:
    if n.v > 0:
        return 1
    else:
        return 2
    z = n
    return z.v
def dead_try(n: N) -> int:
    try:
        return n.v
    except ValueError:
        raise
    z = n
    return z.v


def dead_after_else(xs: list[N]) -> int:
    try:
        k = xs[0].v
    except IndexError:
        return -1
    else:
        return k
    y = xs[1]
    return y.v


def empty(n: N) -> Iterator[N]:
    return
    yield n


def test_dead_code() -> None:
    n = N(4)
    assert dead_after_return(n) == 4 and dead_after_loop(n) == 4 and dead_if(n) == 1
    assert dead_after_raise(n, [n]) == 4 and log == ["finally"]
    assert dead_break([n, n]) == 8 and dead_try(n) == 4
    assert dead_after_else([n]) == 4 and dead_after_else([]) == -1
    assert list(empty(n)) == []


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_dead_code, test_dead_code.__name__)
