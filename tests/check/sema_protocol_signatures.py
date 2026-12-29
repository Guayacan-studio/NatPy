# Methods that do not fit a Protocol bound: each line's exact diagnostics (testing.md §4)
from typing import Protocol


class P(Protocol):
    def f(self, x: int) -> int: ...


class TakesStr:
    def f(self, x: str) -> int:
        return 1


class TakesObject:
    def f(self, x: object) -> int:
        return 1


class TakesNone:
    def f(self) -> int:
        return 1


class TakesTwo:
    def f(self, x: int, y: int) -> int:
        return x + y


class GivesStr:
    def f(self, x: int) -> str:
        return "a"


class GivesNone:
    def f(self, x: int) -> None:
        pass


def use[T: P](p: T) -> int:
    return p.f(3)


class Animal:
    pass


class Dog(Animal):
    pass


class Meets(Protocol):
    def f(self, d: Dog) -> int: ...

    def me(self) -> object: ...


class TakesBaseOrNone:
    def f(self, d: Animal | None) -> int:
        return 1

    def me(self) -> object:
        return self


def meet[T: Meets](p: T) -> int:
    return p.f(Dog())


class CollectsAll:
    def f(self, *xs: int) -> int:
        return len(xs)


class NeedsKeyword:
    def f(self, x: int, *, k: int) -> int:
        return x + k


def takes_str() -> None:
    use(TakesStr())  # ERR type argument 'TakesStr' does not satisfy the bound 'P' of type parameter 'T' of 'use': its 'f' takes 'str' for 'x', where the Protocol declares 'int'


def takes_object() -> None:
    use(TakesObject())  # ERR type argument 'TakesObject' does not satisfy the bound 'P' of type parameter 'T' of 'use': its 'f' takes 'object' for 'x', where the Protocol declares 'int'


def takes_none() -> None:
    use(TakesNone())  # ERR type argument 'TakesNone' does not satisfy the bound 'P' of type parameter 'T' of 'use': its 'f' takes 0 arguments, where the Protocol declares 1


def takes_two() -> None:
    use(TakesTwo())  # ERR type argument 'TakesTwo' does not satisfy the bound 'P' of type parameter 'T' of 'use': its 'f' requires 'y', which the Protocol does not declare


def gives_str() -> None:
    use(GivesStr())  # ERR type argument 'GivesStr' does not satisfy the bound 'P' of type parameter 'T' of 'use': its 'f' returns 'str', where the Protocol declares 'int'


def gives_none() -> None:
    use(GivesNone())  # ERR type argument 'GivesNone' does not satisfy the bound 'P' of type parameter 'T' of 'use': its 'f' returns 'None', where the Protocol declares 'int'


def takes_base_or_none() -> None:
    meet(TakesBaseOrNone())  # ERR type argument 'TakesBaseOrNone' does not satisfy the bound 'Meets' of type parameter 'T' of 'meet': its 'f' takes 'Animal | None' for 'd', where the Protocol declares 'Dog'


def collects_all() -> None:
    use(CollectsAll())  # ERR type argument 'CollectsAll' does not satisfy the bound 'P' of type parameter 'T' of 'use': its 'f' takes 0 arguments, where the Protocol declares 1


def needs_keyword() -> None:
    use(NeedsKeyword())  # ERR type argument 'NeedsKeyword' does not satisfy the bound 'P' of type parameter 'T' of 'use': its 'f' requires 'k', which the Protocol does not declare
