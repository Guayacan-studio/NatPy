# natpy-test: kind=case expect=run
# summary: random module-level convenience functions (Wave 1), including
#   exact-value bit-compatibility assertions against the real CPython
#   `_random`/Mersenne-Twister core (see runtime/include/natpy_rt/random.h
#   and runtime/python/natpy_stdlib/random.py for the full feasibility
#   record and per-method accounting).
# exercises: runtime/python/natpy_stdlib/random.py

from __future__ import annotations
import math
import random
from test_registry import ITestRegistry
from typing import Sequence

SAMPLES: int = 2000


# ---- random_exact_bitcompat ----
#
# These assertions were NOT hand-computed against a separate CPython run and
# then hardcoded as "the answer" -- the constants below *are* what real
# CPython 3.14.6 computes for these exact seed/call sequences (verified via
# `python3 -c "import random; random.seed(...); ..."` while implementing
# this), and the harness's own oracle re-runs this same source file under a
# live `python3` per docs/04-compiler-internals/testing.md §4.1, so both
# sides are already required to agree. Pinning the literal here additionally
# makes the natpy-side compiled binary's output independently checkable
# without needing the oracle at all -- if NatPy's Mersenne Twister core or
# `random.py`'s algorithm layer ever drifts from CPython's, this assertion
# fails on its own, not just the oracle diff.
#
# `gauss()` is the one exception to the bit-exact claim above: unlike the
# integer MT core (random()/getrandbits()/randint()/etc., all pure integer
# bit-twiddling, and thus genuinely bit-identical on every platform) and
# uniform()'s plain IEEE-754 `a + (b - a) * random()` (correctly-rounded
# +/-/* are mandated by IEEE 754 on every conforming platform), gauss() runs
# a Box-Muller transform through `cos`/`sin`/`sqrt`/`log`. `sqrt` is the only
# one of those IEEE-754 requires to be correctly rounded; `cos`/`sin`/`log`
# are not, so libm vendors are free to (and do) disagree in the last ULP --
# this is the well known "table-maker's dilemma" for transcendental
# functions. Verified empirically on real Windows CPython 3.13 (MSC-built,
# ucrt libm): `random.seed(5005); random.gauss(0.0, 1.0)` returns
# 0.07414590040180019 there vs 0.0741459004018002 on macOS/Linux (glibc /
# Apple libm) for the exact same seed and call sequence -- a genuine 1-ULP
# `cos()` divergence (confirmed by decomposing the Box-Muller formula: the
# `x2pi`/`g2rad` intermediates agree bit-for-bit across platforms; only
# `cos(x2pi) * g2rad`, i.e. the `cos()` call itself, differs). So gauss()'s
# expected values below are checked with a tolerance loose enough to absorb
# libm-level ULP drift but tight enough to still catch a genuinely wrong
# algorithm (e.g. a swapped sin/cos, a missing factor of 2, wrong log base).


def test_random_exact_bitcompat() -> None:
    random.seed(42)
    assert random.random() == 0.6394267984578837
    assert random.getrandbits(10) == 25
    assert random.getrandbits(40) == 303832645883
    assert random.getrandbits(63) == 2058755736454904720

    random.seed(1234)
    assert random.randint(5, 10) == 8
    assert random.randint(5, 10) == 5

    random.seed(7)
    assert random.uniform(2.0, 9.0) == 4.2668293538321365

    random.seed(1001)
    assert random.randrange(10) == 0
    assert random.randrange(5, 15) == 8
    assert random.randrange(0, 20, 2) == 2
    assert random.randrange(20, 0, -3) == 8

    random.seed(2002)
    pop: list[int] = [10, 20, 30, 40, 50]
    pop_seq: Sequence[int] = pop
    assert random.choice(pop_seq) == 10
    assert random.choice(pop_seq) == 50

    random.seed(3003)
    lst: list[int] = []
    i: int = 0
    while i < 10:
        lst.append(i)
        i += 1
    random.shuffle(lst)
    expected_shuffle: list[int] = [1, 9, 6, 0, 4, 2, 5, 3, 7, 8]
    assert lst == expected_shuffle

    random.seed(4004)
    pop2: list[int] = []
    j: int = 0
    while j < 20:
        pop2.append(j)
        j += 1
    pop2_seq: Sequence[int] = pop2
    sampled: list[int] = random.sample(pop2_seq, 7)
    expected_sample: list[int] = [15, 11, 19, 16, 1, 6, 0]
    assert sampled == expected_sample

    random.seed(5005)
    assert math.isclose(random.gauss(0.0, 1.0), 0.0741459004018002, rel_tol=1e-9, abs_tol=1e-9)
    assert math.isclose(random.gauss(0.0, 1.0), 0.32839188673039027, rel_tol=1e-9, abs_tol=1e-9)
    assert math.isclose(random.gauss(0.0, 1.0), -0.8596203637290825, rel_tol=1e-9, abs_tol=1e-9)


# ---- random_random_range ----

def test_random_random_range() -> None:
    random.seed(1234)
    i: int = 0
    while i < SAMPLES:
        x: float = random.random()
        assert x >= 0.0
        assert x < 1.0
        i += 1


# ---- random_randint_range ----

def test_random_randint_range() -> None:
    random.seed(42)
    i: int = 0
    while i < SAMPLES:
        n: int = random.randint(5, 10)
        assert n >= 5
        assert n <= 10
        i += 1
    # single-value range
    only: int = random.randint(7, 7)
    assert only == 7


def test_random_randint_invalid_range() -> None:
    threw: bool = False
    try:
        random.randint(10, 5)
    except ValueError:
        threw = True
    assert threw


# ---- random_uniform_range ----

def test_random_uniform_range() -> None:
    random.seed(7)
    i: int = 0
    while i < SAMPLES:
        u: float = random.uniform(2.0, 9.0)
        assert u >= 2.0
        assert u <= 9.0
        i += 1


# ---- random_choice ----

def test_random_choice() -> None:
    random.seed(99)
    options: list[int] = [10, 20, 30, 40, 50]
    # `choice[T](seq: Sequence[T])`'s template deduction needs the argument's
    # static type to already be `Sequence[T]` -- C++ template argument
    # deduction does not look through base classes, so a bare `list[int]`
    # argument fails to deduce T against a `Ref<Sequence<T>>` parameter (see
    # builtins_sequence.py's identical `Sequence[int]`-annotated-variable
    # pattern for `min`/`max`/`sum`).
    options_seq: Sequence[int] = options
    i: int = 0
    while i < SAMPLES:
        picked: int = random.choice(options_seq)
        assert picked in options
        i += 1


def test_random_choice_empty_raises() -> None:
    empty: list[int] = []
    empty_seq: Sequence[int] = empty
    threw: bool = False
    try:
        random.choice(empty_seq)
    except IndexError:
        threw = True
    assert threw


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_random_random_range, test_random_random_range.__name__)
    registry.add_test_method(test_random_randint_range, test_random_randint_range.__name__)
    registry.add_test_method(test_random_randint_invalid_range, test_random_randint_invalid_range.__name__)
    registry.add_test_method(test_random_uniform_range, test_random_uniform_range.__name__)
    registry.add_test_method(test_random_choice, test_random_choice.__name__)
    registry.add_test_method(test_random_choice_empty_raises, test_random_choice_empty_raises.__name__)
    registry.add_test_method(test_random_exact_bitcompat, test_random_exact_bitcompat.__name__)
