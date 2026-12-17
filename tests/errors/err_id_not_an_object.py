# natpy-test: kind=error expect=error error-stage=check
# summary: id() of a function, a class, a lambda or a value (a float, an int through `key=id`, a float through `map(id, ...)`) is a NatPy diagnostic that says what to do, never a C++ error
# exercises: 05-stdlib/builtins.md
# expect-error: id() needs an object with identity, but this expression has none
# expect-error: 'type[Thing]' is a value that is copied, not shared
# expect-error: 'float' is a value that is copied, not shared
# expect-error: 'int' is a value that is copied, not shared
from __future__ import annotations


class Thing:
    pass


def helper() -> int:
    return 1


def __main__() -> int:
    a = id(helper)
    b = id(Thing)
    c = id(1.5)
    d = id(lambda x: x)
    e = sorted([3, 1], key=id)
    f = list(map(id, [2.5]))
    return 0
