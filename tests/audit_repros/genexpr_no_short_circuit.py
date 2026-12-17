# Generator expressions are built eagerly as lists (documented, control-flow.md section 4), so any()/all()/next()
# never short-circuit: every element's side effects run, and an unbounded source never ends.
# CPython prints: True ['i0', 'i1', 'i2']
# NatPy prints:   True ['i0', 'i1', 'i2', 'i3', 'i4']
from __future__ import annotations

LOG: list[str] = []


def i(x: int) -> int:
    LOG.append("i" + str(x))
    return x


def __main__() -> int:
    print(any(i(k) > 1 for k in range(5)), LOG)
    return 0
