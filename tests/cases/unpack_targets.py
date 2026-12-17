# natpy-test: kind=case expect=run
# summary: unpacking targets nested to any depth and starred, in for statements, every comprehension kind and assignments; list(zip/enumerate) element types
# exercises: 03-semantics/control-flow.md §1b, 02-runtime-library/tuple.md §4a

from __future__ import annotations
from test_registry import ITestRegistry


class Camera:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name


class Point:
    x: int
    y: int

    def __init__(self) -> None:
        self.x = 0
        self.y = 0


# Module-level initializers sit outside every function: a `_` in their comprehension targets is a
# wildcard whatever the function bodies checked before them read.
LABELLED: list[tuple[int, str]] = [(1, "a"), (2, "b")]
LABELLED_NUMBERS: list[int] = [number for number, _ in LABELLED]
LABELLED_COUNT: int = len([0 for _, _ in LABELLED])


def pairs_of(n: int) -> list[tuple[tuple[int, int], str]]:
    out: list[tuple[tuple[int, int], str]] = []
    for i in range(n):
        out.append(((i, i * i), "p" + str(i)))
    return out


def test_nested_for_targets() -> None:
    names: list[str] = ["a", "b", "c"]
    values: list[int] = [10, 20, 30]
    total = 0
    joined = ""
    for i, (name, value) in enumerate(zip(names, values)):
        total += i * value
        joined += name
    assert total == 80
    assert joined == "abc"
    lines: list[str] = []
    for (lo, sq), tag in pairs_of(3):
        lines.append(tag + ":" + str(lo + sq))
    assert lines == ["p0:0", "p1:2", "p2:6"]
    d: dict[str, tuple[int, tuple[str, float]]] = {"k": (1, ("x", 2.5))}
    for key, (count, (label, weight)) in d.items():
        assert key == "k" and count == 1 and label == "x" and weight == 2.5
    # A list element unpacks at runtime, like any sequence.
    grid: list[list[int]] = [[1, 2], [3, 4]]
    acc = 0
    for [first, second] in grid:
        acc += first * second
    assert acc == 14


def test_for_targets_rebind_enclosing_names() -> None:
    # Python's `for` rebinds the function's own variables, pre-declared or not: they keep the
    # last item's values after the loop.
    i: int
    camera: Camera
    target: str
    cameras: list[Camera] = [Camera("left"), Camera("right")]
    targets: list[str] = ["tl", "tr"]
    seen: list[str] = []
    i = 0
    camera = cameras[0]
    target = targets[0]
    for i, (camera, target) in enumerate(zip(cameras, targets)):
        seen.append(str(i) + camera.name + target)
    assert seen == ["0lefttl", "1righttr"]
    assert i == 1
    assert camera.name == "right"
    assert target == "tr"
    element: Camera = Camera("none")
    item: object = 0
    for element, item in zip(cameras, targets):
        pass
    assert element.name == "right"
    assert str(item) == "tr"


def test_starred_for_targets() -> None:
    rows: list[list[int]] = [[1, 2, 3], [4, 5, 6, 7]]
    heads: list[int] = []
    tails: list[list[int]] = []
    for head, *tail in rows:
        heads.append(head)
        tails.append(tail)
    assert heads == [1, 4]
    assert tails == [[2, 3], [5, 6, 7]]
    triples: list[tuple[int, str, float]] = [(1, "a", 1.5), (2, "b", 2.5)]
    mids: list[list[object]] = []
    for *front, last in triples:
        mids.append(front)
        assert last in (1.5, 2.5)
    assert [str(x) for front in mids for x in front] == ["1", "a", "2", "b"]


def test_comprehension_targets() -> None:
    names: list[str] = ["a", "b", "c"]
    values: list[int] = [10, 20, 30]
    picked = [n * i for i, (n, v) in enumerate(zip(names, values)) if v > 10]
    assert picked == ["b", "cc"]
    as_set = {v - i for i, (n, v) in enumerate(zip(names, values))}
    assert as_set == {10, 19, 28}
    as_dict = {n: i for i, (n, v) in enumerate(zip(names, values))}
    assert as_dict == {"a": 0, "b": 1, "c": 2}
    assert sum(sq for (lo, sq), tag in pairs_of(4)) == 14
    firsts = [h for h, *rest in [[1, 2], [3]]]
    assert firsts == [1, 3]
    # A comprehension's names never leak into (or overwrite) the enclosing function's.
    n = "outer"
    assert [n for n, v in zip(names, values)] == names
    assert n == "outer"


def test_nested_and_starred_assignment() -> None:
    (a, b), c = (1, "x"), 2.5
    assert a == 1 and b == "x" and c == 2.5
    first, *rest = [1, 2, 3]
    assert first == 1 and rest == [2, 3]
    *init, last = (1, 2, 3)
    assert init == [1, 2] and last == 3
    p, *mid, q = (1, "two", 3.0, 4)
    assert p == 1 and [str(m) for m in mid] == ["two", "3.0"] and q == 4
    x1, y1 = [5, 6]
    assert x1 + y1 == 11
    vt: tuple[int, ...] = (7, 8, 9)
    head, *more = vt
    assert head == 7 and more == [8, 9]
    one, *none_left = (1,)
    assert one == 1 and none_left == []
    pt = Point()
    (pt.x, pt.y), n = (3, 4), 5
    assert pt.x == 3 and pt.y == 4 and n == 5
    arr = [1, 2, 3]
    arr[0], (arr[1], arr[2]) = arr[2], (arr[0], arr[1])
    assert arr == [3, 1, 2]
    xs = [1, 2]
    xs, count = [9, 8, 7], len(xs)
    assert xs == [9, 8, 7] and count == 2


