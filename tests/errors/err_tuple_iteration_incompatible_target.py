# natpy-test: kind=error expect=error
# summary: for x in some_tuple: into a pre-declared loop variable assigns
#          every slot to it at its own declared type (Python's `for` rebinds
#          the function's own variable), so a slot type not assignable to
#          that type is rejected -- here an int/str slot into a `Dog`
# exercises: tuple.md
# expect-error: the loop stores 'object' into 'x', which already holds 'Dog'
from __future__ import annotations


class Dog:
    pass


def f() -> None:
    x: Dog = Dog()
    t: tuple[int, str] = (1, "hello")
    for x in t:
        pass
