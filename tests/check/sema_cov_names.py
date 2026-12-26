# Names and attributes read as values: modules, classes, methods, enums and exceptions, each line's exact diagnostics (testing.md §4).
from __future__ import annotations

import cython
import math
from enum import Enum, IntEnum, StrEnum
from functools import lru_cache
from typing import Callable, ClassVar, Final, overload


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


class Color(Enum):
    RED = 1
    GREEN = 2


class Level(IntEnum):
    LOW = 1
    HIGH = 2


class Mode(StrEnum):
    A = "a"
    B = "b"


class Err(Exception):
    pass


class Statics:
    @staticmethod
    def nothing(a: int) -> None:
        pass

    @staticmethod
    def spread(*a: int) -> int:
        return 1

    @staticmethod
    @overload
    def two(a: int) -> int: ...

    @staticmethod
    @overload
    def two(a: str) -> str: ...

    @staticmethod
    def two(a: object) -> object:
        return a


class Above:
    f: int = 3
    k: ClassVar[int] = 1

    @property
    def p(self) -> int:
        return 1

    @p.setter
    def p(self, v: int) -> None:
        pass

    @property
    def read_only(self) -> int:
        return 1

    def m(self) -> int:
        return 1

    @overload
    def n(self, a: int) -> int: ...

    @overload
    def n(self, a: str) -> str: ...

    def n(self, a: object) -> object:
        return a


class GenericDefaults[T]:
    f: int = 3
    k: ClassVar[int] = 1


class OwnFlag(Exception):
    __suppress_context__: str = "a"


class Constants:
    limit: Final[int] = 3


def fn(a: int, b: str = "x") -> int:
    return a


class Below(Above):
    def reads(self) -> None:
        a = super().p
        b = super().m  # ERR 'super().m' can only be called, not used as a value: wrap the call in a method of this class and use that
        c = super().nope  # ERR 'super().nope' names no property or method of a base class: write 'self.nope'
        d = super().f  # ERR 'super().f' names no property or method of a base class: write 'self.f'
        super().p = 3  # ERR 'super().p' cannot be assigned: write 'self.p = ...'
        super().read_only = 3  # ERR 'super().read_only' cannot be assigned: write 'self.read_only = ...'
        e = super().k  # ERR 'super().k' names no property or method of a base class: write 'self.k'

    @classmethod
    def reads_class(cls) -> int:
        a = cls.k
        cls.k = 3  # ERR cannot assign class variable 'k' through an instance or 'cls' -- assign it on the class that declares it ('Above.k = ...')
        b = cls.f  # ERR cannot read instance attribute 'f' through 'cls' in a classmethod -- there is no instance to read it from
        c = cls.nope  # ERR 'Below' object has no attribute 'nope'
        return a


class NoBase:
    def reads(self) -> None:
        a = super().p  # ERR 'super().p' names no property or method of a base class: write 'self.p'
        super().p = 1  # ERR 'super().p' cannot be assigned: write 'self.p = ...'


eval: int = 3


def static_methods_as_values() -> None:
    a: Callable[[int], None] = Statics.nothing
    b: Callable[[int], int] = Statics.spread  # ERR 'spread' collects *args or **kwargs, so it has no fixed Callable signature as a value -- wrap it in a lambda
    c: Callable[[int], int] = Statics.two
    d: Callable[[float], float] = Statics.two  # ERR no signature of 'two' matches Callable[[...], float]; available: (int) -> int, (str) -> str
    e = Statics.two  # ERR 'two' is declared with @overload and cannot be used as a value (functions-and-calls.md §11) -- call it, annotate the target with
    f: Callable[[str], str] | None = Statics.two
    g: Callable[[int], None] | None = Statics.nothing


def bound_methods_as_values(a: Above) -> None:
    b: Callable[[int], int] = a.n
    c: Callable[[float], float] = a.n  # ERR no signature of 'n' matches Callable[[...], float]; available: (int) -> int, (str) -> str
    d = a.n  # ERR 'n' is declared with @overload and cannot be used as a value (functions-and-calls.md §11) -- call it, annotate the target with
    e: Callable[[], int] | None = a.m
    f = a.m.x


def modules_as_values() -> None:
    a = math
    b = math.nope  # ERR module 'math' has no attribute 'nope'
    c = math.sqrt.nope  # ERR 'function' object has no attribute 'nope'
    d = math.__nope  # ERR module 'math' has no attribute '__nope'
    e = math.__nope__
    f = math.sqrt
    g = math.__name__


