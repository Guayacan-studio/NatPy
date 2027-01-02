# natpy-test: kind=case expect=run
# summary: `+`, `-`, `*` and unary `-` on int locals whose values are known to stay within 64 bits, and on those whose are
#   not. A function named `plain_*` is emitted with C++'s own operators, one named `wraps_*` keeps the runtime's wrapping
#   ones (test_local_ints_e2e.py reads the text); what each returns is CPython's either way.
# exercises: 01-type-system/primitives.md §2.6, 04-compiler-internals/operator-ir.md §4
from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Final

from test_registry import ITestRegistry

MAX: Final = 9223372036854775807
MIN: Final = -9223372036854775807 - 1
LIMIT: Final[int] = 10**6 + 7
DEBUG: Final = True
counter: int = 5


class Gate:
    left: int

    def __init__(self) -> None:
        self.left = 0

    def __enter__(self) -> int:
        return 1

    def __exit__(self, kind: object, value: object, trace: object) -> None:
        self.left += 1


class Swallower:
    def __enter__(self) -> int:
        return 1

    def __exit__(self, kind: object, value: object, trace: object) -> bool:
        return True


def fail_if(b: bool) -> int:
    if b:
        raise ValueError("no")
    return 1


# ---- constants and what is computed from them ----

def plain_simple() -> int:
    a = 3
    b = 4
    c = a + (b + 7)
    d = c * 5
    return d - a


def plain_shapes(flag: bool, xs: list[int], s: str) -> list[int]:
    a: int = 10
    b = -a
    flagged = 1 if flag else 2
    size = len(xs)
    m = min(size, a) + 1
    w = max(a, b, flagged) + 1
    mod = 10**9 + 7
    bits = (1 << 20) - 1
    c = ord(s) + size
    a += flagged
    a -= 1
    a *= 3
    unary = -a
    t = flag + a
    return [a, b, m, w, mod * 2, bits + 1, c, unary, t, bits * mod, b - a]


def plain_unpacking() -> list[int]:
    a, b = 1, 2
    a, b = b, a + b
    (c, d), e = (a + 1, b + 1), 5
    x = y = 7
    [f, g] = [1, 2]
    return [a + b, c + d, e + 1, x + y, f + g]


def plain_walrus(xs: list[int]) -> int:
    if (n := len(xs)) > 2 and (k := n + 1) < 10:
        return k + n
    return (m := 4) + m


def plain_constants() -> int:
    top = LIMIT
    return top * 2 + LIMIT + (DEBUG + top)


def plain_bytes(data: bytes) -> int:
    h = 7
    for b in data:
        h = (h * 31 + b) % 1000003
    for i in range(len(data)):
        h = (h * 33 + data[i]) % 1000003
    return h


# ---- loops ----

def plain_while(n: int) -> int:
    i = 0
    while i < n:
        i += 1
    return i


def plain_while_down(n: int) -> int:
    steps = 20
    while n > 0:
        n -= 1
        steps = n + 1
    return steps


def plain_while_len(xs: list[int]) -> int:
    i = 0
    best = -1
    while i < len(xs):
        if xs[i] > 3:
            best = i
        i += 1
    return best + 1


def plain_two_ends(xs: list[int]) -> int:
    lo = 0
    hi = len(xs) - 1
    while lo < hi:
        lo += 1
        hi -= 1
    return lo


def plain_binary_search(xs: list[int], x: int) -> int:
    lo = 0
    hi = len(xs)
    while lo < hi:
        mid = (lo + hi) // 2
        if xs[mid] < x:
            lo = mid + 1
        else:
            hi = mid
    return lo


def plain_ranges() -> list[int]:
    out: list[int] = []
    for i in range(4):
        for j in range(i + 1, 6, 2):
            out.append(i * 10 + j)
    for k in range(5, 0, -2):
        out.append(k * k)
    last = 0
    for i in range(3):
        last = i + 1
    out.append(last + 1)
    return out


