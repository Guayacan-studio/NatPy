# natpy-test: kind=case expect=run
# summary: a bare `Final` (no type argument) takes its initializer's type, as in mypy -- module-level constants
#   of a @value_type, a reference class, int, str and float (one reading another), a local, and class-body
#   constants
# exercises: 03-semantics/modules.md
from __future__ import annotations

from dataclasses import dataclass
from typing import Final
from typing import final

from natpy import value_type
from test_registry import ITestRegistry


@value_type
@final
@dataclass(frozen=True)
class S:
    n: int = 0


class Registry:
    names: list[str]

    def __init__(self) -> None:
        self.names = []


ZERO: Final = S()
ONE: Final = S(1)
LIMIT: Final = 3
SCALE: Final = 2.5
NAME: Final = "bare"
DOUBLED: Final = LIMIT * 2
REGISTRY: Final = Registry()


class Tuning:
    STEPS: Final = 4
    ORIGIN: Final = S(7)


def local_constant(x: int) -> int:
    base: Final = x + 1
    return base * LIMIT


def test_module_constants() -> None:
    assert ZERO.n == 0
    assert ONE.n == 1
    assert LIMIT + 1 == 4
    assert SCALE * 2.0 == 5.0
    assert NAME.upper() == "BARE"
    assert DOUBLED == 6
    REGISTRY.names.append("a")
    assert len(REGISTRY.names) == 1


def test_local_constant() -> None:
    assert local_constant(1) == 6


def test_class_constants() -> None:
    assert Tuning.STEPS == 4
    assert Tuning.ORIGIN.n == 7


def pair(value: int = LIMIT) -> tuple[int, int]:
    value += 1
    return (value, LIMIT)


def test_value_read_from_a_final_is_an_ordinary_value() -> None:
    n = LIMIT
    n += 1
    assert n == 4
    text = NAME
    text += "!"
    assert text == "bare!"
    names = REGISTRY.names
    names = names + ["z"]
    assert names[-1] == "z"
    a, b = LIMIT, SCALE
    a += 1
    b *= 2.0
    assert (a, b) == (4, 5.0)
    total = 0
    for i in range(LIMIT):
        step = LIMIT if i > 0 else DOUBLED
        step += i
        total += step
    assert total == 15
    if (w := LIMIT) > 2:
        w -= 1
    assert w == 2
    steps = Tuning.STEPS
    steps += 1
    assert steps == 5
    local: Final = LIMIT
    copy = local
    copy += 1
    assert (local, copy) == (3, 4)
    assert pair() == (4, 3)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_module_constants, test_module_constants.__name__)
    registry.add_test_method(test_local_constant, test_local_constant.__name__)
    registry.add_test_method(test_class_constants, test_class_constants.__name__)
    registry.add_test_method(
        test_value_read_from_a_final_is_an_ordinary_value, test_value_read_from_a_final_is_an_ordinary_value.__name__
    )
