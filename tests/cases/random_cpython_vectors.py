# natpy-test: kind=case expect=run
# summary: random.Random against vectors computed by CPython 3.14: seeded streams (random, randint, randrange with
#          steps, getrandbits for k <= 63, uniform, choice), the seed forms (negative, 2**32 and 2**63 boundaries),
#          shuffle, both sample algorithms, choices (uniform, weights, cum_weights), randbytes for every length class,
#          getstate()/setstate() in CPython's tuple layout (round trip, cached gauss, validation) and the extra
#          distributions
# exercises: runtime/python/natpy_stdlib/random.py, runtime/include/natpy_rt/random.h
#
# The literals below are what a live CPython 3.14 computes for these exact calls; the harness oracle re-runs the
# file under CPython as well, so both sides must agree. `random()`/`getrandbits()` and everything built on them are
# integer arithmetic and bit-identical on every platform; the distribution functions that go through `log`/`exp`/
# `pow` are compared to 1e-12 because libm vendors may differ in the last ulp.

from __future__ import annotations
from random import Random
from test_registry import ITestRegistry


# ---- generated vectors: what CPython 3.14.0 computes ----
def test_seeded_stream_vectors() -> None:
    r: Random = Random(12345)
    assert r.random() == 0.41661987254534116
    assert r.random() == 0.010169169457068361
    assert r.randint(1, 100) == 39
    assert r.randint(1, 100) == 48
    assert r.randint(-50, 50) == -26
    assert r.randrange(10, 100, 7) == 38
    assert r.randrange(100, 10, -9) == 19
    assert r.randrange(1000) == 446
    assert r.getrandbits(1) == 0
    assert r.getrandbits(8) == 95
    assert r.getrandbits(31) == 266861098
    assert r.getrandbits(32) == 3754550193
    assert r.getrandbits(33) == 1859447115
    assert r.getrandbits(47) == 88272581976100
    assert r.getrandbits(63) == 5642576052520863625
    assert r.getrandbits(0) == 0
    assert r.uniform(2.0, 5.0) == 3.659663256707989
    population: list[int] = list(range(50))
    assert r.choice(population) == 22
    assert r.choice(population) == 47
    assert r.choice(['a', 'b', 'c']) == 'c'


def test_seed_forms() -> None:
    assert Random(0).random() == 0.8444218515250481
    assert Random(1).random() == 0.13436424411240122
    assert Random(-5).random() == 0.6229016948897019
    assert Random(5).random() == 0.6229016948897019
    assert Random(2147483648).random() == 0.3387958510019964
    assert Random(4294967296).random() == 0.11299430095636409
    assert Random(4294967299).random() == 0.9513481117333386
    assert Random(1099511627779).random() == 0.21978710637116716
    assert Random(4611686018427387904).random() == 0.21122940420330605
    assert Random(9223372036854775807).random() == 0.3166448820870279
    assert Random(-9223372036854775807).random() == 0.3166448820870279
    assert Random(99999999999).random() == 0.9663222960108171
    assert Random(-5).getrandbits(32) == Random(5).getrandbits(32)
    r: Random = Random(5)
    first: float = r.random()
    r.seed(5)
    assert r.random() == first


def test_shuffle_vectors() -> None:
    r7: Random = Random(7)
    xs7: list[int] = list(range(10))
    r7.shuffle(xs7)
    assert xs7 == [8, 3, 1, 4, 7, 0, 9, 6, 2, 5]
    r8: Random = Random(8)
    xs8: list[int] = list(range(1))
    r8.shuffle(xs8)
    assert xs8 == [0]
    r9: Random = Random(9)
    xs9: list[int] = list(range(2))
    r9.shuffle(xs9)
    assert xs9 == [0, 1]
    r10: Random = Random(10)
    xs10: list[int] = list(range(30))
    r10.shuffle(xs10)
    assert xs10 == [7, 17, 22, 4, 20, 9, 27, 12, 2, 23, 24, 19, 11, 3, 25, 10, 21, 16, 28, 5, 8, 26, 14, 6, 0, 29, 15, 13, 1, 18]
    r11: Random = Random(11)
    xs11: list[int] = list(range(100))
    r11.shuffle(xs11)
    assert xs11 == [82, 72, 51, 58, 54, 47, 49, 87, 69, 53, 90, 37, 52, 27, 28, 34, 19, 9, 62, 10, 73, 21, 39, 48, 84, 2, 46, 91, 22, 86, 15, 81, 33, 13, 74, 44, 43, 70, 88, 55, 64, 6, 36, 98, 94, 61, 32, 14, 79, 16, 45, 77, 35, 26, 17, 66, 63, 89, 42, 0, 31, 83, 40, 29, 25, 56, 41, 97, 3, 30, 93, 4, 7, 8, 67, 1, 20, 85, 50, 76, 5, 68, 11, 18, 38, 96, 12, 92, 78, 80, 60, 95, 23, 24, 75, 65, 99, 59, 71, 57]


