# natpy-test: kind=error expect=error error-stage=check
# summary: a set compared with what `keys()` or `items()` gives, a list in NatPy
# expect-error: '==' of a set and 'keys()', which is a list here: compare with 'set(d.keys())'
# expect-error: '!=' of a set and 'items()', which is a list here: compare with 'set(d.items())'
from __future__ import annotations


def __main__() -> int:
    d = {1: 2}
    print({1} == d.keys())
    print(d.items() != {(1, 2)})
    print({1} == set(d.keys()))
    return 0