def plain_enumerate(xs: list[int], ys: dict[int, int]) -> list[int]:
    out = [i + 1 for i, _ in enumerate(xs)]
    for i, x in enumerate(xs):
        out.append(i * 2)
    for j, x in enumerate(xs, 3):
        out.append(j + 1)
    total = 0
    for j, _ in enumerate(ys):
        total = j + 1
    out.append(total)
    return out


def wraps_enumerate(xs: list[int], n: int) -> list[int]:
    return [i for i, _ in enumerate(xs, n)]


def items_up_to(n: int) -> Iterator[int]:
    for i in range(n):
        yield i


def wraps_enumerate_lazily(n: int) -> int:
    last = 0
    for i, _ in enumerate(items_up_to(n), 1):
        last = i + 1
    return last


def wraps_targets(pairs: list[tuple[tuple[int, int], int]]) -> list[int]:
    out = [0, 0]
    for (a, b), c in pairs:
        out[0] += a
        out.append(1)
    for [i, pair] in enumerate(pairs):
        out[1] = i + 1
    for out[0] in range(3):
        out.append(out[0])
    for () in [(), ()]:
        out.append(2)
    first, *rest = 5, 6, 7
    out[0], k = 8, 9
    try:
        p, q = [1, 2, 3]
        out.append(p)
    except ValueError:
        out.append(k + 1)
    late: int
    late = 4
    gone = 3
    del gone
    return out + [late + 1] + rest


def plain_late_branch() -> int:
    i = 0
    total = 0
    left = 20
    while i < 9:
        i += 1
        if i == 6:
            six = i * 2
            total = six + 1
        if left > 0:
            left -= 1
    return total + left + 1


def plain_state_machine(s: str) -> int:
    state = 0
    for ch in s:
        if ch == "a":
            state = 1
        elif ch == "b":
            state = 2
        else:
            state = state * 2 % 5
    return state + 1


def plain_forever(n: int) -> int:
    i = 0
    while True:
        if i >= 10:
            break
        if n > 3 and i == 7:
            i = i + 2
            continue
        i += 1
    else:
        i = 0
    return i + 1


def plain_loop_else(n: int) -> int:
    k = 1
    for i in range(n):
        if i == 3:
            k = 2
            break
    else:
        k = 9
    return k + 1


def wraps_sum(xs: list[int]) -> int:
    total = 0
    for x in xs:
        total += x
    return total


def wraps_triangle(n: int) -> int:
    t = 0
    for i in range(n):
        t += i
    return t


def wraps_chain(n: int) -> int:
    a = b = c = d = 0
    for _ in range(n):
        d = c + 0 * d
        c = b
        b = a
        a = a - 1 if n < 0 else a + 1
    return d


def wraps_nested(n: int) -> int:
    k = 1
    for _ in range(n):
        for _ in range(2):
            k *= 2
    return k


# ---- what comparisons say ----

def plain_guarded(n: int) -> int:
    if 0 <= n < 1000:
        return n * n + 1
    return 0


def plain_returned_early(n: int, m: int) -> int:
    if n < 0 or n > 1000:
        return -1
    if not m <= 500:
        return -2
    if m <= -500:
        return -3
    return n * m + n


def plain_asserted(n: int) -> int:
    assert n > 0 and n <= 50, "out of range"
    return n * 2


def plain_equal(n: int, m: int) -> int:
    if n == 7:
        return n + 1
    if n != m:
        return 0
    if 9 == m:
        return m + 1
    return 1


def plain_conditional(n: int) -> int:
    return n + 1 if n < 10 else n - 1


def plain_filtered(xs: list[int]) -> list[int]:
    return [x + 1 for x in xs if x < 100] + [x * y for x in xs if 0 < x < 9 for y in range(x)]


def plain_contradiction(n: int) -> int:
    a = 3
    if a > 5:
        return 1
    if a < 3:
        return 2
    if a == 4:
        return 3
    if n > MAX:
        return 4
    if MIN > n:
        return 5
    return a + 1


def wraps_unguarded(n: int, x: float, o: int | None) -> int:
    if n < x:
        return n + 1
    if o is not None and o < 5:
        return o + 1
    return 0


