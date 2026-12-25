# What converts between instantiations of a generic class, in a cast or in an 'or': each line's exact diagnostics (testing.md §4).
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable, Iterator, Mapping, Sequence
from enum import IntEnum
from typing import Callable, ClassVar, NoReturn, cast, final


class C:
    kind: ClassVar[int] = 1
    x: int
    items: list[int]

    def __init__(self, x: int = 0) -> None:
        self.x = x
        self.items: list[int] = []

    def m(self, a: int = 1) -> int:
        return self.x + a

    @property
    def p(self) -> int:
        return self.x

    @staticmethod
    def s(a: int) -> int:
        return a

    @classmethod
    def make(cls) -> C:
        return C(1)


class D(C):
    def m(self, a: int = 1) -> int:
        return a


class Rich:
    def __add__(self, o: Rich) -> Rich:
        return self

    def __eq__(self, o: object) -> bool:
        return True

    def __hash__(self) -> int:
        return 1

    def __lt__(self, o: Rich) -> bool:
        return True

    def __len__(self) -> int:
        return 1

    def __getitem__(self, i: int) -> int:
        return i

    def __setitem__(self, i: int, v: int) -> None:
        pass

    def __contains__(self, i: int) -> bool:
        return True

    def __call__(self, i: int) -> int:
        return i

    def __neg__(self) -> Rich:
        return self

    def __bool__(self) -> bool:
        return True

    def __iter__(self) -> Iterator[int]:
        return iter([1])

    def __enter__(self) -> Rich:
        return self

    def __exit__(self, a: object, b: object, c: object) -> None:
        pass


class Level(IntEnum):
    LOW = 1
    HIGH = 2


class Err(Exception):
    pass


class SelfIterator:
    def __iter__(self) -> SelfIterator:
        return self

    def __next__(self) -> bool:
        return True

    def __value__(self) -> int:
        return 1


class GivesIterator:
    def __iter__(self) -> Iterator[int]:
        return iter([1])


class GivesList:
    def __iter__(self) -> list[int]:
        return [1]


class UnusedParameter[T, U]:
    v: list[U]

    def __init__(self) -> None:
        self.v = []

    def get(self, i: int) -> U:
        return self.v[i]


class Source[T, U](ABC):
    @abstractmethod
    def get(self) -> U: ...


class Pair[T, U](ABC):
    @abstractmethod
    def a(self) -> T: ...

    @abstractmethod
    def b(self) -> U: ...


class Sink[T](ABC):
    @abstractmethod
    def put(self, v: T) -> None: ...


@final
class Sealed[T]:
    def get(self) -> T:
        raise Err()


def gen(n: int) -> Iterator[int]:
    yield n


def fail() -> NoReturn:
    raise Err()


def generated() -> Iterator[D]:
    yield D()


def structural_iterables(a: SelfIterator, b: GivesIterator, c: GivesList) -> None:
    i: Iterator[int] = a  # ERR 'SelfIterator' has '__iter__' but does not derive 'Iterator[...]' -- NatPy does not synthesize an adapter for structural Iterator
    j: Iterator[int] = b  # ERR incompatible type: 'GivesIterator' is not assignable to '_Iterator[int]'
    k: Iterable[int] = c  # ERR 'GivesList' has '__iter__' but does not derive 'Iterable[...]' -- NatPy does not synthesize an adapter for structural Iterable
    m: Iterable[int] = b
    n: Iterable[str] = b  # ERR cannot convert 'GivesIterator' to '_Iterable[str]': type parameter 'T' of '_Iterable': value type 'int' cannot be narrowed to


def generic_slots(a: UnusedParameter[int, str], b: Source[int, C], c: Source[int, D], d: Pair[D, C], e: Sink[D]) -> None:
    i: UnusedParameter[str, int] = a  # ERR cannot convert 'UnusedParameter[int, str]' to 'UnusedParameter[str, int]': type parameter 'U' of 'UnusedParameter' is invariant:
    j: Source[str, D] = b  # ERR cannot convert 'Source[int, C]' to 'Source[str, D]': type parameter 'U' of 'Source': 'C' does not convert to 'D'
    k: Source[str, C] = c
    m: Pair[C, D] = d  # ERR cannot convert 'Pair[D, C]' to 'Pair[C, D]': type parameter 'U' of 'Pair': 'C' does not convert to 'D'
    n: Sink[C] = e  # ERR cannot convert 'Sink[D]' to 'Sink[C]': type parameter 'T' of 'Sink': 'C' does not convert to 'D'


