# natpy-test: kind=case expect=run
# summary: parameter defaults spelled with unary operators, folded arithmetic and bytes literals all render as valid C++ default arguments
# exercises: functions-and-calls.md §6, collections.md §8

from __future__ import annotations
from test_registry import ITestRegistry


def unary_defaults(a: int = -5, b: int = +5, c: int = ~4, d: bool = not False, e: float = -1.5) -> int:
    return a * 1000 + b * 100 + c * 10 + (1 if d else 0) + int(e)


def folded_default(x: int = 2 * 3 + 1, y: int = -(1 + 2)) -> int:
    return x * 10 + y


def bytes_default(data: bytes = b"\x00\xff", empty: bytes = b"") -> int:
    return len(data) * 1000 + data[1] + len(empty)


class Holder:
    def method(self, data: bytes = b"ab", n: int = ~0) -> int:
        return len(data) + n


def test_default_expression_shapes() -> None:
    assert unary_defaults() == -5000 + 500 - 50 + 1 - 1
    assert unary_defaults(1, 2, 3, False, 2.5) == 1000 + 200 + 30 + 0 + 2
    assert folded_default() == 70 - 3
    assert folded_default(1, 1) == 11
    assert bytes_default() == 2255
    assert bytes_default(b"\x01\x02\x03", b"z") == 3000 + 2 + 1
    assert Holder().method() == 2 - 1
    assert Holder().method(b"xyz", 5) == 8


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_default_expression_shapes, test_default_expression_shapes.__name__)