def wraps_reassigned(n: int) -> int:
    if n < (n := fail_if(False) * n):
        return 1
    if n != 4:
        return n + 1
    return 0


def wraps_only_below(n: int) -> int:
    if n < 10:
        return n - 1
    return 0


def plain_truth(n: int) -> int:
    zero = 0
    minus = -1
    k = 1
    if zero:
        k = MAX
    if not minus:
        k = MAX
    if minus:
        k += 1
    if (n > 3) is True:
        k += 1
    if k in (1, 2):
        k += 1
    while zero:
        k = MAX
    assert k
    return k + 1


def wraps_dropped(n: int) -> int:
    k = 1
    if isinstance(n, str):
        for i in range(n):
            k += i
        try:
            k = n if k < n else max(j for j in range(n))
        finally:
            k += n
    return k + 1


# ---- exceptions ----

def plain_try(b: bool) -> int:
    k = 1
    try:
        k = 2
        fail_if(b)
        k = 3
    except ValueError:
        k = k + 1
    else:
        k += 1
    finally:
        k = k + 1
    return k * 2


def plain_finally_jumps(n: int) -> int:
    k = 1
    for i in range(5):
        try:
            if i == n:
                k = 50
                break
            if i == 1:
                continue
        finally:
            k = k % 100 + 1
    return k + 1


def plain_nested_finally(n: int) -> int:
    k = 1
    while True:
        try:
            try:
                k = 2
                if n > 0:
                    break
                return k + 1
            finally:
                k = 3
        finally:
            k = k + 1
    return k + 1


def plain_with(b: bool) -> int:
    k = 1
    g = Gate()
    with g as one:
        k = 2
    with Swallower():
        k = 3
        fail_if(b)
        k = 4
    return k + 1


def plain_finally_closure() -> int:
    k = 1
    try:
        k = 2
    finally:
        k = k + max([max(i + j + k for j in range(2)) for i in range(3)]) % 7 + len([i for i in range(k)])
    return k + 1


def wraps_handler(n: int) -> int:
    k = 1
    try:
        k = n
        fail_if(True)
        k = 1
    except ValueError:
        return k + 1
    return 0


def wraps_after_finally(n: int) -> int:
    k = 1
    for i in range(3):
        try:
            if i == 1:
                break
        finally:
            k = n
    return k + 1


# ---- other scopes ----

def plain_closures() -> list[int]:
    a = 3
    f: Callable[[], int] = lambda: a + 1

    def g(n: int) -> int:
        b = a + 1
        if n < 5:
            return n + b
        return b

    g2: Callable[[], int] = lambda: max([a + i for i in range(3)])
    rows = [max(i * 2 + j for j in range(i)) for i in range(1, 4)]
    return [f(), g(2), g2(), rows[2], max(i * 2 for i in range(4)), max(i + j + a for i in range(3) for j in range(i))]


def plain_nested_captures() -> int:
    a = 3

    def outer() -> int:
        def inner() -> int:
            return a + 1
        return a + 2 if inner() == 4 else 0
    return a * 2 if outer() == 5 else 0


def plain_shadowed(xs: list[int]) -> int:
    i = 1
    ys = [i for i in xs]
    return i + len(ys)


def plain_generator() -> Iterator[int]:
    i = 0
    while i < 3:
        yield i * 2
        i += 1


def wraps_defaults(flag: bool) -> list[int]:
    a = 2

    def g(n: int = a + 1, *, m: int = 4) -> int:
        return a * 2 if n > m else a

    extra = {1: 2}
    d = {**extra, a: a + 1}
    return [g(), g(9), d[1], d[2]] + [b + 1 for b in range(3) if b > 5 for _ in range(b)]


def wraps_declared_outside() -> int:
    def g() -> int:
        global counter
        return counter + 1
    return g() * 1


def wraps_bools(a: bool, b: bool) -> int:
    return a + b


def wraps_closure_parameter(n: int) -> int:
    f: Callable[[int], int] = lambda a: a + 1
    g: Callable[[], int] = lambda: n + 1

    def h(n: int) -> int:
        return n + 1
    return f(1) + g() + h(2)


