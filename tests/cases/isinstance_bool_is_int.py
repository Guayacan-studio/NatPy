# natpy-test: kind=case expect=run
# summary: `bool` is a subclass of `int` for `isinstance`: a flat bool of any spelling, one boxed in an `object`, a
#   class tuple, a class held as a value; the operand is evaluated once, whatever the test reads
# exercises: 01-type-system/runtime-type-info.md §5a, §6

from __future__ import annotations

from enum import IntEnum

from test_registry import ITestRegistry


class E(IntEnum):
    A = 1


def kinds(x: object) -> str:
    out = ""
    if isinstance(x, bool):
        out += "b"
    if isinstance(x, int):
        y: int = x
        out += f"i{y + 0}"
    if isinstance(x, float):
        out += "f"
    if isinstance(x, (int, float)):
        out += "n"
    if isinstance(x, (str, int)):
        out += "s"
    return out


def double_positive(x: object) -> int:
    if not isinstance(x, int):
        return -1
    return x * 2 if x > 0 else 0


def bump(log: list[int]) -> object:
    log.append(len(log))
    return True if len(log) % 2 == 0 else "s"


def flag(log: list[int]) -> bool:
    log.append(len(log))
    return True


def opt(k: int) -> int | None:
    return k if k > 0 else None


def test_flat_values() -> None:
    b = True
    assert isinstance(True, int)
    assert isinstance(b, int)
    assert isinstance(3 > 2, int)
    assert isinstance(3 > 2, bool)
    assert isinstance(not b, (str, int))
    assert not isinstance(True, float)
    assert not isinstance(1, bool)
    assert isinstance(3 + 4, int)
    assert not isinstance(1.5 + 1, int)
    assert isinstance(E.A, int)


def test_boxed_values() -> None:
    assert kinds(True) == "bi1ns"
    assert kinds(3) == "i3ns"
    assert kinds(1.5) == "fn"
    assert kinds("a") == "s"
    assert kinds(E.A) == "i1ns"
    assert double_positive(True) == 2
    assert double_positive("a") == -1
    xs: list[object] = [True, 2, 3.0, "x"]
    assert [isinstance(x, int) for x in xs] == [True, True, False, False]
    assert sum([x for x in xs if isinstance(x, int)]) == 3


def test_class_value() -> None:
    t = int
    o: object = True
    assert isinstance(o, t)
    assert isinstance(True, t)
    p: object = "a"
    assert not isinstance(p, t)


def test_nullable_values() -> None:
    n = opt(1)
    m = opt(-1)
    assert isinstance(n, int)
    assert not isinstance(m, int)
    assert not isinstance(opt(0), int)
    assert isinstance(opt(1), int)
    assert not isinstance(m, (int, str))
    assert not isinstance(opt(1), str)


def test_operand_runs_once() -> None:
    log: list[int] = []
    assert not isinstance(bump(log), int)
    assert isinstance(bump(log), (int, str))
    assert isinstance(bump(log), str)
    assert isinstance(flag(log), int)
    assert not isinstance(flag(log), (str, float))
    assert len(log) == 5


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_flat_values, test_flat_values.__name__)
    registry.add_test_method(test_boxed_values, test_boxed_values.__name__)
    registry.add_test_method(test_class_value, test_class_value.__name__)
    registry.add_test_method(test_nullable_values, test_nullable_values.__name__)
    registry.add_test_method(test_operand_runs_once, test_operand_runs_once.__name__)
