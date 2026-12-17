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


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_module_constants, test_module_constants.__name__)
    registry.add_test_method(test_local_constant, test_local_constant.__name__)
    registry.add_test_method(test_class_constants, test_class_constants.__name__)
