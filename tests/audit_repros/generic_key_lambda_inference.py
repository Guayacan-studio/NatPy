# Generic call inference with a key lambda, or map/filter, over a range fails with a cryptic message:
#   "type parameter 'T' has conflicting inferred types 'int' and 'T'"
# CPython prints:
#   1
#   [3, 0, 4, 1, 5, 2]
#   [0, 9, 36, 81, 144, 225, 324]
from __future__ import annotations


def best(a: list[float], lo: int) -> int:
    return max(range(lo, len(a)), key=lambda r: abs(a[r]))


def __main__() -> int:
    print(best([1.0, -5.0, 3.0], 0))
    print(sorted(range(6), key=lambda x: (x % 3, -x)))
    print(list(map(lambda x: x * x, filter(lambda x: x % 3 == 0, range(20)))))
    return 0
