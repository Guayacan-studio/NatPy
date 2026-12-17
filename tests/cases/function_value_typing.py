# natpy-test: kind=case expect=run
# summary: a bare free-function name is a Callable value in unannotated positions (walrus target, list/tuple literal element, unannotated local), keeps __name__, and `return None` from a `-> None` function is a plain return
# exercises: 03-semantics/functions-and-calls.md, 03-semantics/control-flow.md

from __future__ import annotations
from test_registry import ITestRegistry
from typing import Callable


def inc(x: int) -> int:
    return x + 1


def dbl(x: int) -> int:
    return x * 2


def shout(s: str) -> str:
    return s + "!"


class Sink:
    hits: int

    def __init__(self) -> None:
        self.hits = 0

    def touch(self) -> None:
        self.hits += 1
        return None


def nothing() -> None:
    return None


def bump(sink: Sink) -> Sink:
    sink.hits += 10
    return sink


def early(flag: bool, sink: Sink) -> None:
    if flag:
        return None
    sink.touch()


def test_walrus_function_value() -> None:
    if (f := dbl)(4) == 8:
        assert f(5) == 10
    else:
        assert False
    assert [h(2) for g in [inc] if (h := g)] == [3]


def test_function_name_literals() -> None:
    fns = [inc, dbl, inc]
    assert [f(10) for f in fns] == [11, 20, 11]
    total = 0
    for f in [inc, dbl]:
        total += f(3)
    assert total == 4 + 6
    pair = (shout, shout)
    first = pair[0]
    assert first("a") == "a!"
    mixed: tuple[Callable[[str], str], int] = (shout, 3)
    loud = mixed[0]
    assert loud("b") == "b!" and mixed[1] == 3
    assert both((lambda s: s + "?", shout), "c") == "c?c!"


def both(fns: tuple[Callable[[str], str], Callable[[str], str]], s: str) -> str:
    first, second = fns
    return first(s) + second(s)


def test_unannotated_local_and_name() -> None:
    g = dbl
    assert g(21) == 42
    assert dbl.__name__ == "dbl"
    assert inc.__name__ == "inc"
    cb: Callable[[int], int] = g
    assert cb(2) == 4


def test_return_none_from_none_function() -> None:
    assert nothing() is None
    sink = Sink()
    sink.touch()
    early(True, sink)
    early(False, sink)
    assert sink.hits == 2
    assert (bump(sink) is None) is False
    assert (bump(sink) is not None) is True
    assert sink.hits == 22
    assert (sink.touch() is None) is True
    assert sink.hits == 23


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_walrus_function_value, test_walrus_function_value.__name__)
    registry.add_test_method(test_function_name_literals, test_function_name_literals.__name__)
    registry.add_test_method(test_unannotated_local_and_name, test_unannotated_local_and_name.__name__)
    registry.add_test_method(test_return_none_from_none_function, test_return_none_from_none_function.__name__)