def wraps_shadowed(xs: list[int]) -> list[int]:
    x = 1
    return [x + 1 for x in xs] + [sum(x + y for y in range(2)) for x in xs] + [x]


def wraps_walrus_in_comprehension(xs: list[int]) -> int:
    last = 1
    ys = [(last := x) for x in xs]
    return last + 1 + len(ys)


def wraps_module_variable() -> int:
    return counter + 1


def wraps_global(n: int) -> int:
    global counter
    counter = n
    return counter + 1


def wraps_boxed(o: object) -> int:
    if isinstance(o, int):
        return o + 1
    return 0


def wraps_parameter(n: int) -> int:
    return -n


# ---- the order operands are evaluated in ----

def plain_order() -> list[int]:
    x = 1
    first = x + (x := 5)
    d = {x: (x := 2), x + 1: x}
    return [first, x + 1, d[5], d[3]]


def wraps_order(n: int) -> list[int]:
    x = n
    return [x + (x := 1), x]


# ---- at the limits ----

def plain_limits() -> list[int]:
    a = MAX - 1
    b = MIN + 1
    return [a + 1, b - 1, -a, -(b), 4611686018427387903 * 2 + 1]


def wraps_limits(n: int) -> list[int]:
    a = MAX
    b = MIN
    c = 0
    if n < MIN + 1:
        c = 1
    return [(a + c) - c, b + c, (b + 1) * 1, a - c - 0 * b]


def plain_match(n: int, p: tuple[int, int]) -> int:
    match n:
        case 1 | 2:
            k = 5
        case 3:
            k = 6
        case _:
            k = 7
    match p:
        case (0, y) if y < 10:
            return y + k
        case _:
            return k + 1


LAMBDA_DEFAULT: list[int] = [i * 3 for i in range(3)]


def plain_default(xs: list[int] = [i + 1 for i in range(3)]) -> int:
    return len(xs) + 1


def frozen_guard(d: list[int], k: int, rows: int) -> int:
    best = 0
    for i in range(3):
        if k < 100 and k >= 0:
            for j in range(k * 2):
                if i + j < len(d):
                    best = max(best, d[i + j])
    return best


def test_values() -> None:
    assert plain_simple() == 67
    assert plain_shapes(True, [1, 2], "a") == [
        30, -10, 3, 11, 2000000014, 1048576, 99, -30, 31, 1048575 * 1000000007, -40]
    assert plain_unpacking() == [5, 7, 6, 14, 3]
    assert plain_walrus([1, 2, 3]) == 7 and plain_walrus([]) == 8
    assert plain_constants() == 4 * 1000007 + 1
    assert plain_bytes(b"hello \xff") == plain_bytes(b"hello \xff") and plain_bytes(b"") == 7


def test_loops() -> None:
    assert plain_while(5) == 5 and plain_while(-1) == 0
    assert plain_while_down(4) == 1 and plain_while_down(-4) == 20
    assert plain_while_len([1, 5, 2]) == 2 and plain_while_len([]) == 0
    assert plain_two_ends([1, 2, 3, 4]) == 2
    assert plain_binary_search([1, 3, 5, 7], 5) == 2 and plain_binary_search([], 1) == 0
    assert plain_ranges() == [1, 3, 5, 12, 14, 23, 25, 34, 25, 9, 1, 4]
    assert plain_enumerate([7, 8], {1: 1}) == [1, 2, 0, 2, 4, 5, 1]
    assert wraps_targets([((1, 2), 3)]) == [8, 1, 1, 0, 1, 2, 2, 2, 10, 5, 6, 7]
    assert plain_late_branch() == 25
    assert wraps_enumerate([7, 8], MAX - 1) == [MAX - 1, MAX] and wraps_enumerate_lazily(3) == 4
    assert [plain_state_machine(s) for s in ("", "a", "ab", "bxx")] == [1, 2, 3, 4]
    assert plain_forever(1) == 11 and plain_forever(4) == 11
    assert plain_loop_else(2) == 10 and plain_loop_else(9) == 3
    assert wraps_sum([1, 2, 3]) == 6
    assert wraps_triangle(5) == 10
    assert wraps_chain(6) == 3
    assert wraps_nested(3) == 64


