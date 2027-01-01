# natpy-test: kind=case expect=run
# summary: sequence patterns over list, tuple[T, ...], fixed tuples, Sequence and range, starred captures; mapping patterns
#   over dict and Mapping, `**rest`; a tuple display as the subject
# exercises: 03-semantics/pattern-matching.md §4, §5, 02-runtime-library/collections.md, 02-runtime-library/tuple.md

from __future__ import annotations
from collections import OrderedDict
from typing import Mapping, Sequence

from test_registry import ITestRegistry


def command(line: str) -> str:
    match line.split():
        case ["go", ("north" | "south") as d]:
            return "go " + d
        case ["get", obj, *_]:
            return "get " + obj
        case ["say", *words] if len(words) > 2:
            return "say " + "-".join(words)
        case []:
            return "nothing"
        case [one]:
            return "one " + one
        case [_, *middle, last]:
            return f"{len(middle)} {last}"
        case _:
            return "?"


def nested(rows: list[list[int]]) -> int:
    match rows:
        case [[], []]:
            return 0
        case [[1, x], [2, y]]:
            return x + y
        case [[*_, last], *_]:
            return last
        case [_, *rest]:
            return len(rest)
        case _:
            return -1


def flags(bits: list[bool]) -> int:
    match bits:
        case [True, False]:
            return 1
        case [a, *_, b] if a and b:
            return 2
        case [*all_of_them]:
            return 10 + len(all_of_them)


def optional(xs: list[str | None] | None) -> str:
    match xs:
        case None:
            return "none"
        case [None, str(s)]:
            return "second " + s
        case [str(s), None]:
            return "first " + s
        case [a, b]:
            return "both" if a is not None and b is not None else "neither"
        case [*_]:
            return "many"


def point(p: tuple[int, int]) -> str:
    match p:
        case (0, 0):
            return "origin"
        case (0, y):
            return f"y{y}"
        case (x, 0):
            return f"x{x}"
        case (x, y):
            return f"{x},{y}"


def mixed(t: tuple[str, int, float] | None) -> str:
    match t:
        case ("a", *numbers):
            return f"a {len(numbers)}"
        case (name, 1, x) as whole:
            return f"{name} {x} {whole[1]}"
        case (_, n, _):
            return str(n)
        case None:
            return "none"


def pair_of_tuples(p: tuple[tuple[int, str], list[int]]) -> str:
    match p:
        case ((1, s), [first, *_]):
            return f"{s}{first}"
        case ((n, _), rest):
            return f"{n}{rest}"


def varied(t: tuple[int, ...]) -> int:
    match t:
        case ():
            return 0
        case (a,):
            return a
        case (a, *_, b):
            return a * b
    return -1


def sequence(s: Sequence[int]) -> int:
    match s:
        case [1, 2, *rest]:
            return sum(rest)
        case [n]:
            return n
        case _:
            return -1


# The lengths taken together are all there are.
def every_length(xs: list[int]) -> int:
    match xs:
        case [_, _, *rest] | [*rest, _, _, _]:
            return len(rest)
        case []:
            return -1
        case [x]:
            return x


def two(a: int, b: str) -> str:
    match a, b:
        case 1, "x":
            return "1x"
        case (2, _) | (_, "y"):
            return "2 or y"
        case n, s if n > 5:
            return f"{n}{s}"
        case _:
            return "?"


def swapped(a: int, b: int) -> tuple[int, int]:
    match b, a:
        case a, b:
            return (a, b)


def config(d: dict[str, int]) -> str:
    match d:
        case {"a": 1, "b": b}:
            return f"a1 b{b}"
        case {"a": a, **rest}:
            return f"a{a} {sorted(rest.items())}"
        case {"z": _}:
            return "z"
        case {}:
            return "any"


def tree(d: dict[str, dict[str, list[int]]]) -> int:
    match d:
        case {"x": {"y": [first, *_]}}:
            return first
        case {"x": {**inner}}:
            return len(inner)
        case _:
            return -1


