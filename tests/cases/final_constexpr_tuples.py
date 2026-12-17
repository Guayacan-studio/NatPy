# natpy-test: kind=case expect=run
# summary: module-level `Final` tuples of int/float/bool literals (nested too) and the `len(...)` of them are
#   compile-time constants -- an `inline constexpr`, no runtime construction -- and still behave as the tuples
#   they are: runtime indexing (negative and out of range), iteration, `in`, `==`, hash, repr, unpacking, as a
#   parameter default and in `Final` arithmetic (`len(A) * len(B)`, `len(A) - 1`)
# exercises: 03-semantics/modules.md, 02-runtime-library/tuple.md, 03-semantics/control-flow.md
from __future__ import annotations

from typing import Final

from test_registry import ITestRegistry

_STATIONS: Final = ((-1.0, 0.0), (-0.45, 1.0), (0.45, 1.0), (1.0, 0.0))
_CROSS: Final = ((0.0, 1.0), (1.0, 0.0), (0.0, -1.0))
_INTS: Final[tuple[int, int, int, int]] = (3, -4, 5, 6)
_FLAGS: Final = (True, False, True)
_MIXED: Final = (1, 2.5, True)
_NESTED: Final = ((1, 2.5), (3, 4.5), (5, 6.5))
_SINGLE: Final = (7,)
_ORIGIN: Final = (0.0, 0.0)

VERTS: Final = len(_STATIONS) * len(_CROSS)
LAST: Final = len(_STATIONS) - 1
TOTAL: Final = VERTS * 2 + len(_FLAGS) + len(_SINGLE)
NEG_LEN: Final = -len(_INTS)


def vertex_count(n: int = VERTS) -> int:
    return n


def last_index(i: int = LAST) -> int:
    return i


def dist2(p: tuple[float, float] = _ORIGIN) -> float:
    return p[0] * p[0] + p[1] * p[1]


def station_x(i: int) -> float:
    return _STATIONS[i][0]


def int_at(i: int) -> int:
    return _INTS[i]


def int_at_checked(i: int) -> int:
    try:
        return _INTS[i]
    except IndexError:
        return -999


def test_len_folding() -> None:
    assert VERTS == 12
    assert LAST == 3
    assert TOTAL == 12 * 2 + 3 + 1
    assert NEG_LEN == -4
    assert len(_STATIONS) == 4
    assert len(_NESTED[0]) == 2


def test_defaults() -> None:
    assert vertex_count() == 12
    assert vertex_count(5) == 5
    assert last_index() == 3
    assert dist2() == 0.0
    assert dist2((3.0, 4.0)) == 25.0
    assert dist2(_STATIONS[3]) == 1.0


def test_runtime_index() -> None:
    assert station_x(0) == -1.0
    assert station_x(1) == -0.45
    assert station_x(-1) == 1.0
    assert station_x(-4) == -1.0
    assert int_at(0) == 3
    assert int_at(1) == -4
    assert int_at(-1) == 6
    assert int_at(-4) == 3
    assert int_at_checked(4) == -999
    assert int_at_checked(-5) == -999
    assert int_at_checked(2) == 5
    total = 0
    for i in range(len(_INTS)):
        total += _INTS[i]
    assert total == 10
    flags = 0
    for i in range(len(_FLAGS)):
        if _FLAGS[i]:
            flags += 1
    assert flags == 2


def test_index_error_text() -> None:
    caught = False
    try:
        int_at(9)
    except IndexError as e:
        caught = True
        assert str(e) == "tuple index out of range"
    assert caught


def test_iteration() -> None:
    xs = 0.0
    ys = 0.0
    for x, y in _STATIONS:
        xs += x
        ys += y
    assert xs == 0.0
    assert ys == 2.0
    n = 0
    for _ in _CROSS:
        n += 1
    assert n == 3
    assert sum(_INTS) == 10
    assert [a for a, _b in _NESTED] == [1, 3, 5]
    assert max(_INTS) == 6


def test_membership_and_equality() -> None:
    assert (1.0, 0.0) in _STATIONS
    assert (0.5, 0.5) not in _STATIONS
    assert 5 in _INTS
    assert 9 not in _INTS
    assert _INTS == (3, -4, 5, 6)
    assert _INTS != (3, -4, 5, 7)
    assert _STATIONS[0] == (-1.0, 0.0)
    assert _FLAGS == (True, False, True)
    assert _MIXED == (1, 2.5, True)
    assert _SINGLE == (7,)


def test_hash_and_repr() -> None:
    assert hash(_INTS) == hash((3, -4, 5, 6))
    assert hash(_STATIONS[1]) == hash((-0.45, 1.0))
    assert repr(_INTS) == "(3, -4, 5, 6)"
    assert repr(_STATIONS[1]) == "(-0.45, 1.0)"
    assert repr(_FLAGS) == "(True, False, True)"
    assert repr(_SINGLE) == "(7,)"
    assert repr(_NESTED) == "((1, 2.5), (3, 4.5), (5, 6.5))"


def test_unpacking() -> None:
    a, b, c, d = _INTS
    assert (a, b, c, d) == (3, -4, 5, 6)
    first, *rest = _INTS
    assert first == 3
    assert rest == [-4, 5, 6]
    (x0, y0), (x1, y1), *_more = _STATIONS
    assert x0 == -1.0 and y0 == 0.0
    assert x1 == -0.45 and y1 == 1.0
    i, f, flag = _MIXED
    assert i == 1 and f == 2.5 and flag


def test_copy_and_arithmetic() -> None:
    copy = _INTS
    assert copy == _INTS
    assert _INTS[1:3] == (-4, 5)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_len_folding, test_len_folding.__name__)
    registry.add_test_method(test_defaults, test_defaults.__name__)
    registry.add_test_method(test_runtime_index, test_runtime_index.__name__)
    registry.add_test_method(test_index_error_text, test_index_error_text.__name__)
    registry.add_test_method(test_iteration, test_iteration.__name__)
    registry.add_test_method(test_membership_and_equality, test_membership_and_equality.__name__)
    registry.add_test_method(test_hash_and_repr, test_hash_and_repr.__name__)
    registry.add_test_method(test_unpacking, test_unpacking.__name__)
    registry.add_test_method(test_copy_and_arithmetic, test_copy_and_arithmetic.__name__)