def test_sample_vectors() -> None:
    rs99: Random = Random(99)
    ps99: list[int] = list(range(100))
    assert rs99.sample(ps99, 5) == [51, 48, 25, 76, 22]
    assert rs99.random() == 0.23026272839629136
    rs100: Random = Random(100)
    ps100: list[int] = list(range(10))
    assert rs100.sample(ps100, 10) == [2, 7, 8, 6, 1, 3, 9, 5, 0, 4]
    assert rs100.random() == 0.08015370917850195
    rs101: Random = Random(101)
    ps101: list[int] = list(range(1000))
    assert rs101.sample(ps101, 40) == [595, 867, 199, 930, 988, 552, 946, 367, 478, 49, 679, 515, 219, 616, 227, 939, 295, 497, 709, 801, 217, 336, 994, 448, 72, 261, 197, 164, 90, 455, 788, 550, 375, 196, 483, 805, 333, 244, 652, 810]
    assert rs101.random() == 0.4038943307273243
    rs102: Random = Random(102)
    ps102: list[int] = list(range(30))
    assert rs102.sample(ps102, 6) == [4, 21, 19, 11, 5, 17]
    assert rs102.random() == 0.7125069473752076
    rs103: Random = Random(103)
    ps103: list[int] = list(range(5000))
    assert rs103.sample(ps103, 3) == [3737, 1760, 639]
    assert rs103.random() == 0.9123661339487376
    rs104: Random = Random(104)
    ps104: list[int] = list(range(400))
    assert rs104.sample(ps104, 100) == [10, 101, 374, 394, 116, 200, 169, 3, 365, 64, 8, 85, 53, 75, 60, 39, 335, 168, 188, 330, 31, 103, 297, 131, 396, 165, 318, 87, 321, 153, 209, 20, 238, 228, 274, 124, 132, 92, 291, 368, 51, 19, 306, 63, 83, 129, 287, 212, 175, 36, 179, 319, 277, 102, 48, 360, 341, 236, 280, 244, 323, 67, 112, 76, 91, 267, 93, 344, 275, 193, 16, 74, 342, 82, 108, 348, 226, 43, 379, 78, 350, 5, 66, 364, 356, 37, 241, 353, 213, 343, 340, 273, 96, 220, 158, 13, 12, 248, 265, 334]
    assert rs104.random() == 0.713946444792206
    rs105: Random = Random(105)
    ps105: list[int] = list(range(7))
    assert rs105.sample(ps105, 0) == []
    assert rs105.random() == 0.8780993490764925


def test_choices_vectors() -> None:
    pop: list[str] = ['a', 'b', 'c', 'd']
    r: Random = Random(5)
    assert r.choices(pop, k=8) == ['c', 'c', 'd', 'd', 'c', 'd', 'a', 'b']
    assert r.choices(pop) == ['d']
    assert r.choices(pop, [1.0, 3.0, 0.5, 2.0], k=10) == ['c', 'd', 'a', 'b', 'b', 'b', 'b', 'a', 'b', 'b']
    assert r.choices(pop, cum_weights=[1.0, 1.5, 4.5, 5.0], k=10) == ['d', 'c', 'a', 'c', 'a', 'c', 'a', 'a', 'c', 'b']
    assert r.random() == 0.21548116922473226


def test_randbytes_vectors() -> None:
    r: Random = Random(2024)
    assert r.randbytes(0).hex() == ''
    assert r.randbytes(1).hex() == '78'
    assert r.randbytes(3).hex() == '49842e'
    assert r.randbytes(4).hex() == '5c876fba'
    assert r.randbytes(5).hex() == '3cee0e944d'
    assert r.randbytes(7).hex() == 'c46b4033fa25e3'
    assert r.randbytes(8).hex() == '1e4538b9d790fb68'
    assert r.randbytes(13).hex() == 'c1fad8c1630a74b72b4e35c243'
    assert r.randbytes(16).hex() == '00847e88d63dc33ea895daa2795905d0'
    assert r.randbytes(100).hex() == '56d738bce7ad907f370aab5a0698766ae20dff86366c4eba2a539b9d708797f64a2ed7377b4e3d4f6490388b18433db4a5848a544b2bf48418b61d13066a3abb775f3dc611ece9ffa47ffadd8470d53484e370b0bec8a9c09fc149baf0caf177d836b7ec'
    assert r.random() == 0.7090348812304769


def test_getstate_layout() -> None:
    r: Random = Random(2468)
    state = r.getstate()
    assert state[0] == 3
    assert len(state[1]) == 625
    assert state[1][0] == 2147483648
    assert state[1][1] == 2586712973
    assert state[1][2] == 2868315296
    assert state[1][311] == 1152795832
    assert state[1][623] == 3412657567
    assert state[1][624] == 624
    assert state[2] is None
    total: int = 0
    i: int = 0
    while i < 624:
        total += state[1][i]
        i += 1
    assert total == 1333725540034
    for _ in range(700):
        r.random()
    state2 = r.getstate()
    assert state2[1][0] == 2077047086
    assert state2[1][1] == 3586907023
    assert state2[1][311] == 2038667054
    assert state2[1][623] == 1867628490
    assert state2[1][624] == 152


