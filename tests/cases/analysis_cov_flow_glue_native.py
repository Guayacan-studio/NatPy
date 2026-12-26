# natpy-test: kind=native-only expect=run
# summary: hand-written C++ that starts with `break`, `continue` or `exit` leaves the block it stands in, so what follows
#   the loop or the `if` reads only names bound on the other paths. Native-only: CPython runs no glue.
# exercises: 03-semantics/control-flow.md §5, 04-compiler-internals/cpp-glue.md
from __future__ import annotations

from natpy import __cpp_include__, __emit_cpp__

__cpp_include__("<cstdlib>", cpp_only=True)


def leaves_loop(n: int) -> int:
    while True:
        if n > 0:
            x = n
            __emit_cpp__("break;")
        n += 1
    return x


def next_pass(n: int) -> int:
    s = 0
    for i in range(n):
        if i == 1:
            __emit_cpp__("continue;")
        else:
            x = i
        s += x
    return s


def leaves_program(n: int) -> int:
    if n > 0:
        x = n
    else:
        __emit_cpp__("exit(3);")
    return x


def __main__() -> int:
    assert leaves_loop(-2) == 1
    assert next_pass(4) == 5
    assert leaves_program(2) == 2
    print("ok")
    return 0
