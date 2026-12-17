# natpy-test: kind=case expect=run
# summary: bytes and bytearray core operations
# exercises: collections.md §8

from __future__ import annotations
from test_registry import ITestRegistry


# ---- bytes_basic ----

data: bytes = b'AB\x00z'


def test_bytes_basic() -> None:
    assert len(data) == 4
    assert data[0] == 65
    assert data[1] == 66
    assert data[2] == 0
    assert data[3] == 122
    assert data[-1] == 122
    total = 0
    for byte in data:
        total += byte
    assert total == 65 + 66 + 0 + 122
    copy_data: bytes = bytes(data)
    assert len(copy_data) == 4
    assert copy_data[0] == 65
    from_iterable: bytes = bytes([1, 2, 3])
    assert len(from_iterable) == 3
    assert from_iterable[1] == 2
    empty: bytes = bytes()
    assert len(empty) == 0


# ---- bytearray_basic ----

ba: bytearray = bytearray()


def test_bytearray_basic() -> None:
    ba.append(10)
    ba.append(20)
    ba.append(30)
    assert len(ba) == 3
    assert ba[0] == 10
    assert ba[1] == 20
    assert ba[2] == 30
    assert ba[-1] == 30
    ba[1] = 99
    assert ba[1] == 99
    total = 0
    for b in ba:
        total += b
    assert total == 10 + 99 + 30
    copy_ba: bytearray = ba.copy()
    assert len(copy_ba) == 3
    copy_ba[0] = 255
    assert copy_ba[0] == 255
    assert ba[0] == 10
    from_iterable: bytearray = bytearray([1, 2, 3])
    assert len(from_iterable) == 3
    assert from_iterable[2] == 3


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_bytes_basic, test_bytes_basic.__name__)
    registry.add_test_method(test_bytearray_basic, test_bytearray_basic.__name__)
