# natpy-test: kind=case expect=run
# summary: assigning a field of a @value_type where it lives -- in an object, a list element, a dict value, nested in
#   another value -- plain, augmented, unpacked, with the element's index evaluated once and its errors raised
# exercises: 01-type-system/value-vs-reference.md §2c

from __future__ import annotations

from dataclasses import dataclass, field

from natpy import value_type

from test_registry import ITestRegistry


@value_type
@dataclass
class In:
    k: int


@value_type
@dataclass
class P:
    x: int
    s: str = "a"
    inner: In = field(default_factory=lambda: In(1))


class Holder:
    p: P
    ps: list[P]

    def __init__(self) -> None:
        self.p = P(1)
        self.ps = [P(7), P(8)]


def idx(log: list[int], i: int) -> int:
    log.append(i)
    return i


def test_fields_of_objects() -> None:
    h = Holder()
    h.p.x = 5
    h.p.x += 1
    h.p.inner.k = 4
    assert (h.p.x, h.p.inner.k) == (6, 4)
    h.ps[1].x = 11
    h.ps[0].s, h.ps[0].x = "t", 3
    assert (h.ps[1].x, h.ps[0].s, h.ps[0].x) == (11, "t", 3)
    q = P(1)
    q.x = 9
    assert q.x == 9


def test_list_elements() -> None:
    ps = [P(1), P(2)]
    ps[0].x = 30
    ps[1].x += 1
    ps[-1].s = "zz" + ps[0].s
    ps[0].s += "!"
    ps[0].inner.k = 9
    ps[1].inner.k += 9
    assert ps == [P(30, "a!", In(9)), P(3, "zza", In(10))]
    log: list[int] = []
    ps[idx(log, 1)].x += ps[0].x
    assert (ps[1].x, log) == (33, [1])
    nested = [[P(1)], [P(2)]]
    nested[1][0].x = 77
    assert nested[1][0].x == 77
    try:
        ps[5].x = 1
        assert False
    except IndexError as e:
        assert str(e) == "list index out of range"


def test_dict_values() -> None:
    d = {"a": P(1), "b": P(2)}
    d["a"].x = 4
    d["b"].x *= 5
    assert (d["a"].x, d["b"].x) == (4, 10)
    try:
        d["q"].x = 1
        assert False
    except KeyError as e:
        assert str(e) == "'q'"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_fields_of_objects, test_fields_of_objects.__name__)
    registry.add_test_method(test_list_elements, test_list_elements.__name__)
    registry.add_test_method(test_dict_values, test_dict_values.__name__)
