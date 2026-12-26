# natpy-test: kind=case expect=run
# summary: what stops the ownership pass from holding on to a list's storage, a dict's slots or an element it does not
#   own: aliases, bodies that change what the loop reads, values that release an observable object, names bound again,
#   indices outside a list. Each function would give another result, or read freed memory, without the rule it is named
#   after
# exercises: 04-compiler-internals/refcount-elision.md
from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from enum import Enum, IntEnum
from typing import Final, final

from natpy import value_type
from test_registry import ITestRegistry

FIVE: Final = 5
count_of_module: int = 5


class Box:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


pair_of_module: tuple[Box, Box] = (Box(70), Box(80))
box_of_module: Box = Box(0)


@final
class Leaf:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


leaf_of_module: Leaf = Leaf(0)


class Wide(Box):
    extra: int

    def __init__(self, n: int) -> None:
        super().__init__(n)
        self.extra = n * 2


class Color(Enum):
    RED = 1
    BLUE = 2


class Slot(IntEnum):
    ZERO = 0
    ONE = 1


@value_type
@dataclass
class Point:
    x: int
    y: int


@value_type
@dataclass
class One:
    x: int


def raised(call: Callable[[], object]) -> str:
    try:
        call()
    except IndexError:
        return "IndexError"
    return ""


# ---- the scan of a loop's body ------------------------------------------------------------------


@final
class Loud:
    """Clears the list the loop reads when one of its objects goes away."""
    log: list[int]

    def __init__(self, log: list[int]) -> None:
        self.log = log

    def __del__(self) -> None:
        self.log.append(1)


class Noisy:
    log: list[int]

    def __init__(self, log: list[int]) -> None:
        self.log = log

    def __del__(self) -> None:
        self.log.append(1)


class Middle(Noisy):
    pass


@final
class Last(Middle):
    pass


@final
class Cell[T]:
    value: T

    def __init__(self, value: T) -> None:
        self.value = value


class Evil:
    log: list[int]

    def __init__(self, log: list[int]) -> None:
        self.log = log

    def __radd__(self, other: int) -> int:
        if len(self.log) < 8:
            self.log.append(other)
        return other + 1


def grandparent_del(xs: list[int], spare: list[Last]) -> int:
    """`Last` inherits its `__del__` from its base's base: dropping one grows the list being read."""
    t = 0
    held = Last(xs)
    for x in xs:
        t += x
        held = spare[0]
    return t + len(held.log)


def reflected_operator(xs: list[int]) -> tuple[int, int, int]:
    evil = Evil(xs)
    d = {"a": 0}
    t = 0
    for x in xs:
        t += evil
    for x in xs:
        d["a"] += evil
    return t, d["a"], len(xs)


def in_place_field(box: Holder, xs: list[int]) -> int:
    """`h.items *= 2` grows the list the loop reads, through another name."""
    t = 0
    for x in xs:
        t += x
        if len(xs) < 8:
            box.items *= 2
    return t


def in_place_value(d: dict[str, list[int]], xs: list[int]) -> int:
    t = 0
    for x in xs:
        t += x
        if len(xs) < 8:
            d["a"] += [x]
    return t


class Holder:
    items: list[int]
    anything: object
    leaf: Leaf
    box: Box
    wide: Wide

    def __init__(self, items: list[int]) -> None:
        self.items = items
        self.anything = 1
        self.leaf = Leaf(1)
        self.box = Box(1)
        self.wide = Wide(2)


def object_field(h: Holder, xs: list[int]) -> object:
    for x in xs:
        if isinstance(h.anything, int):
            h.anything += x
    return h.anything


def object_local(xs: list[int]) -> object:
    o: object = "none"
    for x in xs:
        o = x
    return o


def rebinds_the_source(xs: list[int], rows: list[list[int]]) -> int:
    """The loop keeps reading the list `xs` named when it started."""
    t = 0
    for x in xs:
        t += x
        for xs in rows:
            t += len(xs) * 100
    return t