def callables(a: Callable[[int, str], C], b: Callable[[], C], c: Callable[[], None]) -> None:
    i: Callable[[int, int], C] = a  # ERR cannot convert 'Callable[[int, str], C]' to 'Callable[[int, int], C]': parameter 2: value type 'int' cannot be narrowed to 'str'
    j: Callable[[int, str], D] = a  # ERR cannot convert 'Callable[[int, str], C]' to 'Callable[[int, str], D]': its result: 'C' does not convert to 'D'
    k: Callable[[int], C] = a  # ERR cannot convert 'Callable[[int, str], C]' to 'Callable[[int], C]': it takes 2 parameters, the slot passes 1 (wrap it in a lambda
    m: Callable[[int], C] = b  # ERR cannot convert 'Callable[[], C]' to 'Callable[[int], C]': it takes 0 parameters, the slot passes 1
    n: Callable[[], int] = c  # ERR cannot convert 'Callable[[], None]' to 'Callable[[], int]': its result: a '-> None' result is None, which the non-nullable 'int'


def callable_of_a_bounded_parameter[T: C](a: Callable[[int], T]) -> None:
    i: Callable[[int], C] = a
    j: Callable[[str], C] = a  # ERR cannot convert 'Callable[[int], T]' to 'Callable[[str], C]': parameter 1: 'str' does not convert to 'int'


def nested_slots(a: list[Callable[[int], int]], b: Iterable[tuple[int, str]], c: Iterable[int | None], d: Iterable[Level]) -> None:
    i: list[Callable[[], int]] = a  # ERR cannot convert 'list[Callable[[int], int]]' to 'list[Callable[[], int]]': type parameter 'T' of 'list' is invariant:
    j: Iterable[Callable[[], int]] = a  # ERR cannot convert 'list[Callable[[int], int]]' to '_Iterable[Callable[[], int]]': type parameter 'T' of '_Iterable': it takes 1
    k: Iterable[Callable[[int], str]] = a  # ERR cannot convert 'list[Callable[[int], int]]' to '_Iterable[Callable[[int], str]]': type parameter 'T' of '_Iterable': its result:
    m: Iterable[tuple[str, str]] = b  # ERR cannot convert '_Iterable[tuple[int, str]]' to '_Iterable[tuple[str, str]]': type parameter 'T' of '_Iterable': 'tuple[int, str]'
    n: Iterable[int] = c  # ERR cannot convert '_Iterable[int | None]' to '_Iterable[int]': type parameter 'T' of '_Iterable': a nullable 'int' cannot narrow to
    o: Iterable[C] = d  # ERR cannot convert '_Iterable[Level]' to '_Iterable[C]': type parameter 'T' of '_Iterable': value type 'Level' cannot be narrowed to
    p: Iterable[float] = d


def maybe_a_range(r: range | None, c: bool) -> None:
    i: Iterable[int] | None = r  # ERR a 'range | None' does not convert to '_Iterable[int] | None': narrow it with 'is not None' first
    j: Iterable[int] = r if c else [1]  # ERR value may be None: '_Sequence[int] | None' assigned to a non-nullable target of type '_Iterable[int]' (narrow it with 'is not
    if r is not None:
        k: Iterable[int] | None = r


def casts(a: Iterable[Sealed[D]], b: C) -> None:
    i: Iterable[Sealed[C]] = a  # ERR cannot convert '_Iterable[Sealed[D]]' to '_Iterable[Sealed[C]]': nested type 'Sealed' cannot use a variance view: 'Sealed' is
    j = cast(Iterable[Sealed[C]], a)  # ERR cast from '_Iterable[Sealed[D]]' to '_Iterable[Sealed[C]]': nested type 'Sealed' cannot use a variance view: 'Sealed' is @final,
    k = cast(C, generated())  # ERR cast from '_Iterator[D]' to 'C': unrelated types -- neither is a sound variance conversion or a subtype of the other
    m = cast(D, b)
    n = cast(Rich, b)  # ERR cast from 'C' to 'Rich': unrelated types -- neither is a sound variance conversion or a subtype of the other


def bare_callables(a: list[Callable], b: list[Callable[[int], int]], c: Callable) -> None:
    i: Iterable[Callable[[int], int]] = a  # ERR cannot convert 'list[Callable]' to '_Iterable[Callable[[int], int]]': type parameter 'T' of '_Iterable': 'Callable' has no
    j: Iterable[Callable] = b  # ERR cannot convert 'list[Callable[[int], int]]' to '_Iterable[Callable]': type parameter 'T' of '_Iterable': 'Callable[[int], int]'
    k: Iterable[Callable] = a
    m: Callable[[int], int] = c  # ERR incompatible type: 'Callable' is not assignable to 'Callable[[int], int]'


def nested_conditionals(a: Source[int, D], b: Source[str, D], c: bool, d: bool) -> None:
    i: Source[object, C] = a if c else (b if d else a)
    j: Iterable[object] = [1] if c else ([C()] if d else (1, 2))


