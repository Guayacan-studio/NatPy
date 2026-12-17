# natpy-test: kind=case expect=run
# summary: isinstance() against a statically primitive-typed operand is decided at compile time, without a boxed downcast
# exercises: value-vs-reference.md, memory-model.md

from __future__ import annotations
from test_registry import ITestRegistry


def test_isinstance_primitive_static() -> None:
    # A statically `int`/`float`/`bool`/`str`-typed operand has no runtime type
    # tag to test -- it is a flat value, not a `Boxed<T>` inside an `object`
    # slot -- so the answer comes from its own static type.
    n: int = 5
    assert isinstance(n, int)
    assert not isinstance(n, str)

    f: float = 1.5
    assert isinstance(f, float)
    assert not isinstance(f, int)

    b: bool = True
    assert isinstance(b, bool)

    s: str = "text"
    assert isinstance(s, str)
    assert not isinstance(s, int)

    # An `object`-typed operand still needs a real runtime check: the same
    # spellings must not be over-folded into a static answer.
    boxed: object = 7
    assert isinstance(boxed, int)
    assert not isinstance(boxed, str)

    boxed_str: object = "seven"
    assert isinstance(boxed_str, str)
    assert not isinstance(boxed_str, int)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_isinstance_primitive_static, test_isinstance_primitive_static.__name__)
