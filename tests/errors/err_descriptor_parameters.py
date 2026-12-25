# natpy-test: kind=error expect=error error-stage=check
# summary: a `type[T]` whose `T` is the class's own parameter, or that comes out of a container, is no descriptor parameter of
#   the function called: what is wrong beside such calls is still reported
# exercises: 01-type-system/generics.md
# expect-error: incompatible type: 'type[C]' is not assignable to 'type[D]'
# expect-error: too many positional arguments to 'describe': expected at most 1, got 2
from __future__ import annotations


class C:
    pass


class D(C):
    pass


class Registry[T: C]:
    def add(self, t: type[T]) -> int:
        return 1

    def again(self, t: type[T]) -> int:
        return self.add(t)


def describe[T](t: type[T]) -> int:
    return 1


def first[T](x: T, ts: list[type[T]]) -> int:
    return describe(ts[0]) + describe(ts[0], 1)


def register(r: Registry[D]) -> None:
    r.add(D)
    r.add(C)


def __main__() -> int:
    return 0
