# natpy-test: kind=case expect=run
# summary: a nullable parameter narrowed via `if x is not None:` type-checks and executes correctly
# exercises: nullability.md
from __future__ import annotations
from test_registry import ITestRegistry


class Box:
    value: int

    def __init__(self, value: int) -> None:
        self.value = value


def unwrap_or_default(b: Box | None) -> int:
    if b is not None:
        return b.value
    return -1


def test_narrowing_if() -> None:
    assert unwrap_or_default(Box(42)) == 42
    assert unwrap_or_default(None) == -1


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_narrowing_if, test_narrowing_if.__name__)