def generic_values(cells: list[Cell[int]]) -> int:
    cell = Cell(0)
    for i in range(len(cells)):
        cell = cells[i]
    return cell.value


def enum_elements(cs: list[Color], ks: list[Slot]) -> tuple[list[str], list[int]]:
    blue = Color.BLUE
    one = Slot.ONE
    for i in range(len(cs)):
        cs[i] = blue
    for i in range(len(ks)):
        ks[i] = one
    return [c.name for c in cs], [int(k) for k in ks]


def spread_constructor(ps: list[Point], qs: list[One]) -> tuple[list[Point], list[One]]:
    t = (7, 8)
    u = (9,)
    for i in range(len(ps)):
        ps[i] = Point(*t)
        qs[i] = One(*u)
    return ps, qs


def objects_in_containers(os: list[object], known: list[int]) -> int:
    t = 0
    for o in os:
        if o in known:
            t += 1
    return t


def folds(rows: list[list[int]]) -> tuple[list[int], list[int], list[int]]:
    listed = [sum([y * 2 for y in row]) for row in rows]
    smallest = [min((y, 1) for y in row)[0] for row in rows]
    clipped = [min(y, 3) for row in rows for y in row]
    return listed, smallest, clipped


def dict_reads(d: dict[str, Box], names: list[str]) -> int:
    t = 0
    for name in names:
        b = d.get(name)
        if b is not None:
            t += b.n
    return t


def dict_writes(d: dict[str, int]) -> tuple[list[int], int]:
    """A store into the dict the loop reads, and into another one, by a key that is no plain value."""
    other: dict[tuple[str, int], int] = {("a", 1): 0}
    for k in d:
        d[k] = d[k] + 1
    for k, v in d.items():
        other[(k, 1)] = v
    return sorted(d.values()), sum(other.values())


def test_scan() -> None:
    # When the object goes away is unspecified (memory-model.md §4), so the sum is 6 or 7.
    assert grandparent_del([1, 2, 3], [Last([])]) in (6, 7)
    assert reflected_operator([1, 2]) == (8, 8, 8)
    xs = [1, 2]
    assert in_place_field(Holder(xs), xs) == 12
    xs = [1, 2]
    assert in_place_value({"a": xs}, xs) == 12
    assert object_field(Holder([]), [1, 2]) == 4
    assert object_local([1, 2]) == 2
    assert rebinds_the_source([1, 2, 3], [[1], [1, 2]]) == 6 + 900
    assert generic_values([Cell(1), Cell(2)]) == 2
    assert enum_elements([Color.RED, Color.RED], [Slot.ZERO]) == (["BLUE", "BLUE"], [1])
    assert spread_constructor([Point(0, 0)], [One(0)]) == ([Point(7, 8)], [One(9)])
    assert objects_in_containers([1, "a", 3], [3, 4]) == 1
    assert folds([[1, 5], [4]]) == ([12, 8], [1, 4], [1, 3, 3])
    assert dict_reads({"a": Box(1), "b": Box(2)}, ["a", "c", "b"]) == 3
    assert dict_writes({"a": 1, "b": 2}) == ([2, 3], 5)


# ---- containers under two names -----------------------------------------------------------------


class Joiner:
    kept: list[int]

    def __init__(self) -> None:
        self.kept = []

    def join(self, parts: list[int]) -> str:
        self.kept = parts
        return "joined"


def grown_parameter(xs: list[int], out: list[int]) -> int:
    n = 0
    for x in xs:
        n += 1
        if len(out) < 6:
            out.append(x)
    return n


def grown_through_join() -> int:
    out = [1, 2]
    joiner = Joiner()
    joiner.join(out)
    xs = joiner.kept
    n = 0
    for x in xs:
        n += 1
        if len(out) < 6:
            out.append(x)
    return n


