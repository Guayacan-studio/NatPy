# natpy-test: kind=case expect=run
# summary: refcount-elision Phase 3e, function-frozen lists -- a list local bound once, at the top of the function,
#   to a fresh list (a display, a comprehension, `[x] * n`, `list(...)`) that the function only indexes, stores
#   plain data into element by element (`L[k] = v`, `L[k] op= v`), measures with `len` or iterates has its storage
#   and length read once, right after the binding, for the rest of the function. Negative indexes still wrap,
#   out-of-range ones still raise CPython's IndexError (reads and stores), an augmented store evaluates its key once,
#   and every shape that could change the list or let someone else reach it -- a call or method call that receives
#   it, an append, an alias, a return, a closure, a slice, `del`, a second binding -- keeps the ordinary lowering.
#   Freshness is what the checker resolved, not the shape: `[0] * r` whose `r.__rmul__` hands back a list someone
#   else holds is not a fresh list.
# exercises: refcount-elision.md, collections.md

from __future__ import annotations
from test_registry import ITestRegistry

_trace: list[str] = []


def _key(i: int) -> int:
    _trace.append(f"key{i}")
    return i


def rotate_and_count(n: int) -> tuple[int, int]:
    perm = list(range(n))
    count = [0] * n
    total = 0
    for step in range(n):
        first = perm[0]
        i = 0
        while i < n - 1:
            perm[i] = perm[i + 1]
            i += 1
        perm[n - 1] = first
        count[first] += step
        total += perm[-1] * count[-1]
    return total, len(perm) + sum_items(count)


def sum_items(xs: list[int]) -> int:
    s = 0
    for x in xs:
        s += x
    return s


def wraps_and_raises() -> list[str]:
    out: list[str] = []
    xs = [10, 20, 30]
    out.append(str(xs[-1] + xs[-3]))
    xs[-2] = 7
    out.append(str(xs[1]))
    try:
        out.append(str(xs[3]))
    except IndexError as e:
        out.append(str(e))
    try:
        xs[-4] = 0
    except IndexError as e:
        out.append(str(e))
    out.append(str(len(xs)))
    return out


def aug_key_once() -> int:
    xs = [1, 2, 3]
    xs[_key(1)] += 10
    xs[_key(-1)] *= 2
    return xs[1] + xs[2]


def iterates() -> float:
    fs = [0.5 * k for k in range(4)]
    acc = 0.0
    for f in fs:
        acc += f
    fs[0] = acc
    return fs[0] + len(fs)


# ---- negative: the list may change or escape ----

def _grow(xs: list[int]) -> None:
    xs.append(99)


def passed_to_call() -> int:
    xs = [1, 2]
    _grow(xs)
    return xs[2] + len(xs)


def appended() -> int:
    xs = [1, 2]
    xs.append(3)
    return xs[2]


def aliased() -> int:
    xs = [1, 2]
    ys = xs
    ys.append(5)
    return xs[2]


def returned() -> list[int]:
    xs = [4, 5]
    xs[0] = 6
    return xs


def captured() -> int:
    xs = [1, 2]

    def push() -> None:
        xs.append(3)

    push()
    return xs[2]


def sliced() -> int:
    xs = [1, 2, 3]
    ys = xs[1:]
    return ys[0] + xs[0]


def deleted() -> int:
    xs = [1, 2, 3]
    del xs[0]
    return xs[0]


def rebound(flag: bool) -> int:
    xs = [1, 2]
    if flag:
        xs = [7, 8, 9]
    return xs[-1]


_SHARED_REP: list[int] = [1, 2, 3]


class _Rep:
    def __rmul__(self, other: list[int]) -> list[int]:
        return _SHARED_REP


def _grow_shared() -> None:
    for k in range(1000):
        _SHARED_REP.append(k)


def rmul_returns_shared() -> int:
    # `[0] * r` runs `r.__rmul__` (list's own `__mul__` takes an int): the list it returns is shared and grows.
    xs = [0] * _Rep()
    _grow_shared()
    xs[0] = 99
    return xs[1] + xs[500]


def test_positive() -> None:
    assert rotate_and_count(5) == (16, 15)
    assert wraps_and_raises() == ["40", "7", "list index out of range", "list assignment index out of range", "3"]
    _trace.clear()
    assert aug_key_once() == 18
    assert _trace == ["key1", "key-1"]
    assert iterates() == 7.0


def test_negative() -> None:
    assert passed_to_call() == 102
    assert appended() == 3
    assert aliased() == 5
    assert returned() == [6, 5]
    assert captured() == 3
    assert sliced() == 3
    assert deleted() == 2
    assert rebound(True) == 9 and rebound(False) == 2
    assert rmul_returns_shared() == 499
    assert _SHARED_REP[0] == 99 and len(_SHARED_REP) == 1003


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_positive, test_positive.__name__)
    registry.add_test_method(test_negative, test_negative.__name__)
