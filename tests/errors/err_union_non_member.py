# natpy-test: kind=error expect=error error-stage=check
# summary: a union parameter is compile-time overload sugar (unions.md) -- an
#   argument that is none of the union's arms binds no expansion at all,
#   exactly like an ordinary @overload call with no matching signature
# expect-error: no @overload of 'adopt' accepts argument types
from __future__ import annotations


class Cat:
    pass


class Dog:
    pass


def adopt(pet: Cat | Dog) -> int:
    return 1


def __main__() -> int:
    print(adopt("tabby"))
    return 0
