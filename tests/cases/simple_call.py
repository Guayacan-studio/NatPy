# natpy-test: kind=case expect=run
# summary: a simple free-function call type-checks and executes correctly (positional + keyword binding)
# exercises: functions-and-calls.md
from __future__ import annotations
from test_registry import ITestRegistry


def add(x: int, y: int = 10) -> int:
    return x + y


def test_simple_call() -> None:
    total: int = add(1, y=2)
    assert total == 3
    default_total: int = add(1)
    assert default_total == 11


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_simple_call, test_simple_call.__name__)
