# natpy-test: kind=native-only expect=run
# summary: random.Random class invariants (independent streams, ranges, shuffle/sample multisets) plus the
#   NatPy-only boundary of getrandbits
# exercises: docs/05-stdlib/modules.md `random` row
#
# `native-only` because `getrandbits(64)` raises `ValueError` here (NatPy's `int` is a signed 64-bit integer, so no
# `k` above 63 can yield a guaranteed non-negative result) while CPython's arbitrary-precision `int` returns a
# value: the boundary has no CPython counterpart. The exact-value assertions against CPython live in
# `random_cpython_vectors.py` and `random_wave1.py`; this file checks invariants only.

from __future__ import annotations
from random import Random
import random
from typing import Sequence

SAMPLES: int = 300


def test_independent_and_reproducible_streams() -> None:
    r1: Random = Random(1)
    r2: Random = Random(2)
    differs: bool = False
    i: int = 0
    while i < 50:
        if r1.random() != r2.random():
            differs = True
        i += 1
    assert differs

    r3: Random = Random(777)
    r4: Random = Random(777)
    same: bool = True
    i = 0
    while i < 50:
        if r3.randint(0, 1000000) != r4.randint(0, 1000000):
            same = False
        i += 1
    assert same

    # Reseeding an existing instance resets its stream deterministically too.
    r3.seed(777)
    r4.seed(777)
    same2: bool = True
    i = 0
    while i < 50:
        if r3.random() != r4.random():
            same2 = False
        i += 1
    assert same2


def test_randrange_forms() -> None:
    r: Random = Random(5)
    i: int = 0
    while i < SAMPLES:
        v1: int = r.randrange(10)
        assert v1 >= 0
        assert v1 < 10

        v2: int = r.randrange(5, 15)
        assert v2 >= 5
        assert v2 < 15

        v3: int = r.randrange(0, 20, 2)
        assert v3 >= 0
        assert v3 < 20
        assert v3 % 2 == 0

        v4: int = r.randrange(20, 0, -3)
        assert v4 <= 20
        assert v4 > 0
        assert (20 - v4) % 3 == 0

        i += 1

    only: int = r.randrange(5, 6)
    assert only == 5

    threw: bool = False
    try:
        r.randrange(5, 5)
    except ValueError:
        threw = True
    assert threw

    threw_zero_step: bool = False
    try:
        r.randrange(0, 10, 0)
    except ValueError:
        threw_zero_step = True
    assert threw_zero_step


def test_choices_uniform_and_weighted() -> None:
    r: Random = Random(11)
    pop: list[int] = [1, 2, 3, 4, 5]
    pop_seq: Sequence[int] = pop

    picked: list[int] = r.choices(pop_seq, k=200)
    assert len(picked) == 200
    i: int = 0
    while i < len(picked):
        assert picked[i] in pop
        i += 1

    weights: list[float] = [0.0, 0.0, 0.0, 0.0, 1.0]
    weights_seq: Sequence[float] = weights
    picked_w: list[int] = r.choices(pop_seq, weights_seq, k=100)
    assert len(picked_w) == 100
    i = 0
    while i < len(picked_w):
        assert picked_w[i] == 5
        i += 1

    threw: bool = False
    try:
        r.choices(pop_seq, [1.0, 2.0], k=1)
    except ValueError:
        threw = True
    assert threw


def test_shuffle_preserves_multiset() -> None:
    r: Random = Random(21)
    original: list[int] = []
    i: int = 0
    while i < 30:
        original.append(i)
        i += 1
    shuffled: list[int] = []
    for x in original:
        shuffled.append(x)
    r.shuffle(shuffled)

    assert len(shuffled) == len(original)
    i = 0
    while i < len(original):
        assert original[i] in shuffled
        i += 1

    changed: bool = False
    i = 0
    while i < len(original):
        if original[i] != shuffled[i]:
            changed = True
        i += 1
    assert changed


def test_sample_without_replacement() -> None:
    r: Random = Random(31)
    pop: list[int] = []
    i: int = 0
    while i < 20:
        pop.append(i)
        i += 1
    pop_seq: Sequence[int] = pop

    picked: list[int] = r.sample(pop_seq, 7)
    assert len(picked) == 7
    j: int = 0
    while j < len(picked):
        k: int = j + 1
        while k < len(picked):
            assert picked[j] != picked[k]
            k += 1
        assert picked[j] in pop
        j += 1

    threw: bool = False
    try:
        r.sample(pop_seq, 21)
    except ValueError:
        threw = True
    assert threw


def test_getrandbits_range_and_bounds() -> None:
    r: Random = Random(41)
    small_ks: list[int] = [0, 1, 8, 16, 32]
    for k in small_ks:
        bound: int = 1 if k == 0 else (1 << k)
        i: int = 0
        while i < 50:
            v: int = r.getrandbits(k)
            assert v >= 0
            assert v < bound
            i += 1

    i = 0
    while i < 50:
        v63: int = r.getrandbits(63)
        assert v63 >= 0
        i += 1

    threw_neg: bool = False
    try:
        r.getrandbits(-1)
    except ValueError:
        threw_neg = True
    assert threw_neg

    threw_64: bool = False
    try:
        r.getrandbits(64)
    except ValueError:
        threw_64 = True
    assert threw_64


def test_gauss_spread() -> None:
    r: Random = Random(51)
    n: int = 1000
    total: float = 0.0
    i: int = 0
    while i < n:
        total += r.gauss(10.0, 2.0)
        i += 1
    mean: float = total / n
    assert mean > 9.0
    assert mean < 11.0


def test_randbytes_length_and_range() -> None:
    r: Random = Random(61)
    b: bytes = r.randbytes(16)
    assert len(b) == 16
    i: int = 0
    while i < len(b):
        assert b[i] >= 0
        assert b[i] <= 255
        i += 1


def test_module_level_new_functions() -> None:
    random.seed(71)

    v: int = random.randrange(100)
    assert v >= 0
    assert v < 100

    pop: list[int] = [1, 2, 3]
    pop_seq: Sequence[int] = pop
    chosen: list[int] = random.choices(pop_seq, k=10)
    assert len(chosen) == 10

    seq: list[int] = [1, 2, 3, 4, 5]
    random.shuffle(seq)
    assert len(seq) == 5

    sampled: list[int] = random.sample(pop_seq, 2)
    assert len(sampled) == 2

    bits: int = random.getrandbits(10)
    assert bits >= 0
    assert bits < 1024

    g: float = random.gauss(0.0, 1.0)
    assert g > -100.0
    assert g < 100.0

    rb: bytes = random.randbytes(8)
    assert len(rb) == 8


def __main__() -> int:
    test_independent_and_reproducible_streams()
    test_randrange_forms()
    test_choices_uniform_and_weighted()
    test_shuffle_preserves_multiset()
    test_sample_without_replacement()
    test_getrandbits_range_and_bounds()
    test_gauss_spread()
    test_randbytes_length_and_range()
    test_module_level_new_functions()
    return 0
