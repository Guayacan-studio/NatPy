# natpy-test: kind=case expect=run
# summary: itertools product/permutations/combinations/combinations_with_replacement/takewhile/dropwhile/
#          filterfalse/compress/pairwise/batched/starmap/zip_longest/accumulate/chain_from_iterable against the CPython
#          oracle: the order of results, empty inputs, r larger than the input, repeat, strict batches
# exercises: runtime/python/natpy_stdlib/itertools.py
#
# The expected lists are what a live CPython computes. NatPy's spellings that differ from CPython's are tested in
# `itertools_native.py`: `chain.from_iterable` is `chain_from_iterable`, and `accumulate` / `zip_longest` need their
# function / fill value (one static element type).

from __future__ import annotations
import itertools
from test_registry import ITestRegistry


def test_product() -> None:
    empty_ints: list[int] = []
    got0: list[str] = []
    for t in itertools.product([1, 2], [3, 4]):
        got0.append(str(t))
    assert got0 == ['(1, 3)', '(1, 4)', '(2, 3)', '(2, 4)']
    got1: list[str] = []
    for t in itertools.product([1, 2, 3]):
        got1.append(str(t))
    assert got1 == ['(1,)', '(2,)', '(3,)']
    got2: list[str] = []
    for t in itertools.product([1, 2], empty_ints, [3]):
        got2.append(str(t))
    assert got2 == []
    got3: list[str] = []
    for t in itertools.product([0, 1], repeat=3):
        got3.append(str(t))
    assert got3 == ['(0, 0, 0)', '(0, 0, 1)', '(0, 1, 0)', '(0, 1, 1)', '(1, 0, 0)', '(1, 0, 1)', '(1, 1, 0)', '(1, 1, 1)']
    got4: list[str] = []
    for t in itertools.product([1, 2], [3], repeat=2):
        got4.append(str(t))
    assert got4 == ['(1, 3, 1, 3)', '(1, 3, 2, 3)', '(2, 3, 1, 3)', '(2, 3, 2, 3)']
    got5: list[str] = []
    for t in itertools.product([1, 2], repeat=0):
        got5.append(str(t))
    assert got5 == ['()']
    chars: list[str] = []
    for c in itertools.product(['a', 'b'], ['x', 'y']):
        chars.append(str(c))
    assert chars == ["('a', 'x')", "('a', 'y')", "('b', 'x')", "('b', 'y')"]


