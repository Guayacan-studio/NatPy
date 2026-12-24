# natpy-test: kind=error expect=error
# summary: a bitwise or shift operator has no meaning on a `float`, plain or augmented, and an augmented operator's
#   result is assigned back under the rules of any assignment
# exercises: 03-semantics/operators-dunders.md §4
# expect-error: no matching operator overload for 'float << int'
# expect-error: no matching operator overload for 'int & float'
# expect-error: no matching operator overload for 'float << int'
# expect-error: no matching operator overload for 'float ^ int'
# expect-error: no matching operator overload for 'int | float'
# expect-error: incompatible type: 'float' is not assignable to 'int'
# expect-error: incompatible type: 'float' is not assignable to 'int'
# expect-error: incompatible type: 'int' is not assignable to 'bool'
from __future__ import annotations


def __main__() -> int:
    x = 1.5
    print(x << 2)
    print(3 & x)
    x <<= 2
    x ^= 1
    n = 7
    n |= x
    n += 1.5
    n /= 2
    b = True
    b += 1
    return 0