def class_attributes(t: type[Above], n: int) -> None:
    a = Above.f
    b = Above.k
    Above.k = 3
    Below.k = 3  # ERR assign the class variable through the class that declares it ('Above.k = ...'): CPython would give 'Below' a separate attribute
    t.k = 3  # ERR assign the class variable through the class that declares it ('Above.k = ...'): CPython would give 'Above' a separate attribute
    c = t.k
    d = t.f  # ERR 'Above.f' is an instance field with no class-body value: read it from an instance, or declare a class variable ('f: ClassVar[T] =
    e = GenericDefaults.f
    f = GenericDefaults.k
    g = GenericDefaults[int].k
    h = Above.nope  # ERR type object 'Above' has no attribute 'nope'
    Above.f = 3  # ERR 'Above.f' is an instance attribute: assigning it on the class is not supported -- declare it 'f: ClassVar[T] = ...' for state the


def shadowed_primitive(int: C) -> None:
    a = int.x
    b = int.nope  # ERR 'C' object has no attribute 'nope'


@lru_cache
def cached(a: int) -> int:
    return a


def cached_functions() -> None:
    a = cached.cache_info  # ERR 'function' object has no attribute 'cache_info' as a value: call it
    b = cached.cache_clear  # ERR 'function' object has no attribute 'cache_clear' as a value: call it
    c = cached.nope  # ERR 'function' object has no attribute 'nope'


chosen: type[Above] = Above


def through_a_class_variable() -> None:
    chosen.k = 3  # ERR assign the class variable through the class that declares it ('Above.k = ...'): CPython would give 'Above' a separate attribute
    a = chosen.f  # ERR 'Above.f' is an instance field with no class-body value: read it from an instance, or declare a class variable ('f: ClassVar[T] =


def defaults_read_attributes(a: int = C().x, b: int = C().nope, c: int = 1) -> int:  # ERR 'C' object has no attribute 'nope'
    return a


class Instances:
    x: int = 1

    @classmethod
    def reads(cls) -> int:
        a = cls.x  # ERR cannot read instance attribute 'x' through 'cls' in a classmethod -- there is no instance to read it from
        return Instances().x


def own_flag(e: OwnFlag) -> None:
    a: int = e.__suppress_context__  # ERR incompatible type: 'str' is not assignable to 'int'


def classes_as_iterables(o: object, k: KeyError) -> None:
    a = list(KeyError)  # ERR 'type' object is not iterable
    b = sorted(type(k))  # ERR incompatible type: 'type' is not assignable to '_Iterable[T]'
    for c in o.__class__:  # ERR 'type' object is not iterable
        pass
    for d in type(k):  # ERR 'type' object is not iterable
        pass
    e = C.__nope__


def primitive_types() -> None:
    a = int.real  # ERR type object 'int' has no attribute 'real' in NatPy
    b = float.nope  # ERR type object 'float' has no attribute 'nope' in NatPy
    c = bool.__nope__  # ERR type object 'bool' has no attribute '__nope__' in NatPy
    d = int.__name__
    e = int.__qualname__
    f = int.__class__


def names_of_values(c: C, t: type, u: type[C], o: object) -> None:
    a = c.__name__  # ERR '__name__' is not supported on this expression -- only a class/type value (a bare class name, type(x), x.__class__) or a
    b = t.__name__
    d = u.__name__
    e = type(o).__name__
    f = c.__class__.__name__
    g = fn.__name__
    h = fn.nope  # ERR 'function' object has no attribute 'nope'
    i = c.__cause__  # ERR 'C' object has no attribute '__cause__'
    j = c.__suppress_context__  # ERR 'C' object has no attribute '__suppress_context__'
    k = c.__context__  # ERR 'C' object has no attribute '__context__'


def exceptions(e: Err, f: KeyError) -> None:
    a: int = e.args  # ERR incompatible type: '_VarTuple[object | None]' is not assignable to 'int'
    b: int = e.__cause__  # ERR value may be None: 'Exception | None' assigned to a non-nullable target of type 'int' (narrow it with 'is not None' first, or  # ERR incompatible type: 'Exception' is not assignable to 'int'
    c: int = f.__suppress_context__
    d = f.nope  # ERR 'KeyError' object has no attribute 'nope'
    g = e.nope  # ERR 'Err' object has no attribute 'nope'


