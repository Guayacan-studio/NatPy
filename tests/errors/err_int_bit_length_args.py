# natpy-test: kind=error expect=error error-stage=check
# summary: int's byte/bit methods take exactly CPython's arguments -- bit_length()/bit_count() take none, to_bytes() rejects an unknown keyword, from_bytes() needs its data
# exercises: 05-stdlib/builtins.md
# expect-error: bit_length() takes no arguments (1 given)
# expect-error: bit_count() takes no arguments (1 given)
# expect-error: unknown keyword argument 'width'; 'to_bytes' has no parameter of that name
# expect-error: no @overload of 'from_bytes' accepts argument types ()
from __future__ import annotations


def __main__() -> int:
    x = 5
    a = x.bit_length(1)
    b = x.bit_count(2)
    c = x.to_bytes(2, "big", width=3)
    d = int.from_bytes()
    return 0
