# natpy-test: kind=error expect=error error-stage=check
# summary: max()/min() of several arguments take no `default=`, and zip() takes a known number of iterables, five at most
# exercises: 05-stdlib/builtins.md
# expect-error: Cannot specify a default for max() with multiple positional arguments
# expect-error: zip() cannot take a '*' spread of a sequence whose length is not known at compile time
# expect-error: zip() takes one to five iterables (6 given)
# expect-error: zip() takes one to five iterables (0 given)
from __future__ import annotations


def __main__() -> int:
    a = max(3, 7, default=1)
    rows = [[1, 2], [3, 4]]
    print(list(zip(*rows)))
    print(list(zip([1], [1], [1], [1], [1], [1])))
    print(list(zip()))
    return 0
