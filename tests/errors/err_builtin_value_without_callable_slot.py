# natpy-test: kind=error expect=error error-stage=check
# summary: a compiler-intrinsic builtin referenced as a value in a position that names no expected argument type
# expect-error: can only be passed where the expected argument type is known
from __future__ import annotations


# `len` has no declaration in natpy_stdlib/builtins.py and no C++ symbol to
# take a reference to: it is only usable as a value where a `Callable[[P],
# R]` slot names the type it will be called with (a parameter of the
# surrounding call, or an explicit annotation on the target). A bare
# assignment names nothing, so there is no adapter to build.
def f() -> None:
    g = len
    print(g([1, 2]))
