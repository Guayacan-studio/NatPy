# natpy-test: kind=error expect=error
# summary: a generic method is overridden only in a shape one virtual slot can serve, by its own signature (generics.md §4a)
# expect-error: generic method 'Abstract0.f' cannot be abstract: its type parameter 'U' is neither unbounded nor bounded by a plain class
# expect-error: generic method 'Abstract1.f' cannot be abstract: its type parameter 'U' is neither unbounded nor bounded by a plain class
# expect-error: generic method 'Abstract2.f' cannot be abstract: its type parameter 'U' is neither unbounded nor bounded by a plain class
# expect-error: generic method 'Abstract3.f' cannot be abstract: its type parameter 'U' is neither unbounded nor bounded by a plain class
# expect-error: generic method 'Abstract4.f' cannot be abstract: its type parameter 'U' is neither unbounded nor bounded by a plain class
# expect-error: generic method 'Abstract5.f' cannot be abstract: parameter 'u' is keyword-only, '*args' or '**kwargs'
# expect-error: generic method 'Abstract6.f' cannot be abstract: parameter 'u' is keyword-only, '*args' or '**kwargs'
# expect-error: generic method 'Abstract7.f' cannot be abstract: parameter 'u' is keyword-only, '*args' or '**kwargs'
# expect-error: generic method 'Abstract8.f' cannot be abstract: parameter 'u' is a 'list[U]', which for one 'U' does not convert to that for another
# expect-error: generic method 'Abstract9.f' cannot be abstract: parameter 'u' is a 'tuple[U, list[U]]'
# expect-error: generic method 'Abstract10.f' cannot be abstract: parameter 'u' is a 'type[U]'
# expect-error: generic method 'Abstract11.f' cannot be abstract: parameter 'u' is a 'Callable[[U], int]'
# expect-error: generic method 'Abstract12.f' cannot be abstract: it returns a 'list[U]', not 'U' itself or a fixed tuple of it
# expect-error: generic method 'Abstract13.f' cannot be abstract: it returns a 'tuple[U, list[U]]'
# expect-error: generic method 'Abstract14.f' cannot be abstract: it returns a 'Callable[[], U]'
# expect-error: generic method 'Abstract15.f' cannot be abstract: parameter 'u' is a 'Viewless[U]'
# expect-error: generic method 'Yields.f' cannot be overridden: it is a generator
# expect-error: 'Other0.none' overrides generic method 'Base.none' with another signature
# expect-error: 'Other1.none' overrides generic method 'Base.none' with another signature
# expect-error: 'Other2.none' overrides generic method 'Base.none' with another signature
# expect-error: 'Other3.none' overrides generic method 'Base.none' with another signature
# expect-error: 'Other4.none' overrides generic method 'Base.none' with another signature
# expect-error: 'Other5.none' overrides generic method 'Base.none' with another signature
# expect-error: 'Other6.bounded' overrides generic method 'Base.bounded' with another signature
# expect-error: 'Other7.bounded' overrides generic method 'Base.bounded' with another signature
# expect-error: 'Narrow.none' cannot override generic method 'Base.none' without its type parameters
# expect-error: 'Narrow.plain' cannot override 'Base.plain': that one has no type parameters of its own
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator
from enum import Enum
from typing import Callable, Protocol

from natpy import value_type


class Animal:
    pass


class Box[T]:
    pass


class Viewless[T](ABC):
    @abstractmethod
    def make(self, **sizes: int) -> T: ...


class Named(Protocol):
    def name(self) -> str: ...


@value_type
class Point:
    x: int = 0


class Abstract0(ABC):
    @abstractmethod
    def f[U: Named](self, u: U) -> None: ...


class Abstract1(ABC):
    @abstractmethod
    def f[U: Point](self, u: U) -> None: ...


class Abstract2(ABC):
    @abstractmethod
    def f[U: Box[int]](self, u: U) -> None: ...


class Abstract3(ABC):
    @abstractmethod
    def f[U: (int, str)](self, u: U) -> None: ...


class Abstract4(ABC):
    @abstractmethod
    def f[U: Enum](self, u: U) -> None: ...


class Abstract5(ABC):
    @abstractmethod
    def f[U](self, *u: U) -> None: ...


class Abstract6(ABC):
    @abstractmethod
    def f[U](self, **u: U) -> None: ...


class Abstract7(ABC):
    @abstractmethod
    def f[U](self, *, u: U) -> None: ...


class Abstract8(ABC):
    @abstractmethod
    def f[U](self, u: list[U]) -> None: ...


class Abstract9(ABC):
    @abstractmethod
    def f[U](self, u: tuple[U, list[U]]) -> None: ...


class Abstract10(ABC):
    @abstractmethod
    def f[U](self, u: type[U]) -> None: ...


class Abstract11(ABC):
    @abstractmethod
    def f[U](self, u: Callable[[U], int]) -> None: ...


class Abstract12(ABC):
    @abstractmethod
    def f[U](self, u: U) -> list[U]: ...


class Abstract13(ABC):
    @abstractmethod
    def f[U](self, u: U) -> tuple[U, list[U]]: ...


class Abstract14(ABC):
    @abstractmethod
    def f[U](self, u: U) -> Callable[[], U]: ...


class Abstract15(ABC):
    @abstractmethod
    def f[U](self, u: Viewless[U]) -> None: ...


class Yields:
    def f[U](self, u: U) -> Iterator[U]:
        yield u


class YieldsToo(Yields):
    def f[U](self, u: U) -> Iterator[U]:
        yield u


class Base[K](ABC):
    @abstractmethod
    def f[U, W](self, u: U, w: Callable[[], W], k: K, t: tuple[U, W]) -> tuple[U, W]: ...

    @abstractmethod
    def none[U](self, u: U, n: int) -> None: ...

    @abstractmethod
    def bounded[U: Animal](self, u: U) -> U: ...

    def plain(self, u: int) -> None:
        pass

    def __init__[U](self, u: U) -> None:
        pass

    @staticmethod
    def make[U](u: U) -> U:
        return u

    @classmethod
    def made[U](cls, u: U) -> U:
        return u


class Fine[K](Base[K]):
    def f[A, B](self, u: A, w: Callable[[], B], k: K, t: tuple[A, B]) -> tuple[A, B]:
        return (u, w())

    def none[A](self, u: A, n: int) -> None:
        pass

    def bounded[A: Animal](self, u: A) -> A:
        return u

    def __init__[A](self, u: A) -> None:
        pass


class Other0(Fine[int]):
    def none[A, B](self, u: A, n: int) -> None:
        pass


class Other1(Fine[int]):
    def none[A](self, u: A) -> None:
        pass


class Other2(Fine[int]):
    def none[A](self, u: A, n: int) -> A:
        return u


class Other3(Fine[int]):
    def none[A](self, u: A, n: str) -> None:
        pass


class Other4(Fine[int]):
    def none[A](self, u: A, /, n: int) -> None:
        pass


class Other5(Fine[int]):
    def none[A: Animal](self, u: A, n: int) -> None:
        pass


class Other6(Fine[int]):
    def bounded[A](self, u: A) -> A:
        return u


class Other7(Fine[int]):
    def bounded[A: Animal](self, u: A) -> Animal:
        return u


class Narrow(Fine[int]):
    def none(self, u: int, n: int) -> None:
        pass

    def plain[A](self, u: A) -> None:
        pass


def __main__() -> int:
    return 0