def grown_through_closure() -> int:
    out = [1, 2]
    get: Callable[[], list[int]] = lambda: out
    xs = get()
    n = 0
    for x in xs:
        n += 1
        if len(out) < 6:
            out.append(x)
    return n


def grown_through_def() -> int:
    out = [1, 2]

    def get() -> list[int]:
        return out

    xs = get()
    n = 0
    for x in xs:
        n += 1
        if len(out) < 6:
            out.append(x)
    return n


def call_with(f: Callable[[int], None], x: int) -> None:
    f(x)


def bound_method(xs: list[int]) -> list[int]:
    out = [0]
    push = out.append
    calls: list[Callable[[int], None]] = [out.append]
    push(1)
    calls[0](2)
    for x in xs:
        out.append(x)
    return out


def method_as_argument(xs: list[int]) -> list[int]:
    out = [0]
    call_with(out.append, 5)
    for x in xs:
        out.append(x)
    return out


def built_dicts(d: dict[str, int]) -> tuple[int, int]:
    a = {"x": 0}
    b = {k: 0 for k in ["x", "y"]}
    for k, v in d.items():
        a[k] = v
        b[k] = v
    return sum(a.values()), sum(b.values())


def test_aliases() -> None:
    xs = [1, 2]
    assert grown_parameter(xs, xs) == 6
    assert grown_parameter([1, 2], []) == 2
    assert grown_through_join() == 6
    assert grown_through_closure() == 6
    assert grown_through_def() == 6
    assert bound_method([3, 4]) == [0, 1, 2, 3, 4]
    assert method_as_argument([3]) == [0, 5, 3]
    assert built_dicts({"x": 5, "z": 1}) == (6, 6)


# ---- the element a loop keeps past its body -----------------------------------------------------


def bound_only_after(xs: list[Box], end: Box) -> int:
    t = 0
    for a in xs:
        last = a
        t += a.n
    last = end
    return t + last.n


def bound_as_object(xs: list[Box]) -> bool:
    last: object = "none"
    for a in xs:
        last = a
    return last is xs[-1]


def kept_with_else(xs: list[Box]) -> int:
    last = Box(0)
    for a in xs:
        last = a
        if a.n == 3:
            break
    else:
        last = Box(9)
    return last.n + last.n


def test_kept_elements() -> None:
    assert bound_only_after([Box(1), Box(2)], Box(10)) == 13
    assert bound_as_object([Box(1), Box(2)])
    assert kept_with_else([Box(1), Box(3), Box(4)]) == 6
    assert kept_with_else([Box(1)]) == 18


# ---- elements borrowed from a hoisted list ------------------------------------------------------


def maybe_none(xs: list[Box | None]) -> int:
    t = 0
    for i in range(len(xs)):
        x = xs[i]
        if x is None:
            t += 1
    return t


def narrowed_element(xs: list[Leaf | None]) -> int:
    t = 0
    for i in range(len(xs)):
        x = xs[i]
        if x is not None:
            t += x.n
    return t


def downcast_element(xs: list[Box]) -> int:
    t = 0
    for i in range(len(xs)):
        x = xs[i]
        if isinstance(x, Wide):
            t += x.extra
    return t


def global_target(xs: list[Leaf]) -> int:
    global leaf_of_module
    for i in range(len(xs)):
        leaf_of_module = xs[i]
    return leaf_of_module.n


def parameter_target(xs: list[Leaf], x: Leaf) -> int:
    for i in range(len(xs)):
        x = xs[i]
    xs.clear()
    return x.n


def bound_in_a_try(xs: list[Box]) -> int:
    t = 0
    for i in range(3):
        try:
            x = xs[i]
        except IndexError:
            t += 100
            continue
        t += x.n
    return t


def slices(xs: list[Box]) -> int:
    t = 0
    for i in range(len(xs)):
        rest = xs[i:]
        t += len(rest)
    return t


def tuple_of_module() -> int:
    t = 0
    for i in range(2):
        b = pair_of_module[i]
        t += b.n
    return t


class Shared:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


