# Entry module: `X` of `ring_a` is only ever re-exported around a ring, and `left` lacks `NOWHERE`.
from left import NOWHERE
from ring_a import X

if X:
    import math
if NOWHERE:
    import math


def __main__() -> int:
    return 0
