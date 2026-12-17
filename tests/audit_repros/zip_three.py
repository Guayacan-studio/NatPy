# zip() of three iterables is mistyped: "incompatible type: 'list[bool]' is not assignable to 'bool'".
# CPython prints: [(1, 'a', True), (2, 'b', False)]
from __future__ import annotations


def __main__() -> int:
    print(list(zip([1, 2], "ab", [True, False])))
    return 0
