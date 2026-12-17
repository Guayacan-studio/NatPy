# natpy-test: kind=case expect=run
# summary: a non-frozen `@dataclass` @value_type has CPython's `__hash__ = None`: hashing one -- a dict key, a set
#   member, a field of a frozen value used as a key, an element of a tuple key, `hash()` -- raises TypeError at
#   the point it is hashed, and a container typed with it is fine as long as nothing is hashed; a frozen value
#   type whose fields all hash is a working key
# exercises: 01-type-system/classes-inheritance.md, 01-type-system/value-vs-reference.md

from __future__ import annotations

from dataclasses import dataclass

from natpy import value_type
from test_registry import ITestRegistry


@value_type
@dataclass
class _P:
    x: float
    y: float


@value_type
@dataclass(frozen=True)
class _Seg:
    a: _P
    n: int


@value_type
@dataclass(frozen=True)
class _Q:
    x: float
    tag: tuple[int, str]


def _dict_key() -> str:
    s = _Seg(_P(0.0, 0.0), 1)
    try:
        d = {s: 1}
        return f"stored {len(d)}"
    except TypeError:
        return "TypeError"


def _set_member() -> str:
    try:
        st = {_P(1.0, 2.0)}
        return f"stored {len(st)}"
    except TypeError:
        return "TypeError"


def _tuple_key() -> str:
    dd: dict[tuple[_P, int], str] = {}
    try:
        dd[(_P(1.0, 2.0), 3)] = "a"
        return f"stored {len(dd)}"
    except TypeError:
        return "TypeError"


def _hashed() -> str:
    try:
        return str(hash(_P(1.0, 2.0)))
    except TypeError:
        return "TypeError"


def test_unhashable_value_type() -> None:
    assert _dict_key() == "TypeError"
    assert _set_member() == "TypeError"
    assert _tuple_key() == "TypeError"
    assert _hashed() == "TypeError"
    empty: dict[_P, int] = {}
    assert len(empty) == 0 and _P(1.0, 2.0) in [_P(1.0, 2.0)]


def test_frozen_value_type_key() -> None:
    q = {_Q(1.0, (2, "a")): 5}
    assert q[_Q(1.0, (2, "a"))] == 5
    assert hash(_Q(1.0, (2, "a"))) == hash(_Q(1.0, (2, "a")))


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_unhashable_value_type, test_unhashable_value_type.__name__)
    registry.add_test_method(test_frozen_value_type_key, test_frozen_value_type_key.__name__)
