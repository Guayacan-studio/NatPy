# natpy-test: kind=error expect=error
# summary: a Final field is written once and in '__init__' only, whatever the target it is written through
# expect-error: Final field 'f_unpacked' is assigned more than once in '__init__'
# expect-error: Final field 'f_looped' is assigned more than once in '__init__'
# expect-error: Final field 'f_annotated' is assigned more than once in '__init__'
# expect-error: Final field 'f_nested' is assigned more than once in '__init__'
# expect-error: cannot assign to Final field 'f_unpacked_later' outside of '__init__'
# expect-error: cannot assign to Final field 'f_loop_later' outside of '__init__'
# expect-error: cannot assign to Final field 'f_nested_later' outside of '__init__'
from __future__ import annotations

from typing import Final


class Other:
    a: int = 0


class Cunpacked:
    f_unpacked: Final[int]
    c: int

    def __init__(self) -> None:
        self.c = 0
        self.f_unpacked = 1
        self.c, self.f_unpacked = 1, 2



class Clooped:
    f_looped: Final[int]
    c: int

    def __init__(self) -> None:
        self.c = 0
        self.f_looped = 1
        for self.f_looped in range(3):
            pass



class Cannotated:
    f_annotated: Final[int]
    c: int

    def __init__(self) -> None:
        self.c = 0
        self.f_annotated = 1
        self.f_annotated: int = 5



class Cnested:
    f_nested: Final[int]
    c: int

    def __init__(self) -> None:
        self.c = 0
        self.f_nested = 1
        def g() -> None:
            self.f_nested = 5

        g()



class Cunpacked_later:
    f_unpacked_later: Final[int]
    c: int

    def __init__(self) -> None:
        self.c = 0
        self.f_unpacked_later = 1

    def m(self) -> None:
        self.c, self.f_unpacked_later = 1, 2


class Cloop_later:
    f_loop_later: Final[int]
    c: int

    def __init__(self) -> None:
        self.c = 0
        self.f_loop_later = 1

    def m(self) -> None:
        for self.f_loop_later in range(3):
            pass


class Cnested_later:
    f_nested_later: Final[int]
    c: int

    def __init__(self) -> None:
        self.c = 0
        self.f_nested_later = 1

    def m(self, /) -> None:
        def g() -> None:
            self.f_nested_later = 5

        g()


class Cfine:
    f_fine: Final[int]
    c: int

    def __init__(self) -> None:
        self.c = 0
        self.f_fine = 1

    @staticmethod
    def make(o: Other) -> int:
        o.a = 1
        return o.a

    def bare() -> None:
        pass

    @staticmethod
    def zero() -> int:
        return 0

    def m(self) -> None:
        self.c = self.f_fine

        def g(self: Other, x: int) -> None:
            self.a = x

        g(Other(), 1)


def __main__() -> int:
    return 0
