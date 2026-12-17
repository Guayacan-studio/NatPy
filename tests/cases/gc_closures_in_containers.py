# natpy-test: kind=case expect=run
# summary: closures with different captures stored side by side in a list, a dict and a dataclass field survive
#   collections with their captured objects alive -- the collector ignores the non-reference words a callable keeps
#   where another callable keeps a reference
# exercises: memory-model.md §6, third_party/sgcl/SPEC.md §4.4

from __future__ import annotations
import gc
from dataclasses import dataclass
from typing import Callable
from test_registry import ITestRegistry


class Box:
    value: int

    def __init__(self, value: int) -> None:
        self.value = value


def _make_ref_closure(b: Box) -> Callable[[], int]:
    return lambda: b.value


def _make_int_closure(a: int, c: int) -> Callable[[], int]:
    return lambda: a + c


@dataclass
class Holder:
    fn: Callable[[], int]


def test_list_of_mixed_closures() -> None:
    fns: list[Callable[[], int]] = []
    fns.append(_make_ref_closure(Box(7)))
    for i in range(500):
        fns.append(_make_int_closure(0x123456789 + i, 0x55555))
        if i % 50 == 0:
            fns.append(_make_ref_closure(Box(i)))
    for _ in range(3):
        gc.collect()
    first = fns[0]
    assert first() == 7
    total = 0
    for f in fns:
        total += f()
    assert total > 0
    assert len(fns) == 511


def test_dict_and_fields_of_mixed_closures() -> None:
    table: dict[str, Callable[[], int]] = {}
    holders: list[Holder] = []
    for i in range(200):
        if i % 3 == 0:
            table["k" + str(i)] = _make_ref_closure(Box(i))
            holders.append(Holder(_make_ref_closure(Box(i * 2))))
        else:
            table["k" + str(i)] = _make_int_closure(i, 1 << 40)
            holders.append(Holder(_make_int_closure(i, 1 << 41)))
    for _ in range(3):
        gc.collect()
    f9 = table["k9"]
    f10 = table["k10"]
    assert f9() == 9
    assert f10() == 10 + (1 << 40)
    h9 = holders[9].fn
    h10 = holders[10].fn
    assert h9() == 18
    assert h10() == 10 + (1 << 41)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_list_of_mixed_closures, test_list_of_mixed_closures.__name__)
    registry.add_test_method(test_dict_and_fields_of_mixed_closures, test_dict_and_fields_of_mixed_closures.__name__)