class Growing(Shared):
    def __del__(self) -> None:
        for i in range(100):
            shared_of_module.append(Shared(i))


shared_of_module: list[Shared] = [Shared(1), Shared(2), Shared(3)]
current_of_module: Shared = Growing(0)


def global_loop_target(xs: list[Shared]) -> int:
    """The first iteration drops what the global held, whose `__del__` grows the list."""
    global current_of_module
    s = 0
    for current_of_module in xs:
        s += current_of_module.n
        if s > 3:
            break
    return s


def nested_parameter_target() -> int:
    def inner(x: Shared, ys: list[Shared]) -> int:
        s = 0
        for x in ys:
            s += x.n
            if s > 3:
                break
        return s

    return inner(Growing(0), shared_of_module)


def nested_parameter_list(xs: list[int]) -> int:
    """The `ys` of `inner` is not the one this function built, nor the number `zs` is here."""
    ys = [0]
    zs = len(xs) + 1

    def inner(ys: list[int], zs: list[int]) -> int:
        n = 0
        for z in zs:
            n += 1
            if len(ys) < 50:
                ys.append(z)
        return n

    return inner(xs, xs) + ys[0] + zs


def tuple_alias(t: tuple[Box, Box], a: Box) -> int:
    u = t
    s = u[0].n + t[1].n
    try:
        s += 1
    except IndexError:
        v = t
        s = v[0].n
    return s + a.n


def alias_left_out(x: int | str, b: Box) -> int:
    if isinstance(x, str):
        c = b
        return c.n + len(x)
    return b.n


def replace_pair() -> int:
    global pair_of_module
    pair_of_module = (Box(8), Box(9))
    return 0


def global_tuple() -> int:
    """The call replaces the tuple while the loop still reads its element."""
    global pair_of_module
    s = 0
    for i in range(2):
        b = pair_of_module[i]
        s += replace_pair()
        s += b.n
    pair_of_module = (Box(70), Box(80))
    return s


def test_elements() -> None:
    assert global_tuple() == 79
    assert global_loop_target(shared_of_module) == 6
    assert nested_parameter_target() == 6
    assert nested_parameter_list([1, 2]) == 50 + 3
    assert tuple_alias((Box(1), Box(2)), Box(4)) == 8
    assert alias_left_out(1, Box(3)) == 3 and alias_left_out("ab", Box(3)) == 5
    assert maybe_none([None, Box(1), None]) == 2
    assert narrowed_element([None, Leaf(1), Leaf(4)]) == 5
    assert downcast_element([Box(1), Wide(3)]) == 6
    assert global_target([Leaf(1), Leaf(2)]) == 2 and leaf_of_module.n == 2
    assert parameter_target([Leaf(1), Leaf(2)], Leaf(9)) == 2
    assert bound_in_a_try([Box(1), Box(2)]) == 103
    assert slices([Box(1), Box(2), Box(3)]) == 6
    assert tuple_of_module() == 150


# ---- indices ------------------------------------------------------------------------------------


def start_from_parameter(xs: list[int], k: int) -> int:
    t = 0
    for i in range(1 + k, len(xs)):
        t = t * 10 + xs[i]
    return t


def start_below_zero(xs: list[int]) -> int:
    t = 0
    for i in range(k_of(-2), len(xs)):
        for j in range(i, len(xs)):
            t += xs[j]
    return t


def k_of(k: int) -> int:
    return k


def negative_start_of_outer(xs: list[int]) -> int:
    t = 0
    for i in range(-1, 2):
        for j in range(i, 2):
            t = t * 3 + xs[j]
    return t


def module_variable_stop(xs: list[int]) -> int:
    t = 0
    for i in range(count_of_module):
        t += xs[i]
    return t


def name_of_a_nested_def(xs: list[int], pair: tuple[int, int]) -> int:
    """The nested function's own `FIVE` says nothing of the module's."""

    def inner() -> int:
        FIVE = len(pair)
        return FIVE

    t = inner()
    for i in range(FIVE):
        t += xs[i]
    return t