def test_comparisons() -> None:
    assert plain_guarded(9) == 82 and plain_guarded(-9) == 0 and plain_guarded(1000) == 0
    assert [plain_returned_early(n, m) for n, m in ((1, 2), (-1, 2), (1001, 2), (1, 501), (1, -500))] == [3, -1, -1, -2, -3]
    assert plain_asserted(50) == 100
    try:
        plain_asserted(51)
        raise RuntimeError("no assertion")
    except AssertionError as e:
        assert str(e) == "out of range"
    assert [plain_equal(n, m) for n, m in ((7, 1), (1, 2), (9, 9), (3, 3))] == [8, 0, 10, 1]
    assert plain_conditional(MIN) == MIN + 1 and plain_conditional(MAX) == MAX - 1
    assert plain_filtered([1, 2, MAX]) == [2, 3, 0, 0, 2]
    assert plain_contradiction(1) == 4
    assert plain_truth(4) == 4 and plain_truth(1) == 4
    assert wraps_dropped(3) == 2
    assert wraps_unguarded(1, 2.0, None) == 2 and wraps_unguarded(1, 0.0, 3) == 4 and wraps_unguarded(1, 0.0, None) == 0
    assert wraps_reassigned(3) == 4 and wraps_reassigned(4) == 0
    assert wraps_only_below(3) == 2 and wraps_only_below(10) == 0


def test_exceptions() -> None:
    assert plain_try(True) == 8 and plain_try(False) == 10
    assert plain_finally_jumps(3) == 52 and plain_finally_jumps(9) == 7
    assert plain_nested_finally(1) == 5 and plain_nested_finally(0) == 3
    assert plain_with(True) == 4 and plain_with(False) == 5
    assert plain_finally_closure() == 10
    assert wraps_handler(8) == 9
    assert wraps_after_finally(4) == 5


def test_scopes() -> None:
    assert plain_closures() == [4, 6, 5, 8, 6, 6]
    assert plain_nested_captures() == 6
    assert plain_shadowed([4, 5]) == 3
    assert list(plain_generator()) == [0, 2, 4]
    assert wraps_defaults(True) == [2, 4, 2, 3]
    assert wraps_declared_outside() == counter + 1
    assert wraps_bools(True, True) == 2
    assert wraps_closure_parameter(5) == 11
    assert wraps_shadowed([4]) == [5, 9, 1]
    assert wraps_walrus_in_comprehension([6]) == 8
    assert wraps_module_variable() == 6
    assert wraps_global(9) == 10
    counter_back = wraps_global(5)
    assert counter_back == 6
    assert wraps_boxed(4) == 5 and wraps_boxed("x") == 0
    assert wraps_parameter(3) == -3
    assert LAMBDA_DEFAULT == [0, 3, 6] and plain_default() == 4


def test_order_and_limits() -> None:
    assert plain_order() == [6, 3, 2, 2]
    assert wraps_order(4) == [5, 1]
    assert plain_limits() == [MAX, MIN, -MAX + 1, MAX, MAX]
    assert wraps_limits(4) == [MAX, MIN, MIN + 1, MAX]
    assert [plain_match(n, (0, n)) for n in (1, 3, 9, 10)] == [6, 9, 16, 8]
    assert frozen_guard([1, 9, 4], 2, 1) == 9 and frozen_guard([1], MAX, 1) == 0 and frozen_guard([1], -4, 1) == 0


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_values, test_values.__name__)
    registry.add_test_method(test_loops, test_loops.__name__)
    registry.add_test_method(test_comparisons, test_comparisons.__name__)
    registry.add_test_method(test_exceptions, test_exceptions.__name__)
    registry.add_test_method(test_scopes, test_scopes.__name__)
    registry.add_test_method(test_order_and_limits, test_order_and_limits.__name__)
