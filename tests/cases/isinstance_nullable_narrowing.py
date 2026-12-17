# natpy-test: kind=case expect=run
# summary: isinstance() narrowing on a nullable (T | None) operand, both with
#   and without a preceding `is not None` null-check, downcasts correctly and
#   still returns False for None instead of failing to compile or crashing.
# exercises: memory-model.md's downcasting resolution, nullability.md §4
from __future__ import annotations
from test_registry import ITestRegistry


class Base:
    pass


class Derived(Base):
    x: int

    def __init__(self) -> None:
        self.x = 1


def check_direct(b: Base | None) -> int:
    # No preceding null-check: isinstance() narrowing must downcast straight
    # from a NullableRef<Base>, and evaluate False (not crash) for None.
    if isinstance(b, Derived):
        return b.x
    return -1


def check_nested(b: Base | None) -> int:
    # Null-check first, then isinstance(): the narrowed binding inside the
    # isinstance-guarded body must be retyped to Derived, not stay at the
    # null-check's own Base-typed shadow.
    if b is not None:
        if isinstance(b, Derived):
            return b.x
        return -2
    return -1


def check_self_isinstance(b: Base) -> int:
    # isinstance() against the implicit receiver-like plain reference
    # parameter still narrows to a concrete downcast, exercising the same
    # non-nullable codegen path used by isinstance(self, X) inside a method.
    if isinstance(b, Derived):
        return b.x
    return -1


def test_isinstance_nullable_narrowing() -> None:
    assert check_direct(Derived()) == 1
    assert check_direct(None) == -1
    assert check_direct(Base()) == -1

    assert check_nested(Derived()) == 1
    assert check_nested(None) == -1
    assert check_nested(Base()) == -2

    assert check_self_isinstance(Derived()) == 1
    assert check_self_isinstance(Base()) == -1


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_isinstance_nullable_narrowing, test_isinstance_nullable_narrowing.__name__)