def values(m: Mapping[str, object]) -> str:
    match m:
        case {"kind": "point", "x": int(x), "y": int(y)}:
            return f"point {x} {y}"
        case {"kind": str(kind)}:
            return kind
        case _:
            return "?"


def keyed(d: dict[int, str | None] | None) -> str:
    match d:
        case {1: None}:
            return "null"
        case {1: str(s), -2: t}:
            return f"{s}{t}"
        case None:
            return "none"
        case _:
            return "rest"


def ordered(d: OrderedDict[str, int]) -> int:
    match d:
        case {"k": v}:
            return v
        case _:
            return 0


def test_lists() -> None:
    lines = ["go north", "go up", "get x y z", "say a b c", "say a", "", "hi", "a b c d"]
    assert [command(line) for line in lines] == [
        "go north", "0 up", "get x", "say a-b-c", "0 a", "nothing", "one hi", "2 d"]
    assert [nested(r) for r in [[[], []], [[1, 5], [2, 6]], [[1, 2, 3], []], [[], [1], [2]], []]] == [0, 11, 3, 2, -1]
    assert [flags(b) for b in [[True, False], [True, False, True], [False]]] == [1, 2, 11]


def test_optional_items() -> None:
    assert optional(None) == "none"
    assert optional([None, "b"]) == "second b"
    assert optional(["a", None]) == "first a"
    assert optional(["a", "b"]) == "both"
    assert optional([None, None]) == "neither"
    assert optional([]) == "many"


def test_tuples() -> None:
    assert [point(p) for p in [(0, 0), (0, 3), (4, 0), (5, 6)]] == ["origin", "y3", "x4", "5,6"]
    assert mixed(("a", 1, 2.0)) == "a 2"
    assert mixed(("b", 1, 2.0)) == "b 2.0 1"
    assert mixed(("b", 3, 2.0)) == "3"
    assert mixed(None) == "none"
    assert pair_of_tuples(((1, "s"), [7, 8])) == "s7"
    assert pair_of_tuples(((2, "s"), [7])) == "2[7]"
    assert [varied(()), varied((4,)), varied((2, 9, 5))] == [0, 4, 10]


def test_sequences() -> None:
    assert sequence([1, 2, 3, 4]) == 7
    assert sequence((9,)) == 9
    assert sequence(range(1, 5)) == 7
    assert sequence([3, 4]) == -1
    assert [every_length(xs) for xs in [[1, 2, 3], [], [7]]] == [1, -1, 7]


def test_tuple_display_subject() -> None:
    assert [two(1, "x"), two(2, "q"), two(4, "y"), two(6, "s"), two(3, "s")] == ["1x", "2 or y", "2 or y", "6s", "?"]
    assert swapped(1, 2) == (2, 1)


def test_mappings() -> None:
    assert config({"a": 1, "b": 2}) == "a1 b2"
    assert config({"a": 1, "c": 3}) == "a1 [('c', 3)]"
    assert config({"a": 5}) == "a5 []"
    assert config({"z": 5}) == "z"
    assert config({"q": 5}) == "any"
    assert tree({"x": {"y": [4, 5]}}) == 4
    assert tree({"x": {"y": [], "z": []}}) == 2
    assert tree({}) == -1
    assert values({"kind": "point", "x": 1, "y": 2}) == "point 1 2"
    assert values({"kind": "point", "x": "1", "y": 2}) == "point"
    assert values({"kind": 3}) == "?"
    assert keyed({1: None}) == "null"
    assert keyed({1: "a", -2: "b"}) == "ab"
    assert keyed({1: "a"}) == "rest"
    assert keyed(None) == "none"
    data: OrderedDict[str, int] = OrderedDict()
    assert ordered(data) == 0
    data["k"] = 8
    assert ordered(data) == 8


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_lists, test_lists.__name__)
    registry.add_test_method(test_optional_items, test_optional_items.__name__)
    registry.add_test_method(test_tuples, test_tuples.__name__)
    registry.add_test_method(test_sequences, test_sequences.__name__)
    registry.add_test_method(test_tuple_display_subject, test_tuple_display_subject.__name__)
    registry.add_test_method(test_mappings, test_mappings.__name__)
