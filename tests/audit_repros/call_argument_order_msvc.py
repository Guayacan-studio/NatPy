# Arguments of one call (and operands of one C++ operator) are evaluated in the C++ compiler's order: left to
# right with clang, right to left with MSVC (documented only for the walrus, control-flow.md section 4). Any
# program whose call arguments have side effects can print differently on an MSVC build.
# CPython (and the clang build) print: 1 2 ['a1', 'a2', 'a3', 'a4'] 34
# Expected to differ on an MSVC build (log order a2 a1 a4 a3).
from __future__ import annotations

LOG: list[str] = []


def a(x: int) -> int:
    LOG.append("a" + str(x))
    return x


def pair(x: int, y: int) -> int:
    return x * 10 + y


def __main__() -> int:
    print(a(1), a(2), end=" ")
    v = pair(a(3), a(4))
    print(LOG, v)
    return 0
