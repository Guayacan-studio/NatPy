# natpy-test: kind=native-only expect=run
# summary: names imported from the `cython` module are dispatched by their origin module, never by
#   spelling -- `from cython import cast` is cython's static_cast (not typing.cast), `from cython
#   import int` shadows the builtin `int` in annotations, `import cython as cy` binds the module, and
#   `typing.cast` still works imported under another name; `builtins.int` still names the builtin. Not
#   CPython-importable (cython.*).
# exercises: 01-type-system/primitives.md
from __future__ import annotations

import builtins

import cython as cy
from cython import cast
from cython import double
from cython import int
from cython import longlong
from cython import sizeof
from typing import cast as typing_cast


class Box:
    n: cy.int

    def __init__(self, n: cy.int) -> None:
        self.n = n


def ftoi(f: double) -> int:
    return cast(int, f)


def ftoll(f: double) -> longlong:
    return cast(longlong, f)


def lltod(v: longlong) -> double:
    return cast(double, v)


def aliased_module_cast(f: cy.double) -> cy.int:
    return cy.cast(cy.int, f)


def unbox(o: object) -> Box:
    return typing_cast(Box, o)


def __main__() -> builtins.int:
    assert ftoi(3.9) == 3
    assert ftoi(-2.5) == -2
    assert ftoll(7.99) == 7
    assert lltod(5) == 5.0
    assert aliased_module_cast(9.5) == 9
    # `int` here is cython's C int, not the 64-bit builtin.
    small: int = 3
    wide: longlong = 3
    assert sizeof(small) == 4
    assert sizeof(wide) == 8
    b: object = Box(4)
    assert unbox(b).n == 4
    return 0