def test_setstate_round_trip() -> None:
    r: Random = Random(77)
    for _ in range(10):
        r.random()
    saved = r.getstate()
    expected_random: float = r.random()
    expected_bits: int = r.getrandbits(40)
    expected_pick: int = r.randrange(1000)
    assert expected_random == 0.5006197765650313
    assert expected_bits == 308598205581
    assert expected_pick == 29
    r.setstate(saved)
    assert r.random() == expected_random
    assert r.getrandbits(40) == expected_bits
    assert r.randrange(1000) == expected_pick
    other: Random = Random(1)
    other.setstate(saved)
    assert other.random() == expected_random
    assert other.getrandbits(40) == expected_bits


def test_setstate_keeps_the_cached_gauss() -> None:
    r: Random = Random(31)
    first: float = r.gauss(0.0, 1.0)
    assert abs(first - 0.48687696088608556) < 1e-12
    state = r.getstate()
    assert state[2] is not None
    cached: float | None = state[2]
    assert cached is not None and abs(cached - 0.03763554857818757) < 1e-12
    second: float = r.gauss(0.0, 1.0)
    r.setstate(state)
    assert r.gauss(0.0, 1.0) == second
    r.setstate(state)
    assert r.getstate()[2] == state[2]


def test_setstate_validation() -> None:
    r: Random = Random(3)
    nothing: float | None = None
    good = r.getstate()
    candidate_size: tuple[int, tuple[int, ...], float | None] = (3, tuple([1, 2, 3]), nothing)
    wrong_size: bool = False
    try:
        r.setstate(candidate_size)
    except ValueError:
        wrong_size = True
    assert wrong_size
    candidate_version: tuple[int, tuple[int, ...], float | None] = (1, good[1], nothing)
    bad_version: bool = False
    try:
        r.setstate(candidate_version)
    except ValueError:
        bad_version = True
    assert bad_version
    words: list[int] = []
    for w in good[1]:
        words.append(w)
    words[624] = 625
    candidate_index: tuple[int, tuple[int, ...], float | None] = (3, tuple(words), nothing)
    bad_index: bool = False
    try:
        r.setstate(candidate_index)
    except ValueError:
        bad_index = True
    assert bad_index
    words[624] = 624
    words[5] = -1
    candidate_negative: tuple[int, tuple[int, ...], float | None] = (3, tuple(words), nothing)
    negative: bool = False
    try:
        r.setstate(candidate_negative)
    except OverflowError:
        negative = True
    assert negative
    # a failed setstate leaves the generator usable and untouched
    assert r.getstate() == good


def test_distribution_vectors() -> None:
    r: Random = Random(3)
    assert abs(r.triangular() - 0.34493813002616236) < 1e-12
    assert abs(r.triangular(0.0, 10.0, 3.0) - 4.351641457088319) < 1e-12
    assert abs(r.triangular(5.0, 5.0, 5.0) - 5.0) < 1e-12
    assert abs(r.expovariate(2.0) - 0.4630695826872129) < 1e-12
    assert abs(r.normalvariate(0.0, 1.0) - 0.2308007850995592) < 1e-12
    assert abs(r.normalvariate(10.0, 3.0) - 8.382454362900294) < 1e-12
    assert abs(r.lognormvariate(0.0, 0.5) - 1.7352359813872729) < 1e-12
    assert abs(r.paretovariate(3.0) - 1.4045102953734896) < 1e-12
    assert abs(r.weibullvariate(1.0, 2.0) - 0.4040351436688251) < 1e-12
    assert r.random() == 0.6348606582851885



def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_seeded_stream_vectors, test_seeded_stream_vectors.__name__)
    registry.add_test_method(test_seed_forms, test_seed_forms.__name__)
    registry.add_test_method(test_shuffle_vectors, test_shuffle_vectors.__name__)
    registry.add_test_method(test_sample_vectors, test_sample_vectors.__name__)
    registry.add_test_method(test_choices_vectors, test_choices_vectors.__name__)
    registry.add_test_method(test_randbytes_vectors, test_randbytes_vectors.__name__)
    registry.add_test_method(test_getstate_layout, test_getstate_layout.__name__)
    registry.add_test_method(test_setstate_round_trip, test_setstate_round_trip.__name__)
    registry.add_test_method(test_setstate_keeps_the_cached_gauss, test_setstate_keeps_the_cached_gauss.__name__)
    registry.add_test_method(test_setstate_validation, test_setstate_validation.__name__)
    registry.add_test_method(test_distribution_vectors, test_distribution_vectors.__name__)