def bounded_exceptions[T: Err](e: T) -> None:
    a: int = e.args  # ERR incompatible type: '_VarTuple[object | None]' is not assignable to 'int'
    b: int = e.__cause__  # ERR value may be None: 'Exception | None' assigned to a non-nullable target of type 'int' (narrow it with 'is not None' first, or  # ERR incompatible type: 'Exception' is not assignable to 'int'
    c: int = e.__suppress_context__


def bare_enums(a: Enum, b: IntEnum, c: StrEnum) -> None:
    d: str = a.name
    e: int = a.value  # ERR incompatible type: 'object' is not assignable to 'int'
    f = a.nope  # ERR 'nope' is not available on type parameter '__E0' (its bound 'Enum' is not a class this module can see) -- give it a bound, e.g.
    g: str = b.value  # ERR incompatible type: 'int' is not assignable to 'str'
    h = b.name  # ERR '.name' needs a concrete enum class: a bare 'IntEnum'/'StrEnum' erases to its underlying int/str (value-vs-reference.md §7), so
    i = b.nope
    j: int = c.value  # ERR incompatible type: 'str' is not assignable to 'int'
    k = c.name  # ERR '.name' needs a concrete enum class: a bare 'IntEnum'/'StrEnum' erases to its underlying int/str (value-vs-reference.md §7), so


def bounded_enums[E: Enum, F: IntEnum, G: StrEnum](a: E, b: F, c: G) -> None:
    d: int = a.name  # ERR incompatible type: 'str' is not assignable to 'int'
    e: int = a.value  # ERR incompatible type: 'object' is not assignable to 'int'
    f = a.nope  # ERR 'nope' is not available on type parameter 'E' (its bound 'Enum' is not a class this module can see) -- give it a bound, e.g. '[E:
    g: str = b.value  # ERR incompatible type: 'int' is not assignable to 'str'
    h = b.name  # ERR '.name' needs a concrete enum class: a bare 'IntEnum'/'StrEnum' erases to its underlying int/str (value-vs-reference.md §7), so
    i = b.nope  # ERR 'nope' is not available on type parameter 'F' (its bound 'IntEnum' is not a class this module can see) -- give it a bound, e.g.
    j: int = c.value  # ERR incompatible type: 'str' is not assignable to 'int'
    k = c.name  # ERR '.name' needs a concrete enum class: a bare 'IntEnum'/'StrEnum' erases to its underlying int/str (value-vs-reference.md §7), so


def enum_members(l: Level, m: Mode, c: Color) -> None:
    a = l.nope  # ERR 'Level' object has no attribute 'nope'
    b = m.nope  # ERR 'Mode' object has no attribute 'nope'
    d = l.bit_length  # ERR 'Level' object has no attribute 'bit_length'
    e = m.upper
    f = c.nope  # ERR 'Color' object has no attribute 'nope'
    g: str = l.value  # ERR incompatible type: 'int' is not assignable to 'str'
    h: int = l.name  # ERR incompatible type: 'str' is not assignable to 'int'
    Color.RED = 3  # ERR cannot assign to an enum member 'RED'  # ERR incompatible type: 'int' is not assignable to 'Color'


def type_parameters[T, S: (C, D)](t: T, s: S) -> None:
    a = t.nope  # ERR 'nope' is not available on type parameter 'T' -- give it a bound, e.g. '[T: SomeBase]'
    b = s.nope  # ERR 'nope' is not available on every type in the constraint set of 'S' (C, D)
    c = s.x
    s.x = 3
    s.p = 3
    missing.x: int = 3  # ERR name 'missing' is not defined


def shadowed_modules(math: C) -> None:
    a = math.x
    b = math.nope  # ERR 'C' object has no attribute 'nope'


def nested_modules() -> None:
    f = lambda eval: eval + 1
    a = eval + "a"  # ERR no matching operator overload for 'int + str': neither operand defines a compatible '__add__'/'__radd__'


def constants_are_not_assigned(k: Constants) -> None:
    Color.RED = Color.GREEN  # ERR cannot assign to an enum member 'RED'
    Constants.limit = 4  # ERR cannot assign to a Final constant 'limit'
    k.limit = 4  # ERR cannot assign to a Final constant 'limit'
    k.limit += 1  # ERR cannot assign to a Final constant 'limit'


def missing_modules_attributes() -> None:
    a = cython.nope
    b = missing  # ERR name 'missing' is not defined
    c = b.nope
    math = missing  # ERR name 'missing' is not defined
    d = math.nope  # ERR module 'math' has no attribute 'nope'


def __main__() -> int:
    return 0
