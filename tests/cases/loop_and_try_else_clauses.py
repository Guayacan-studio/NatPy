# natpy-test: kind=case expect=run
# summary: a for/while loop's `else:` runs only when the loop ends without `break` (per loop, nested loops included), and a try statement's `else:` runs only when the body completes without an exception -- never after a handler ran, never on continue/return out of the body
# exercises: 03-semantics/control-flow.md, 02-runtime-library/exceptions.md
from __future__ import annotations

from test_registry import ITestRegistry


def for_else(names: list[str], wanted: str) -> int:
    for idx, name in enumerate(names):
        if name == wanted:
            found = idx
            break
    else:
        found = -1

    return found


def while_else(n: int, stop: int) -> str:
    i = 0
    while i < n:
        if i == stop:
            res = "broke@" + str(i)
            break
        i += 1
    else:
        res = "done@" + str(i)

    return res


def nested_for_else(grid: list[list[int]]) -> str:
    out = ""
    for row in grid:
        for v in row:
            if v < 0:
                break
        else:
            out += "ok;"
            continue
        out += "neg;"

    return out


def try_else(s: str) -> str:
    try:
        v = int(s)
    except ValueError:
        v = -1
        tag = "err"
    else:
        v += 100
        tag = "ok"

    return tag + str(v)


def try_else_skipped_by_continue(items: list[str]) -> int:
    total = 0
    for s in items:
        try:
            n = int(s)
            if n < 0:
                continue
        except ValueError:
            continue
        else:
            total += n

    return total


def test_for_else() -> None:
    assert for_else(["a", "b"], "b") == 1
    assert for_else(["a", "b"], "z") == -1
    assert for_else([], "z") == -1


def test_while_else() -> None:
    assert while_else(5, 2) == "broke@2"
    assert while_else(3, 9) == "done@3"


def test_nested_for_else() -> None:
    assert nested_for_else([[1, 2], [3, -1], [4]]) == "ok;neg;ok;"


def test_try_else() -> None:
    assert try_else("5") == "ok105"
    assert try_else("x") == "err-1"


def test_try_else_skipped_by_continue() -> None:
    assert try_else_skipped_by_continue(["1", "x", "-4", "2"]) == 3


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_for_else, test_for_else.__name__)
    registry.add_test_method(test_while_else, test_while_else.__name__)
    registry.add_test_method(test_nested_for_else, test_nested_for_else.__name__)
    registry.add_test_method(test_try_else, test_try_else.__name__)
    registry.add_test_method(test_try_else_skipped_by_continue, test_try_else_skipped_by_continue.__name__)
