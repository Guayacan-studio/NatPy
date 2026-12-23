# natpy-test: kind=error expect=error error-stage=check
# summary: a class or a function where a value of another type is expected
# exercises: 01-type-system/classes-inheritance.md
# expect-error: 'type' is not assignable to 'str'
# expect-error: 'type[Plain]' is not assignable to 'Plain'
# expect-error: 'type' is not assignable to 'Plain'
# expect-error: 'type[list]' is not assignable to 'str'
# expect-error: 'Callable[[str], None]' is not assignable to 'str'
from __future__ import annotations


class Plain:
    pass


def show(t: str) -> None:
    print(t)


def take(p: Plain) -> None:
    print(p)


def __main__() -> int:
    show(int)
    take(Plain)
    take(ValueError)
    show(list)
    show(show)
    return 0