def test_runtime_unpack_errors() -> None:
    msgs: list[str] = []
    too_many: list[int] = [1, 2, 3]
    try:
        u, w = too_many
    except ValueError as e:
        msgs.append(str(e))
    too_few: list[int] = [1]
    try:
        u, *w2, v = too_few
    except ValueError as e:
        msgs.append(str(e))
    short: tuple[int, ...] = (1, 2)
    try:
        u, w, v = short
    except ValueError as e:
        msgs.append(str(e))
    assert msgs == [
        "too many values to unpack (expected 2, got 3)",
        "not enough values to unpack (expected at least 2, got 1)",
        "not enough values to unpack (expected 3, got 2)",
    ]


def test_zip_enumerate_list_element_types() -> None:
    keys: list[object] = [1, 2]
    values: list[str] = ["a", "b"]
    unused = list(zip(keys, values))
    _, v = unused.pop(1)
    assert v == "b"
    assert len(unused) == 1
    numbered = list(enumerate(values))
    i, w = numbered[1]
    assert i == 1 and w == "b"
    frozen = tuple(enumerate(values))
    assert frozen == ((0, "a"), (1, "b"))
    distinct = set(zip(values, values))
    assert len(distinct) == 2
    found = -1
    for idx, (k, val) in enumerate(unused):
        if k == keys[0] and val == "a":
            found = idx
    assert found == 0


def three_slots() -> tuple[int, str, float]:
    return (7, "x", 2.5)


def test_wildcard_and_repeated_names_in_a_target() -> None:
    # `_` in a tuple/list target binds nothing, so it repeats and changes type freely; any other name
    # a target binds twice takes its last slot.
    a, _, _ = three_slots()
    _, _, c = three_slots()
    assert a == 7 and c == 2.5
    d, _ = (1, "x")
    e, _ = (2, 2.5)
    assert d + e == 3
    x, x = 1, 2
    assert x == 2
    n = 0
    for _, _ in [(1, "a"), (2, "b")]:
        n += 1
    for _, _ in [(1.5, 2.5)]:
        n += 1
    assert n == 3
    pairs: list[tuple[int, str]] = [(3, "c")]
    assert len([0 for _, _ in pairs]) == 1
    assert [s for _, s in pairs] == ["c"]
    p, (q, _), _ = 1, (2, 3), "z"
    assert (p, q) == (1, 2)
    first, *_ = [1, 2, 3]
    *_, last = [1, 2, 3]
    assert (first, last) == (1, 3)
    total = 0
    for i, (_, _) in enumerate(pairs):
        total += i + 1
    assert total == 1


def reads_underscore(row: tuple[int, int]) -> int:
    # The function reads `_`, so a `_` in a target is an ordinary binding of it: the last slot wins.
    first, _ = row
    total = first + _
    _, second = (10, 20)
    return total + _ + second


def plain_then_unpacked(row: tuple[int, int]) -> int:
    _ = 5
    first, _ = row
    return first + _


def loop_variable_and_unpacked(rows: list[tuple[int, int]]) -> int:
    n = 0
    _ = 0
    for _ in range(3):
        n += _
    for first, _ in rows:
        n += first
    return n + _


def underscore_in_nested_function(row: tuple[int, int]) -> int:
    first, _ = row
    add = lambda x: x + _
    return add(first)


def unread_underscore_is_free(rows: list[tuple[int, str]]) -> int:
    # No read of `_` anywhere: the slots may differ in type and `del _` is not needed.
    n = 0
    for _ in range(2):
        n += 1
    a, _ = (1, "x")
    b, _ = (2, 2.5)
    for k, _ in rows:
        n += k
    return n + a + b


def test_underscore_read_in_the_function_is_an_ordinary_name() -> None:
    assert reads_underscore((3, 4)) == 3 + 4 + 10 + 20
    assert plain_then_unpacked((1, 2)) == 3
    assert loop_variable_and_unpacked([(1, 7), (2, 9)]) == 3 + 1 + 2 + 9
    assert underscore_in_nested_function((1, 6)) == 7
    assert unread_underscore_is_free([(5, "a")]) == 2 + 5 + 3
    assert LABELLED_NUMBERS == [1, 2]
    assert LABELLED_COUNT == 2


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_underscore_read_in_the_function_is_an_ordinary_name, test_underscore_read_in_the_function_is_an_ordinary_name.__name__)
    registry.add_test_method(test_wildcard_and_repeated_names_in_a_target, test_wildcard_and_repeated_names_in_a_target.__name__)
    registry.add_test_method(test_nested_for_targets, test_nested_for_targets.__name__)
    registry.add_test_method(test_for_targets_rebind_enclosing_names, test_for_targets_rebind_enclosing_names.__name__)
    registry.add_test_method(test_starred_for_targets, test_starred_for_targets.__name__)
    registry.add_test_method(test_comprehension_targets, test_comprehension_targets.__name__)
    registry.add_test_method(test_nested_and_starred_assignment, test_nested_and_starred_assignment.__name__)
    registry.add_test_method(test_runtime_unpack_errors, test_runtime_unpack_errors.__name__)
    registry.add_test_method(test_zip_enumerate_list_element_types, test_zip_enumerate_list_element_types.__name__)