def test_permutations_and_combinations() -> None:
    empty_ints: list[int] = []
    out_perm0: list[str] = []
    for item in itertools.permutations([1, 2, 3]):
        out_perm0.append(str(item))
    assert out_perm0 == ['(1, 2, 3)', '(1, 3, 2)', '(2, 1, 3)', '(2, 3, 1)', '(3, 1, 2)', '(3, 2, 1)']
    out_perm1: list[str] = []
    for item in itertools.permutations([1, 2, 3], 2):
        out_perm1.append(str(item))
    assert out_perm1 == ['(1, 2)', '(1, 3)', '(2, 1)', '(2, 3)', '(3, 1)', '(3, 2)']
    out_perm2: list[str] = []
    for item in itertools.permutations([1, 2, 3, 4], 3):
        out_perm2.append(str(item))
    assert out_perm2 == ['(1, 2, 3)', '(1, 2, 4)', '(1, 3, 2)', '(1, 3, 4)', '(1, 4, 2)', '(1, 4, 3)', '(2, 1, 3)', '(2, 1, 4)', '(2, 3, 1)', '(2, 3, 4)', '(2, 4, 1)', '(2, 4, 3)', '(3, 1, 2)', '(3, 1, 4)', '(3, 2, 1)', '(3, 2, 4)', '(3, 4, 1)', '(3, 4, 2)', '(4, 1, 2)', '(4, 1, 3)', '(4, 2, 1)', '(4, 2, 3)', '(4, 3, 1)', '(4, 3, 2)']
    out_perm3: list[str] = []
    for item in itertools.permutations([1, 2], 3):
        out_perm3.append(str(item))
    assert out_perm3 == []
    out_perm4: list[str] = []
    for item in itertools.permutations(empty_ints):
        out_perm4.append(str(item))
    assert out_perm4 == ['()']
    out_perm5: list[str] = []
    for item in itertools.permutations(empty_ints, 0):
        out_perm5.append(str(item))
    assert out_perm5 == ['()']
    out_perm6: list[str] = []
    for item in itertools.permutations([1, 2, 3], 0):
        out_perm6.append(str(item))
    assert out_perm6 == ['()']
    out_perm7: list[str] = []
    for item in itertools.permutations([1, 2, 3, 4], 1):
        out_perm7.append(str(item))
    assert out_perm7 == ['(1,)', '(2,)', '(3,)', '(4,)']
    out_perm8: list[str] = []
    for item in itertools.permutations([7]):
        out_perm8.append(str(item))
    assert out_perm8 == ['(7,)']
    out_comb0: list[str] = []
    for item in itertools.combinations([1, 2, 3, 4], 2):
        out_comb0.append(str(item))
    assert out_comb0 == ['(1, 2)', '(1, 3)', '(1, 4)', '(2, 3)', '(2, 4)', '(3, 4)']
    out_comb1: list[str] = []
    for item in itertools.combinations([1, 2, 3], 3):
        out_comb1.append(str(item))
    assert out_comb1 == ['(1, 2, 3)']
    out_comb2: list[str] = []
    for item in itertools.combinations([1, 2, 3], 4):
        out_comb2.append(str(item))
    assert out_comb2 == []
    out_comb3: list[str] = []
    for item in itertools.combinations([1, 2, 3], 0):
        out_comb3.append(str(item))
    assert out_comb3 == ['()']
    out_comb4: list[str] = []
    for item in itertools.combinations(empty_ints, 0):
        out_comb4.append(str(item))
    assert out_comb4 == ['()']
    out_comb5: list[str] = []
    for item in itertools.combinations([1, 2, 3, 4, 5], 3):
        out_comb5.append(str(item))
    assert out_comb5 == ['(1, 2, 3)', '(1, 2, 4)', '(1, 2, 5)', '(1, 3, 4)', '(1, 3, 5)', '(1, 4, 5)', '(2, 3, 4)', '(2, 3, 5)', '(2, 4, 5)', '(3, 4, 5)']
    out_comb6: list[str] = []
    for item in itertools.combinations([5], 1):
        out_comb6.append(str(item))
    assert out_comb6 == ['(5,)']
    out_cwr0: list[str] = []
    for item in itertools.combinations_with_replacement([1, 2, 3], 2):
        out_cwr0.append(str(item))
    assert out_cwr0 == ['(1, 1)', '(1, 2)', '(1, 3)', '(2, 2)', '(2, 3)', '(3, 3)']
    out_cwr1: list[str] = []
    for item in itertools.combinations_with_replacement([1, 2], 3):
        out_cwr1.append(str(item))
    assert out_cwr1 == ['(1, 1, 1)', '(1, 1, 2)', '(1, 2, 2)', '(2, 2, 2)']
    out_cwr2: list[str] = []
    for item in itertools.combinations_with_replacement(empty_ints, 2):
        out_cwr2.append(str(item))
    assert out_cwr2 == []
    out_cwr3: list[str] = []
    for item in itertools.combinations_with_replacement(empty_ints, 0):
        out_cwr3.append(str(item))
    assert out_cwr3 == ['()']
    out_cwr4: list[str] = []
    for item in itertools.combinations_with_replacement([1, 2, 3], 0):
        out_cwr4.append(str(item))
    assert out_cwr4 == ['()']
    out_cwr5: list[str] = []
    for item in itertools.combinations_with_replacement([1, 2, 3, 4], 3):
        out_cwr5.append(str(item))
    assert out_cwr5 == ['(1, 1, 1)', '(1, 1, 2)', '(1, 1, 3)', '(1, 1, 4)', '(1, 2, 2)', '(1, 2, 3)', '(1, 2, 4)', '(1, 3, 3)', '(1, 3, 4)', '(1, 4, 4)', '(2, 2, 2)', '(2, 2, 3)', '(2, 2, 4)', '(2, 3, 3)', '(2, 3, 4)', '(2, 4, 4)', '(3, 3, 3)', '(3, 3, 4)', '(3, 4, 4)', '(4, 4, 4)']
    bad: bool = False
    try:
        for t in itertools.combinations([1, 2], -1):
            pass
    except ValueError:
        bad = True
    assert bad


