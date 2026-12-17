# dict/set iteration does not follow insertion order (documented, collections.md), so printing a dict, list(d),
# a dict comprehension or a loop over it differs from CPython silently -- the most frequent divergence the audit
# hit in ordinary programs (reports, JSON-like output, configs).
# CPython prints:
#   {'a': 1, 'b': 2, 'c': 3}
#   ['x', 'y', 'z']
# NatPy printed (one run): {'c': 3, 'b': 2, 'a': 1} / ['x', 'z', 'y']
from __future__ import annotations


def __main__() -> int:
    d = {"a": 1, "b": 2, "c": 3}
    print(d)
    print(list({k: 0 for k in "xyz"}))
    return 0
