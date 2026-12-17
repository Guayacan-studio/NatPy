# natpy-test: kind=case expect=run
# summary: a runtime-indexed `T[i]` of a homogeneous constexpr `Final` tuple reads its `std::array` companion --
#   negative and out-of-range indices keep CPython's `IndexError`, a `for i in range(len(T))` index that the body
#   never rebinds is check-free and one the body reassigns keeps the check; a heterogeneous tuple, a tuple of
#   tuples, a generic function and a tuple local that shadows the constant behave as before
# exercises: 03-semantics/modules.md, 02-runtime-library/tuple.md
from __future__ import annotations

from typing import Final

from test_registry import ITestRegistry

_BEAM: Final = ((0.0, 1.0), (0.5, 0.25), (1.0, 0.0), (0.5, -0.25))
_SCALES: Final = (1.5, 2.5, 4.0)
_PRIMES: Final = (2, 3, 5, 7, 11, 13, 17, 19, 23, 29)
_MIXED: Final = (1, 2.5, True)
_ONE: Final = (9,)


def prime_at(i: int) -> int:
    return _PRIMES[i]


def beam_y(i: int) -> float:
    return _BEAM[i][1]


def scale_at[T](tag: T, i: int) -> float:
    return _SCALES[i]


def mixed_at(i: int) -> str:
    return str(_MIXED[i])


def caught_prime(i: int) -> int:
    try:
        return _PRIMES[i]
    except IndexError as e:
        assert str(e) == "tuple index out of range"
        return -1


def sum_all() -> int:
    total = 0
    for i in range(len(_PRIMES)):
        total += _PRIMES[i]
    return total


def sum_literal_bound() -> int:
    total = 0
    for i in range(10):
        total += _PRIMES[i]
    return total


def sum_stepped() -> int:
    total = 0
    for i in range(1, len(_PRIMES), 3):
        total += _PRIMES[i]
    return total


def sum_beam_x() -> float:
    total = 0.0
    for i in range(len(_BEAM)):
        total += _BEAM[i][0] * _SCALES[i % 3]
    return total


def reassigned_in_body() -> int:
    # `i` is reassigned in the body, so the index stays checked and the last access raises.
    total = 0
    for i in range(len(_PRIMES)):
        total += _PRIMES[i]
        i += 10
        if i > 100:
            break
    return total


def reassigned_then_read() -> int:
    caught = 0
    for i in range(len(_SCALES)):
        i = i + 5
        try:
            _SCALES[i]
        except IndexError:
            caught += 1
    return caught


def bigger_bound_than_tuple() -> int:
    # The range outruns the tuple: the check must remain and fire.
    total = 0
    try:
        for i in range(len(_PRIMES) + 1):
            total += _PRIMES[i]
    except IndexError:
        total = -total
    return total


def literal_bound_too_big() -> int:
    total = 0
    try:
        for i in range(11):
            total += _PRIMES[i]
    except IndexError:
        total += 1000
    return total


def shadowed_by_local() -> int:
    _PRIMES = (100, 200)  # noqa: N806 -- a local tuple, indexed at runtime like any tuple
    n = 1
    return _PRIMES[n]


def shadowed_by_param(_SCALES: tuple[float, float], i: int) -> float:  # noqa: N803
    return _SCALES[i]


def nested_loop_rebinding() -> int:
    total = 0
    for i in range(len(_PRIMES)):
        for i in range(2):
            total += _PRIMES[i]
    return total


def while_index(n: int) -> int:
    i = 0
    total = 0
    while i < n:
        total += _PRIMES[i]
        i += 1
    return total


def lambda_reads_index() -> int:
    total = 0
    for i in range(len(_PRIMES)):
        f = lambda: _PRIMES[i]
        total += f()
    return total


def test_runtime_and_negative() -> None:
    assert prime_at(0) == 2
    assert prime_at(9) == 29
    assert prime_at(-1) == 29
    assert prime_at(-10) == 2
    assert beam_y(1) == 0.25
    assert beam_y(-1) == -0.25
    assert _PRIMES[3] == 7
    assert _PRIMES[-2] == 23
    assert _ONE[0] == 9
    n = 0
    assert _ONE[n] == 9
    assert _ONE[-1] == 9


def test_out_of_range() -> None:
    assert caught_prime(10) == -1
    assert caught_prime(-11) == -1
    assert caught_prime(9) == 29
    for bad in (10, 11, 100, -11, -12):
        raised = False
        try:
            prime_at(bad)
        except IndexError as e:
            raised = True
            assert str(e) == "tuple index out of range"
        assert raised
    raised = False
    try:
        beam_y(4)
    except IndexError:
        raised = True
    assert raised


def test_loops() -> None:
    assert sum_all() == 129
    assert sum_literal_bound() == 129
    assert sum_stepped() == 3 + 11 + 19
    assert sum_beam_x() == 0.0 * 1.5 + 0.5 * 2.5 + 1.0 * 4.0 + 0.5 * 1.5
    assert lambda_reads_index() == 129


def test_checked_when_index_is_reassigned_or_bound_too_big() -> None:
    assert reassigned_in_body() == 129
    assert reassigned_then_read() == 3
    assert bigger_bound_than_tuple() == -129
    assert literal_bound_too_big() == 129 + 1000


def test_heterogeneous_and_shadowing() -> None:
    assert mixed_at(0) == "1"
    assert mixed_at(1) == "2.5"
    assert mixed_at(-1) == "True"
    raised = False
    try:
        mixed_at(3)
    except IndexError:
        raised = True
    assert raised
    assert shadowed_by_local() == 200
    assert shadowed_by_param((7.0, 8.0), 1) == 8.0
    assert shadowed_by_param((7.0, 8.0), -2) == 7.0


def test_generic_and_nested_rebinding() -> None:
    assert scale_at("x", 0) == 1.5
    assert scale_at(3, -1) == 4.0
    assert scale_at(2.5, 1) == 2.5
    raised = False
    try:
        scale_at("y", 3)
    except IndexError:
        raised = True
    assert raised
    assert nested_loop_rebinding() == 10 * (2 + 3)
    assert while_index(4) == 2 + 3 + 5 + 7
    raised = False
    try:
        while_index(11)
    except IndexError:
        raised = True
    assert raised


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_runtime_and_negative, test_runtime_and_negative.__name__)
    registry.add_test_method(test_out_of_range, test_out_of_range.__name__)
    registry.add_test_method(test_loops, test_loops.__name__)
    registry.add_test_method(
        test_checked_when_index_is_reassigned_or_bound_too_big,
        test_checked_when_index_is_reassigned_or_bound_too_big.__name__,
    )
    registry.add_test_method(test_heterogeneous_and_shadowing, test_heterogeneous_and_shadowing.__name__)
    registry.add_test_method(test_generic_and_nested_rebinding, test_generic_and_nested_rebinding.__name__)