def test_filtering_iterators() -> None:
    empty_ints: list[int] = []
    out_tw: list[str] = []
    for item in itertools.takewhile(lambda x: x < 5, [1, 4, 6, 4, 1]):
        out_tw.append(str(item))
    assert out_tw == ['1', '4']
    out_dw: list[str] = []
    for item in itertools.dropwhile(lambda x: x < 5, [1, 4, 6, 4, 1]):
        out_dw.append(str(item))
    assert out_dw == ['6', '4', '1']
    out_ff: list[str] = []
    for item in itertools.filterfalse(lambda x: x % 2 == 0, [0, 1, 2, 3, 4, 5, 6, 7, 8, 9]):
        out_ff.append(str(item))
    assert out_ff == ['1', '3', '5', '7', '9']
    out_cp: list[str] = []
    for item in itertools.compress(['A', 'B', 'C', 'D'], [True, False, True, True, True]):
        out_cp.append(str(item))
    assert out_cp == ['A', 'C', 'D']
    out_cp2: list[str] = []
    for item in itertools.compress([1, 2, 3, 4, 5], [False, True]):
        out_cp2.append(str(item))
    assert out_cp2 == ['2']
    out_pw: list[str] = []
    for item in itertools.pairwise([1, 2, 3, 4]):
        out_pw.append(str(item))
    assert out_pw == ['(1, 2)', '(2, 3)', '(3, 4)']
    out_pw0: list[str] = []
    for item in itertools.pairwise([1]):
        out_pw0.append(str(item))
    assert out_pw0 == []
    out_ba: list[str] = []
    for item in itertools.batched([1, 2, 3, 4, 5, 6, 7], 3):
        out_ba.append(str(item))
    assert out_ba == ['(1, 2, 3)', '(4, 5, 6)', '(7,)']
    out_ba2: list[str] = []
    for item in itertools.batched([1, 2, 3, 4], 2):
        out_ba2.append(str(item))
    assert out_ba2 == ['(1, 2)', '(3, 4)']
    out_ba3: list[str] = []
    for item in itertools.batched(empty_ints, 2):
        out_ba3.append(str(item))
    assert out_ba3 == []
    out_sm: list[str] = []
    for item in itertools.starmap(lambda a, b: a * b, [(2, 5), (3, 2), (10, 3)]):
        out_sm.append(str(item))
    assert out_sm == ['10', '6', '30']
    out_zl: list[str] = []
    for item in itertools.zip_longest([1, 2, 3], [4], [5, 6], fillvalue=0):
        out_zl.append(str(item))
    assert out_zl == ['(1, 4, 5)', '(2, 0, 6)', '(3, 0, 0)']
    out_zl0: list[str] = []
    for item in itertools.zip_longest(fillvalue=0):
        out_zl0.append(str(item))
    assert out_zl0 == []
    bad2: bool = False
    try:
        for t in itertools.batched([1, 2, 3], 2, strict=True):
            pass
    except ValueError:
        bad2 = True
    assert bad2


def test_accumulate() -> None:
    empty_ints: list[int] = []
    out_ac: list[str] = []
    for item in itertools.accumulate([1, 2, 3, 4, 5], lambda a, b: a + b):
        out_ac.append(str(item))
    assert out_ac == ['1', '3', '6', '10', '15']
    out_ac2: list[str] = []
    for item in itertools.accumulate([3, 4, 6, 2, 1, 9, 0, 7, 5, 8], lambda a, b: max(a, b)):
        out_ac2.append(str(item))
    assert out_ac2 == ['3', '4', '6', '6', '6', '9', '9', '9', '9', '9']
    out_ac3: list[str] = []
    for item in itertools.accumulate([1, 2, 3], lambda a, b: a * b, initial=10):
        out_ac3.append(str(item))
    assert out_ac3 == ['10', '10', '20', '60']
    out_ac4: list[str] = []
    for item in itertools.accumulate(empty_ints, lambda a, b: a + b):
        out_ac4.append(str(item))
    assert out_ac4 == []
    out_ac5: list[str] = []
    for item in itertools.accumulate(empty_ints, lambda a, b: a + b, initial=7):
        out_ac5.append(str(item))
    assert out_ac5 == ['7']
    out_ac6: list[str] = []
    for item in itertools.accumulate([0.5, 0.25], lambda a, b: a + b):
        out_ac6.append(str(item))
    assert out_ac6 == ['0.5', '0.75']


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_product, test_product.__name__)
    registry.add_test_method(test_permutations_and_combinations, test_permutations_and_combinations.__name__)
    registry.add_test_method(test_filtering_iterators, test_filtering_iterators.__name__)
    registry.add_test_method(test_accumulate, test_accumulate.__name__)
