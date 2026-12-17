# natpy-test: kind=case expect=run
# summary: control-flow shapes agree with CPython: finally after return/break/continue, for/while/try else, explicit and implicit exception chaining with __suppress_context__, assert messages, a walrus in a comprehension, multi-clause comprehensions, yield from and return in generators, nested finally with continue, a re-raise caught by a base class
# exercises: 03-semantics/control-flow.md, 02-runtime-library/exceptions.md §6

from __future__ import annotations
from typing import Iterator
from test_registry import ITestRegistry

FLOG: list[str] = []


def finally_after_return() -> int:
    try:
        return 1
    finally:
        FLOG.append("fin")


def finally_on_break() -> int:
    for i in range(3):
        try:
            if i == 1:
                break
        finally:
            FLOG.append("f" + str(i))
    return 9


def loop_else(xs: list[int]) -> str:
    for x in xs:
        if x < 0:
            break
    else:
        return "no negatives"
    return "negative"


def while_else(n: int) -> str:
    i = 0
    while i < n:
        i += 1
        if i == 10:
            break
    else:
        return "done " + str(i)
    return "broke"


def try_else() -> str:
    try:
        x = 1
    except ValueError:
        return "err"
    else:
        return "else " + str(x)


def explicit_chain() -> str:
    try:
        try:
            raise KeyError("k")
        except KeyError as e:
            raise ValueError("v") from e
    except ValueError as outer:
        c = outer.__cause__
        ctx = outer.__context__
        if c is None or ctx is None:
            return "missing"
        return type(c).__name__ + "/" + type(ctx).__name__ + "/" + str(outer.__suppress_context__)


def implicit_chain() -> str:
    try:
        try:
            raise KeyError("k")
        except KeyError:
            raise ValueError("v")
    except ValueError as outer:
        ctx = outer.__context__
        name = "none" if ctx is None else type(ctx).__name__
        return "ctx " + name + " cause " + str(outer.__cause__ is None) + " " + str(outer.__suppress_context__)


def suppress_written() -> bool:
    e = ValueError("x")
    e.__suppress_context__ = True
    return e.__suppress_context__


def assert_message() -> str:
    try:
        assert 1 > 2, "math is broken " + str(3)
    except AssertionError as e:
        return str(e)
    return "none"


def walrus_in_comprehension() -> tuple[list[int], int]:
    total = 0
    ys = [total := total + x for x in range(4)]
    return ys, total


def sub() -> Iterator[int]:
    yield 1
    yield 2


def delegating() -> Iterator[int]:
    yield 0
    yield from sub()
    yield 3


def return_in_loop() -> Iterator[int]:
    for i in range(10):
        if i == 3:
            return
        yield i


def nested_finally_continue() -> list[str]:
    out: list[str] = []
    for i in range(2):
        try:
            try:
                if i == 0:
                    continue
                out.append("body")
            finally:
                out.append("inner")
        finally:
            out.append("outer")
    return out


def reraise_to_base() -> str:
    try:
        try:
            raise IndexError("i")
        except (KeyError, IndexError):
            raise
    except LookupError as e:
        return "lookup " + type(e).__name__


def test_finally_and_else() -> None:
    FLOG.clear()
    assert finally_after_return() == 1
    assert FLOG == ["fin"]
    FLOG.clear()
    assert finally_on_break() == 9
    assert FLOG == ["f0", "f1"]
    assert loop_else([1, 2]) == "no negatives"
    assert loop_else([1, -2]) == "negative"
    assert while_else(3) == "done 3"
    assert while_else(20) == "broke"
    assert try_else() == "else 1"
    assert nested_finally_continue() == ["inner", "outer", "body", "inner", "outer"]


def test_exceptions() -> None:
    assert explicit_chain() == "KeyError/KeyError/True"
    assert implicit_chain() == "ctx KeyError cause True False"
    assert suppress_written()
    assert assert_message() == "math is broken 3"
    assert reraise_to_base() == "lookup IndexError"


def test_comprehensions_and_generators() -> None:
    assert walrus_in_comprehension() == ([0, 1, 3, 6], 6)
    assert [(x, y) for x in range(4) if x % 2 == 0 for y in range(x) if y != 1] == [(2, 0)]
    assert {x: x * x for x in range(3)} == {0: 0, 1: 1, 2: 4}
    assert {x % 3 for x in range(10)} == {0, 1, 2}
    assert [x for x in delegating()] == [0, 1, 2, 3]
    assert [x for x in return_in_loop()] == [0, 1, 2]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_finally_and_else, test_finally_and_else.__name__)
    registry.add_test_method(test_exceptions, test_exceptions.__name__)
    registry.add_test_method(test_comprehensions_and_generators, test_comprehensions_and_generators.__name__)