def what_an_or_leaves_untyped(n: int, c: C | None, p: tuple[int, int]) -> None:
    a = n or []  # ERR cannot infer element type of empty list literal '[]' -- add an explicit annotation, e.g. 'x: list[int] = []'
    b = n or set()  # ERR cannot infer the type arguments of 'set()' -- write them, e.g. 'set[object]()', or annotate the variable
    d = c or list()  # ERR cannot infer the type arguments of 'list()' -- write them, e.g. 'list[object]()', or annotate the variable
    e = p or dict()  # ERR cannot convert 'dict' to '_Collection[int]': type parameter 'T' of '_Collection': 'K' does not convert to 'int'
    f = missing or []  # ERR name 'missing' is not defined
    g = [] or missing  # ERR name 'missing' is not defined
    h = missing or fail()  # ERR name 'missing' is not defined
    i = None or fail()
    j = c or fail()
    j.m()


def joined_operands(
    p: tuple[C, D], q: tuple[int, int] | None, f: tuple[float, ...], n: Sequence[int], s: set[int], m: Mapping[str, int], c: bool, d: bool
) -> None:
    a: int = p and [1] and p  # ERR incompatible type: 'tuple[C, D]' is not assignable to 'int'
    b: int = q and f and f  # ERR value may be None: 'object | None' assigned to a non-nullable target of type 'int' (narrow it with 'is not None' first, or  # ERR incompatible type: 'tuple[int, int]' is not assignable to 'int'
    e: int = (1, 2) or ["a"] or n  # ERR incompatible type: 'str' is not assignable to 'int'  # ERR incompatible type: 'tuple[int, int]' is not assignable to 'int'
    g: int = ([[]] or (None,)) if c else 1.5  # ERR incompatible type: 'list[list]' is not assignable to 'int'
    h: Iterable[C] = s if c else ([2.5] if d else gen(1))  # ERR incompatible type: 'float' is not assignable to 'C'  # ERR cannot convert 'set[int]' to '_Iterable[C]': type parameter 'T' of '_Iterable': value type 'int' cannot be narrowed to 'C' --  # ERR incompatible type: 'float' is not assignable to 'C'  # ERR cannot convert 'Generator[int]' to '_Iterable[C]': type parameter 'T' of '_Iterable': value type 'int' cannot be narrowed to 'C'  # ERR incompatible type: 'float' is not assignable to 'C'
    i: Iterable[object] = 1 if c else (m if d else C())  # ERR incompatible type: 'int' is not assignable to '_Iterable[object]'
    j: Sequence[float] = ([] if d else (1, None)) if c else (1, None)  # ERR incompatible type: 'tuple[int | None, int | None]' is not assignable to '_Sequence[float]'
    k: int = f or (1, 2)  # ERR incompatible type: '_VarTuple[float]' is not assignable to 'int'
    o: int = f or (1, None)  # ERR incompatible type: '_VarTuple[float]' is not assignable to 'int'


def joined_with_a_parameter[T](t: T, p: tuple[C, D], xs: list[int], c: C | None) -> None:
    a: int = t and p and xs  # ERR incompatible type: 'T' is not assignable to 'int'
    b: int = (missing, 1) or (missing, 2)  # ERR name 'missing' is not defined  # ERR name 'missing' is not defined  # ERR incompatible type: 'tuple' is not assignable to 'int'
    d: int = c or generated()  # ERR incompatible type: 'C' is not assignable to 'int'


def what_a_conditional_leaves_untyped(n: int) -> None:
    a = 1 if [] else 2
    b = [] if n else {}
    c = None if n else []  # ERR cannot infer element type of empty list literal '[]' -- add an explicit annotation, e.g. 'x: list[int] = []'


def bare_containers_inside(c: bool) -> None:
    a: Iterable[list[int]] = [list()] if c else [1]  # ERR incompatible type: 'int' is not assignable to 'list[int]'  # ERR incompatible type: 'int' is not assignable to 'list[int]'
    b: Sequence[list[int]] = [[]] or [1]  # ERR incompatible type: 'int' is not assignable to 'list[int]'  # ERR cannot convert '_Sequence[object]' to '_Sequence[list[int]]': type parameter 'T' of '_Sequence': 'object' has  # ERR incompatible type: 'int' is not assignable to 'list[int]'
    d: Iterable[tuple[list[int], int]] = [(list(), "a")]  # ERR incompatible type: 'str' is not assignable to 'int'


def nullable_on_both_sides(x: Iterable[int | None], y: Iterable[Iterable[int | None] | None]) -> None:
    a: Iterable[str | None] = x  # ERR cannot convert '_Iterable[int | None]' to '_Iterable[str | None]': type parameter 'T' of '_Iterable': value type 'int'
    b: Iterable[Iterable[str | None] | None] = y  # ERR type parameter 'T' of '_Iterable': type parameter 'T' of '_Iterable': value type 'int' cannot be narrowed to 'str'


def __main__() -> int:
    return 0