def start_from_other_loop(n: int, k: int) -> int:
    t = 0
    for i in range(n):
        for j in range(i, 4):
            t += j
    for i in range(3):
        for j in range(i + k, 4):
            t += j
        for j in range(k + i, 4):
            t += j
    return t


def start_from_true(xs: list[int]) -> int:
    t = 0
    for i in range(True, len(xs)):
        t += xs[i]
    return t


def true_as_index(xs: list[int]) -> int:
    ys = [xs[0], xs[1] + 1]
    return ys[True] + ys[0]


def one_length(x: list[int] | int) -> int:
    ys = [1, 2]
    if isinstance(x, list):
        return len(ys) + len(x)
    return ys[0]


def constant_inside_loop(xs: list[int]) -> int:
    ys = [4, 5, 6]
    t = 0
    for i in range(len(xs)):
        t += ys[0] * xs[i] + ys[i]
    return t


def enum_index(xs: list[int], at: list[Slot]) -> int:
    t = 0
    for s in at:
        t += xs[s] + xs[0]
    return t


def shapes(xs: list[int], a: int, seen: set[int]) -> tuple[int, int, int, int, int, int, int, int, int]:
    """Indices that are affine in the loops' variables, and some that are not."""
    twice = product = left = right = inverted = negated = halved = sized = nested = 0
    for i in range(2):
        for j in range(2):
            twice += xs[i + i]
            product += xs[i * j]
            left += xs[(i + 1) * (j + 1)]
            right += xs[(1 + i) * (1 + j)]
            inverted += xs[~i]
            negated += xs[-xs[0]] + xs[-i + a] + xs[+i + j] * 0
            halved += xs[(i + a) // 2]
            sized += xs[i + len(seen)]
            nested += xs[((((((((i + 1) + 1) - 1) - 1) + 1) + 1) - 1) - 1)]
    return twice, product, left, right, inverted, negated, halved, sized, nested


def many_loops(xs: list[int], n: int) -> int:
    t = 0
    for i in range(n):
        for j in range(n):
            for k in range(n):
                for m in range(n):
                    t += xs[i + j + k + m]
    return t


def many_guards(xs: list[int], n: int, a: int) -> int:
    t = 0
    for i in range(n):
        t += xs[i + a] + xs[i + a + 1] + xs[i + a + 2] + xs[i + a + 3] + xs[i + a + 4]
        t += xs[i + a + 5] + xs[i + a + 6] + xs[i + a + 7] + xs[i + a + 8] + xs[i + a + 9]
    return t


def narrowed_offset(xs: list[int], k: int | None) -> int:
    t = 0
    for i in range(2):
        if k is not None:
            t += xs[i + k]
    return t


def shared_offset(xs: list[int]) -> int:
    global count_of_module
    count_of_module = 1
    t = 0
    for i in range(2):
        t += xs[i + count_of_module]
    count_of_module = 5
    return t


def seven() -> int:
    return 7


def stored_target(xs: list[int], t: tuple[int, int, int], h: Holder) -> list[int]:
    """The target of a loop that is no name says nothing of an index that is no name either."""
    s = 0
    for xs[0] in range(3):
        s += t[seven() - 7]
    for h.box.n in range(2):
        s += t[h.box.n + 1]
    for xs[0] in range(1):
        for i in range(k_of(-2), len(xs)):
            s = s * 10 + xs[i]
    return [s]


def out_of_range_in_stored_target(xs: list[int], t: tuple[int, int, int]) -> int:
    s = 0
    for xs[0] in range(3):
        s += t[seven()]
    return s


def smallest_index(xs: list[int]) -> int:
    t = 0
    for i in range(1):
        t += xs[-9223372036854775808]
    return t


def test_indices() -> None:
    assert stored_target([1, 2, 3], (1, 2, 3), Holder([])) == [((((8 * 10 + 2) * 10 + 3) * 10 + 0) * 10 + 2) * 10 + 3]
    assert raised(lambda: out_of_range_in_stored_target([1, 2], (1, 2, 3))) == "IndexError"
    assert raised(lambda: smallest_index([1, 2])) == "IndexError"
    assert start_from_parameter([1, 2, 3], 0) == 23
    assert start_from_parameter([1, 2, 3], -3) == 23123
    assert start_below_zero([1, 2, 3]) == (2 + 3 + 6) + (3 + 6) + 6 + 5 + 3
    assert negative_start_of_outer([1, 2, 3]) == ((((3 * 3 + 1) * 3 + 2) * 3 + 1) * 3 + 2) * 3 + 2
    assert raised(lambda: module_variable_stop([1, 2, 3])) == "IndexError"
    assert raised(lambda: name_of_a_nested_def([1, 2, 3], (1, 2))) == "IndexError"
    assert name_of_a_nested_def([1, 1, 1, 1, 1], (1, 2)) == 7
    assert start_from_other_loop(3, 1) == 6 + 6 + 5 + 2 * (6 + 5 + 3)
    assert start_from_true([1, 2, 3]) == 5
    assert true_as_index([1, 2]) == 4
    assert one_length([1, 2, 3]) == 5 and one_length(4) == 1
    assert constant_inside_loop([1, 2, 3]) == 24 + 15
    assert raised(lambda: constant_inside_loop([1, 2, 3, 4])) == "IndexError"
    assert enum_index([1, 2], [Slot.ONE, Slot.ZERO]) == 5
    assert shapes([1, 2, 3, 4, 5], 2, {7}) == (8, 5, 13, 13, 18, 30, 8, 10, 6)
    assert many_loops([0, 1, 2, 3, 4], 2) == 32
    assert many_guards(list(range(12)), 2, 0) == 45 + 55
    assert raised(lambda: many_guards(list(range(10)), 2, 0)) == "IndexError"
    assert narrowed_offset([1, 2, 3], 1) == 5 and narrowed_offset([1], None) == 0
    assert shared_offset([1, 2, 3]) == 5


# ---- sequences read through a name or a field ---------------------------------------------------


def replaced_field(h: Holder) -> int:
    t = 0
    for i in range(2):
        t = t * 10 + h.items[i]
        h.items = [7, 8]
    return t


def replaced_root(hs: list[Holder]) -> int:
    t = 0
    for i in range(len(hs)):
        h = hs[i]
        for j in range(2):
            t = t * 10 + h.items[j]
    return t


def last_root(hs: list[Holder]) -> int:
    h = hs[0]
    t = 0
    for i in range(len(hs)):
        t = t * 10 + h.items[i]
        h = hs[i]
    return t


def optional_root(h: Holder | None) -> int:
    t = 0
    for i in range(2):
        if h is not None:
            t += h.items[i]
    return t


holder_of_module: Holder = Holder([1, 2])


def root_of_module() -> int:
    t = 0
    for i in range(2):
        t += holder_of_module.items[i]
    return t


def shared_root(h: Holder) -> int:
    global holder_of_module
    before = holder_of_module
    holder_of_module = h
    t = 0
    for i in range(2):
        t += holder_of_module.items[i]
    holder_of_module = before
    return t


def copied_bytes(data: bytes) -> int:
    t = 0
    for i in range(len(data)):
        same = data
        t += data[i] + len(same)
    return t


def constant_bytes(data: bytes) -> int:
    t = 0
    for i in range(2):
        for j in range(4):
            t += data[j] + data[i]
    return t


def test_sequences() -> None:
    assert replaced_field(Holder([1, 2])) == 18
    assert replaced_root([Holder([1, 2]), Holder([3, 4])]) == 1234
    assert last_root([Holder([1, 2]), Holder([3, 4])]) == 12
    assert optional_root(Holder([1, 2])) == 3 and optional_root(None) == 0
    assert root_of_module() == 3 and shared_root(Holder([5, 6])) == 11
    assert copied_bytes(b"\x01\x02") == 7
    assert constant_bytes(bytes([1, 2, 3, 4])) == 20 + 4 * 1 + 4 * 2
    assert raised(lambda: constant_bytes(bytes([1, 2, 3]))) == "IndexError"


# ---- parameters and field cursors ---------------------------------------------------------------


kept: list[Box] = []


def keep(b: Box) -> None:
    kept.append(b)


@final
class Painter:
    def paint(self, kind: Enum, box: Box) -> str:
        return kind.name + str(box.n)

    def pick[T](self, value: T, box: Box) -> T:
        return value if box.n > 0 else value


@final
class Failure(Exception):
    def code(self, box: Box) -> int:
        return box.n + len(str(self))


def countdown(n: int) -> Iterator[int]:
    while n > 0:
        yield n
        n -= 1


def drain(it: Iterator[int]) -> int:
    return sum(it)


def generator_moved(n: int) -> int:
    it = countdown(n)
    return drain(it)


def named_by_a_nested_def(b: Box) -> int:
    def one() -> int:
        nonlocal b
        return 1

    return b.n + one()


def cursor_given_away(h: Holder) -> int:
    b = h.box
    keep(b)
    h.box = Box(5)
    return kept[-1].n


def cursor_in_a_def(h: Holder) -> Callable[[], int]:
    b = h.box

    def get() -> int:
        return b.n

    h.box = Box(5)
    return get


def cursor_in_a_lambda(h: Holder) -> Callable[[], int]:
    b = h.box
    get: Callable[[], int] = lambda: b.n
    h.box = Box(6)
    return get


def cursor_upcast(h: Holder) -> int:
    b: Box
    b = h.wide
    return b.n


def cursor_converted(h: Holder) -> tuple[bool, int]:
    o: object
    o = h.box
    c: Box | None
    c = h.box
    return o is h.box, 0 if c is None else c.n


def cursor_downcast(h: Holder) -> int:
    b = h.box
    if isinstance(b, Wide):
        return b.extra
    return b.n


def cursor_shared(h: Holder) -> int:
    global box_of_module
    box_of_module = h.box
    h.box = Box(8)
    return box_of_module.n


def cursor_from_two_roots(h: Holder, g: Holder) -> int:
    b = h.box
    t = b.n
    b = g.box
    return t * 10 + b.n


def cursor_of_two_types(h: Holder) -> int:
    b = h.box
    t = b.n
    b = h.wide
    return t * 10 + b.n


def test_parameters() -> None:
    painter = Painter()
    assert painter.paint(Color.RED, Box(3)) == "RED3"
    assert painter.pick("a", Box(1)) == "a"
    assert Failure("ab").code(Box(1)) == 3
    assert generator_moved(3) == 6
    assert named_by_a_nested_def(Box(4)) == 5
    assert cursor_given_away(Holder([])) == 1
    assert cursor_in_a_def(Holder([]))() == 1
    assert cursor_in_a_lambda(Holder([]))() == 1
    assert cursor_upcast(Holder([])) == 2
    assert cursor_converted(Holder([])) == (True, 1)
    h = Holder([])
    assert cursor_downcast(h) == 1
    h.box = Wide(4)
    assert cursor_downcast(h) == 8
    assert cursor_shared(Holder([])) == 1
    g = Holder([])
    g.box = Box(7)
    assert cursor_from_two_roots(Holder([]), g) == 17
    assert cursor_of_two_types(Holder([])) == 12


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_scan, test_scan.__name__)
    registry.add_test_method(test_aliases, test_aliases.__name__)
    registry.add_test_method(test_kept_elements, test_kept_elements.__name__)
    registry.add_test_method(test_elements, test_elements.__name__)
    registry.add_test_method(test_indices, test_indices.__name__)
    registry.add_test_method(test_sequences, test_sequences.__name__)
    registry.add_test_method(test_parameters, test_parameters.__name__)
