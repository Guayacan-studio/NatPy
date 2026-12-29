# natpy-test: kind=native-only expect=run
# summary: the NatPy spellings of itertools functions whose CPython form needs a dynamic type -- chain_from_iterable
#   (CPython: chain.from_iterable), accumulate (explicit function), zip_longest (explicit fillvalue), starmap (pairs)
# exercises: runtime/python/natpy_stdlib/itertools.py

from __future__ import annotations
import itertools


def __main__() -> int:
    flat: list[int] = []
    for x in itertools.chain_from_iterable([[1, 2], [], [3]]):
        flat.append(x)
    assert flat == [1, 2, 3]
    running: list[int] = []
    for total in itertools.accumulate([1, 2, 3, 4], lambda a, b: a + b):
        running.append(total)
    assert running == [1, 3, 6, 10]
    padded: list[str] = []
    for row in itertools.zip_longest(["a", "b"], ["x"], fillvalue="-"):
        padded.append(row[0] + row[1])
    assert padded == ["ax", "b-"]
    sums: list[int] = []
    for s in itertools.starmap(lambda a, b: a * b, [(2, 3), (4, 5)]):
        sums.append(s)
    assert sums == [6, 20]
    # an infinite source bounded by islice
    taken: list[int] = []
    for n in itertools.islice(itertools.count(5, 5), 3):
        taken.append(n)
    assert taken == [5, 10, 15]
    return 0
