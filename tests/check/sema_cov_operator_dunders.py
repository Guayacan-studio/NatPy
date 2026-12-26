# Operators of classes, type parameters, tuples and native numbers, and comparisons: each line's exact diagnostics (testing.md §4).
from __future__ import annotations

import cython
from collections import OrderedDict
from collections.abc import Iterable, Iterator
from cython.libc.stdint import int32_t, int64_t, uint32_t, uint64_t, uint8_t
from cython.libcpp import unordered_set, vector
from dataclasses import dataclass
from enum import Enum
from typing import Callable, ClassVar, overload

from natpy import value_type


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


@value_type
@dataclass
class V:
    a: int
    b: float = 0.0


class Color(Enum):
    RED = 1
    GREEN = 2


class Ops:
    def __add__(self, f: Callable[[int], int]) -> int:
        return f(1)

    def __sub__(self, k: uint8_t) -> Ops:
        return self

    def __mul__(self, k: float) -> Ops:
        return self

    def __mod__(self, k: list[int]) -> Ops:
        return self

    def __xor__(self) -> int:
        return 1

    def __floordiv__(self, k: int) -> None:
        pass

    def __matmul__(self, k: int) -> str:
        return "a"

    def __rpow__(self, k: int) -> Ops:
        return self

    def __pow__(self, k: int) -> Ops:
        return self

    @overload
    def __or__(self, k: int) -> int: ...

    @overload
    def __or__(self, k: str) -> str: ...

    def __or__(self, k: object) -> object:
        return k

    def __and__(self) -> int:
        return 1

    def __lshift__[T](self, k: list[T]) -> T:
        return k[0]

    def __rshift__[T: C](self, k: T) -> T:
        return k

    def __truediv__[T](self, k: int) -> list[T]:
        return []


class VariadicOps:
    def __add__(self, a: int, *rest: int) -> int:
        return a


class Reflected:
    def __radd__(self, a: int) -> int:
        return a

    def __eq__(self, a: object) -> int:
        return 1

    def __ne__(self, a: object) -> None:
        pass


class HoldsT[T]:
    def __contains__(self, k: T) -> bool:
        return True


class TakesItems:
    def __add__(self, a: Iterable[int]) -> int:
        return 1

    def __sub__(self, a: list[object]) -> int:
        return 1

    def __mul__(self, a: object) -> int:
        return 1


class TakesNarrow:
    def __floordiv__(self, k: bool) -> int:
        return 1

    def __truediv__(self, k: cython.double) -> int:
        return 1


class SubOps(Ops):
    pass


class HoldsNone:
    def __contains__(self, k: None) -> bool:
        return True


class HoldsC:
    def __contains__(self, k: C) -> bool:
        return True


class Sub(Rich):
    pass


def fn(a: int, b: str = "x") -> int:
    return a


def ident[T](a: T) -> T:
    return a


class TwoOperands:
    def __add__(self, a: int, b: int) -> int:  # ERR 'TwoOperands.__add__' must take the operand, and nothing else without a default
        return a

    def __radd__(self, a: int = 1, b: int = 2) -> int:
        return a


class NoParameter:
    def __contains__(self) -> bool:
        return True

    def __eq__(self) -> bool:  # ERR 'NoParameter.__eq__' must take the operand, and nothing else without a default
        return True


def takes_a_callable(o: Ops, g: Callable[[int], int], h: Callable[[str], int], i: Callable[[], int]) -> None:
    a = o + g
    b = o + h  # ERR cannot convert 'Callable[[str], int]' to 'Callable[[int], int]': parameter 1: value type 'int' cannot be narrowed to 'str' --
    c = o + i  # ERR cannot convert 'Callable[[], int]' to 'Callable[[int], int]': it takes 0 parameters, the slot passes 1
    d = o + fn  # ERR cannot convert 'Callable[[int, str], int]' to 'Callable[[int], int]': it takes 2 parameters, the slot passes 1 (wrap it in a
    e = o + (lambda x: x)
    f = o + ident
    j = o + len  # ERR len() argument must be a builtin container or a class defining '__len__'
    k = o + 1  # ERR no matching operator overload for 'Ops + int': neither operand defines a compatible '__add__'/'__radd__'
    l = o + missing  # ERR name 'missing' is not defined
    m = o + C.m  # ERR 'C.m' is an instance method and has no bound receiver here -- read it from an instance ('obj.m') or wrap the call in a lambda


def dunder_operands(o: Ops, u: uint8_t, d: cython.double, s: list[str], n: list[int], f: float) -> None:
    a = o - u
    b = o - d  # ERR no matching operator overload for 'Ops - double': neither operand defines a compatible '__sub__'/'__rsub__'
    c = o - 1
    e = o - 1.5  # ERR no matching operator overload for 'Ops - float': neither operand defines a compatible '__sub__'/'__rsub__'
    g = o - f  # ERR no matching operator overload for 'Ops - float': neither operand defines a compatible '__sub__'/'__rsub__'
    h = o * 1
    i = o * True
    j = o * "a"  # ERR no matching operator overload for 'Ops * str': neither operand defines a compatible '__mul__'/'__rmul__'
    k = o % n
    l = o % s  # ERR cannot convert 'list[str]' to 'list[int]': type parameter 'T' of 'list' is invariant: 'str' does not exactly match 'int'
    m = o % [1]
    p = o ^ 1  # ERR no matching operator overload for 'Ops ^ int': neither operand defines a compatible '__xor__'/'__rxor__'
    q = o & 1  # ERR no matching operator overload for 'Ops & int': neither operand defines a compatible '__and__'/'__rand__'
    r = o | 1.5  # ERR no matching operator overload for 'Ops | float': neither operand defines a compatible '__or__'/'__ror__'
    t = o << s
    v = o << 1  # ERR no matching operator overload for 'Ops << int': neither operand defines a compatible '__lshift__'/'__rlshift__'
    w = o >> o  # ERR type argument 'Ops' does not satisfy the bound 'C' of type parameter 'T' of '__rshift__'
    x = o / 1  # ERR cannot infer type parameter 'T' of '__truediv__' from an operand of type 'int'
    y: int = o // 1  # ERR cannot assign None to a value of type 'int': its type is not nullable here (write 'int | None' on the target to allow None)


def pow_of_classes(o: Ops) -> None:
    a: int = pow(o, 2)  # ERR pow() takes numbers, not 'Ops'  # ERR incompatible type: 'float' is not assignable to 'int'
    b: int = pow(2, o)  # ERR pow() takes numbers, not 'Ops'  # ERR incompatible type: 'float' is not assignable to 'int'
    c = pow(o, "a")  # ERR pow() takes numbers, not 'Ops'  # ERR pow() takes numbers, not 'str'


def through_a_bound[T: Ops, S: SubOps, U: (int, str), N](t: T, s: S, u: U, n: N) -> None:
    a: int = t @ 1  # ERR incompatible type: 'str' is not assignable to 'int'
    b: int = s @ 1  # ERR incompatible type: 'str' is not assignable to 'int'
    c = t | 1  # ERR '__or__' of type parameter bound 'Ops' is declared with @overload and cannot be reached through the type parameter
    d: int = t * 1.5  # ERR incompatible type: 'T' is not assignable to 'int'
    e: int = 2 ** t  # ERR incompatible type: 'T' is not assignable to 'int'
    f = t // 1
    g: int = u + u
    h = n + n  # ERR '__add__' is not available on type parameter 'N' -- give it a bound, e.g. '[N: SomeBase]'
    i = 1 + n  # ERR '__radd__' is not available on type parameter 'N' -- give it a bound, e.g. '[N: SomeBase]'


def through_a_reflected_dunder[T: Reflected](t: T, r: Reflected) -> None:
    a: str = 1 + t  # ERR incompatible type: 'int' is not assignable to 'str'
    b: int = r == r
    c = r != r


def held_by_a_parameter[T](h: HoldsT[None], k: HoldsT[T], t: T, u: T | None) -> None:
    a = None in h
    b = t in k
    c = u in k


def items_as_operands(i: TakesItems, a: list[int], b: list[str], c: tuple[int, int], v: VariadicOps, o: object) -> None:
    d: str = i + a  # ERR incompatible type: 'int' is not assignable to 'str'
    e = i + b  # ERR no matching operator overload for 'TakesItems + list': neither operand defines a compatible '__add__'/'__radd__'
    f: str = i + c  # ERR no matching operator overload for 'TakesItems + tuple': neither operand defines a compatible '__add__'/'__radd__'
    g: str = i - a  # ERR cannot convert 'list[int]' to 'list[object]': type parameter 'T' of 'list' is invariant: 'int' does not exactly match 'object'  # ERR incompatible type: 'int' is not assignable to 'str'
    h: str = i * o  # ERR incompatible type: 'int' is not assignable to 'str'
    j: str = v + 1  # ERR incompatible type: 'int' is not assignable to 'str'


def narrow_operands(t: TakesNarrow, c: type[C], u: uint32_t, i: int64_t) -> None:
    a = t // 1  # ERR no matching operator overload for 'TakesNarrow // int': neither operand defines a compatible '__floordiv__'/'__rfloordiv__'
    b = t / c  # ERR no matching operator overload for 'TakesNarrow / type': neither operand defines a compatible '__truediv__'/'__rtruediv__'
    d: str = u + i  # ERR incompatible type: 'cython.libc.stdint.int64_t' is not assignable to 'str'


def generated_tuples() -> Iterator[tuple[int, int]]:
    yield 1, 2


def generated_operands() -> None:
    a = generated_tuples() + (1, 2)  # ERR unsupported operand types for '+': 'Generator[tuple[int, int]]' and 'tuple[int, int]'


def containers_compared(
    e: tuple[()], f: frozenset[int], l: list[int | None], t: tuple[int, int], o: OrderedDict[str, int], x: list[object], y: list[uint8_t],
    n: int32_t, c: bool
) -> None:
    a = {"a": [1]} != [(1, 2)]
    b = (1, 2) > e
    d = f < [[1]]  # ERR cannot compare 'frozenset[int]' and 'list[list[int]]' with '<'  # ERR the comparison dunder does not accept that operand
    g = [(1, 2)] == l
    h = t != (1, None)
    i = n > (1 if c else "a")
    j = x > y  # ERR '>' not supported between 'list[object]' and 'list[cython.libc.stdint.uint8_t]'
    k = o <= t


def native_numbers_or_none(u: uint64_t, v: uint64_t | None, b: cython.bint) -> None:
    a = u - v  # ERR cannot apply operator '-' to a possibly-None value of type 'cython.libc.stdint.uint64_t
    c = v - u  # ERR cannot apply operator '-' to a possibly-None value of type 'cython.libc.stdint.uint64_t
    d = b % v  # ERR cannot apply operator '%' to a possibly-None value of type 'cython.libc.stdint.uint64_t


def containers_ordered[T](
    a: list[T], b: list[int], c: list[list[C]], d: list[list[int]], e: tuple[tuple[int | None, int], int], f: tuple[T, int],
    g: tuple[int, int], x: list[object], y: list[uint64_t]
) -> None:
    h = a > b
    i = b > a
    j = c > d  # ERR '>' not supported between 'list[list[C]]' and 'list[list[int]]'
    k = e < e
    l = f <= ()
    m = g <= f
    n = x <= y  # ERR '<=' not supported between 'list[object]' and 'list[cython.libc.stdint.uint64_t]'
    o = y <= x  # ERR '<=' not supported between 'list[cython.libc.stdint.uint64_t]' and 'list[object]'
    p = e < ((1, 2), 3)


def tuples_ordered(a: tuple[tuple[int, int], int]) -> None:
    b = a < a
    c = [1] == list()


def displays_of_other_shapes(
    a: list[type[C]], b: tuple[int, int, int], c: tuple[C, ...], d: unordered_set[int], e: tuple[uint8_t, uint64_t], f: list[uint64_t],
    g: tuple[uint64_t, int] | None
) -> None:
    h = {(1, 2)} == a
    i = {"a": (1, 2)} < b
    j = c != {1: []}  # ERR incompatible type: 'int' is not assignable to 'C'
    k = f != [1, 2.5]
    l = {(1, 2)} != d  # ERR cannot compare 'set[tuple[int, int]]' and 'cython.libcpp.unordered_set[int]' with '!='
    m = (1, None) == b  # ERR cannot compare incompatible types 'tuple[int, None]' and 'tuple[int, int, int]' with '==': neither is a subtype of the other
    n = (1, None) == e  # ERR cannot compare incompatible types 'tuple[int, None]' and 'tuple[cython.libc.stdint.uint8_t, cython.libc.stdint.uint64_t]' with
    o = b == g  # ERR cannot compare incompatible types 'tuple[int, int, int]' and 'tuple[cython.libc.stdint.uint64_t, int]' with '==': their elements


def chained(a: C | None, b: object, c: uint8_t) -> None:
    d = a in b == c  # ERR 'in' requires a builtin container or a class defining '__contains__'


def members_of_a_parameter[T](x: T, t: type[T]) -> None:
    a = x in t  # ERR 'in' requires a builtin container or a class defining '__contains__'
    for b in t:  # ERR 'type[T]' object is not iterable
        pass
    c = list(t)  # ERR 'type[T]' object is not iterable


def powers(x: int, y: float) -> None:
    a: int = 2 ** -1  # ERR incompatible type: 'float' is not assignable to 'int'
    b: str = 2 ** -x  # ERR incompatible type: 'int' is not assignable to 'str'
    c: int = 2 ** -0
    d: str = 2 ** -True  # ERR incompatible type: 'int' is not assignable to 'str'
    e: str = 2 ** -1.5  # ERR incompatible type: 'float' is not assignable to 'str'
    f = 2 ** -"a"  # ERR bad operand type for unary -: 'str' defines no '__neg__'
    g: str = 2 ** +x  # ERR incompatible type: 'int' is not assignable to 'str'


def tuples(t: tuple[int, str], v: tuple[int, ...] | None, n: tuple[int, int] | None) -> None:
    a: int = t + (missing, 1)  # ERR name 'missing' is not defined
    b: int = (missing,) + t  # ERR name 'missing' is not defined
    c: int = (*t, 1) + t  # ERR incompatible type: 'tuple[int, str, int, int, str]' is not assignable to 'int'
    d = t + v  # ERR cannot apply operator '+' to a possibly-None value of type '_VarTuple[int] | None': narrow it first ('if x is not None:' or  # ERR no matching operator overload for 'tuple + _VarTuple': neither operand defines a compatible '__add__'/'__radd__'
    e = t + n  # ERR cannot apply operator '+' to a possibly-None value of type 'tuple[int, int] | None': narrow it first ('if x is not None:' or  # ERR no matching operator overload for 'tuple + tuple': neither operand defines a compatible '__add__'/'__radd__'
    f: int = t * 2  # ERR incompatible type: 'tuple[int, str, int, str]' is not assignable to 'int'
    g: int = t * 40  # ERR incompatible type: '_VarTuple[object]' is not assignable to 'int'
    h: int = t * -1  # ERR incompatible type: '_VarTuple[object]' is not assignable to 'int'
    i = t * "a"  # ERR no matching operator overload for 'tuple * str': neither operand defines a compatible '__mul__'/'__rmul__'
    j = t * None  # ERR no matching operator overload for 'tuple * None': neither operand defines a compatible '__mul__'/'__rmul__'


def native_numbers(u: uint8_t, i: int32_t, l: uint64_t, f: cython.float, d: cython.double, b: cython.bint) -> None:
    c: str = u + u  # ERR incompatible type: 'cython.libc.stdint.int32_t' is not assignable to 'str'
    e: str = u + i  # ERR incompatible type: 'cython.libc.stdint.int32_t' is not assignable to 'str'
    g: str = i + l  # ERR incompatible type: 'cython.libc.stdint.uint64_t' is not assignable to 'str'
    h: str = u + f  # ERR incompatible type: 'cython.float' is not assignable to 'str'
    j: str = i + d  # ERR incompatible type: 'cython.double' is not assignable to 'str'
    k: str = b + i  # ERR incompatible type: 'cython.libc.stdint.int32_t' is not assignable to 'str'
    m: str = i + b  # ERR incompatible type: 'cython.libc.stdint.int32_t' is not assignable to 'str'
    n: str = b + b  # ERR incompatible type: 'int' is not assignable to 'str'
    o: str = -u  # ERR incompatible type: 'cython.libc.stdint.int32_t' is not assignable to 'str'
    p: str = ~b  # ERR incompatible type: 'int' is not assignable to 'str'
    q = ~d  # ERR bad operand type for unary ~: 'cython.double' defines no '__invert__'
    r: str = +f  # ERR incompatible type: 'cython.float' is not assignable to 'str'
    s: str = u << u  # ERR incompatible type: 'cython.libc.stdint.int32_t' is not assignable to 'str'
    t: str = b << b  # ERR incompatible type: 'int' is not assignable to 'str'
    v: str = u + 1.5  # ERR incompatible type: 'float' is not assignable to 'str'
    w: str = f + 1.5  # ERR incompatible type: 'cython.float' is not assignable to 'str'


def pointers(p: cython.pointer[cython.int], q: cython.pointer[uint8_t], b: cython.bint, u: uint8_t) -> None:
    a = p + b
    c = p + u
    d = p - q  # ERR unsupported pointer arithmetic 'cython.pointer[cython.int]' - 'cython.pointer[cython.libc.stdint.uint8_t]': a pointer is only
    e = p - p
    f = b + p
    g = p * 2  # ERR unsupported pointer arithmetic 'cython.pointer[cython.int]' * 'int': a pointer is only added to or subtracted from an integer, or
    h = p + 1.5  # ERR unsupported pointer arithmetic 'cython.pointer[cython.int]' + 'float': a pointer is only added to or subtracted from an integer,


def iterators(v: vector[int]) -> None:
    a = v.begin() + 1
    b = v.begin() - 1
    c = v.begin() * 2  # ERR no matching operator overload for 'vector_iterator * int': neither operand defines a compatible '__mul__'/'__rmul__'


def parsed_choices(c: bool, x: int | None, o: object) -> None:
    a = int(1 if c else "a")
    b = int(missing if c else 1)  # ERR name 'missing' is not defined
    d = int(C() if c else D())  # ERR int() argument must be a numeric primitive, a non-nullable str, or a class defining '__int__', not 'C'
    e = float(1 if c else None)  # ERR cannot convert a possibly-None value of type 'int | None': narrow it first ('if x is not None:' or 'assert x is not None')
    f = int((1 if c else "a") if c else 2.5)
    g = int(c and "a")
    h = int(1 if c else b"a")  # ERR int() argument must be a numeric primitive, a non-nullable str, or a class defining '__int__', not 'object'
    i = int(1 if c else C())  # ERR int() argument must be a numeric primitive, a non-nullable str, or a class defining '__int__', not 'object'
    j = int(x or "a")
    l = int({} if c else ident)  # ERR int() argument must be a numeric primitive, a non-nullable str, or a class defining '__int__'
    m = int(missing if c else o)  # ERR name 'missing' is not defined  # ERR int() argument must be a numeric primitive, a non-nullable str, or a class defining '__int__', not 'object'
    if isinstance(o, (int, float)):
        n = int(o if c else "a")
    k = int(x and "a")  # ERR int() argument must be a numeric primitive, a non-nullable str, or a class defining '__int__', not 'object'


def memberships(n: NoParameter, h: HoldsNone, c: HoldsC, s: set[object], f: frozenset[object], b: bool, k: KeyError, x: C | None) -> None:
    a = 1 in n  # ERR 'NoParameter.__contains__' must take the operand, and nothing else without a default
    d = None in h
    e = 1 in h  # ERR incompatible type: 'int' is not assignable to 'None'
    g = None in c  # ERR None cannot be tested for in 'HoldsC': its '__contains__' takes a non-nullable 'C' (declare the parameter 'C | None')
    i = D() in c
    j = x in c  # ERR a value that may be None cannot be tested for in 'HoldsC': its '__contains__' takes a non-nullable 'C' (declare the parameter 'C
    l = 1 in (s if b else f)
    m = k in KeyError  # ERR 'in' requires a builtin container or a class defining '__contains__'
    p = Color.RED in Color
    q = C() in C  # ERR 'in' requires a builtin container or a class defining '__contains__'
    r = n == None
    t = None != n


def identities(u: uint8_t, v: V, t: tuple[int, int], g: Callable[[], int], b: cython.bint) -> None:
    a = u is u  # ERR 'is' compares object identity, which a native or numeric value does not have -- use '==' instead
    c = v is v  # ERR 'is' compares object identity, which a @value_type does not have -- use '==' instead
    d = t is not t  # ERR 'is not' compares object identity, which a fixed tuple does not have -- use '!=' instead
    e = g is g
    f = b is True  # ERR 'is' compares object identity, which a native or numeric value does not have -- use '==' instead
    h = 1 is 1.5  # ERR 'is' compares object identity, which a native or numeric value does not have -- use '==' instead


def orderings(a: list[Sub], b: list[Rich], c: list[C], d: list[D], e: dict[str, int], f: OrderedDict[str, int], g: type[C]) -> None:
    h = a < b
    i = b < a
    j = c < d  # ERR '<' not supported between 'list[C]' and 'list[D]'
    k = c < a  # ERR '<' not supported between 'list[C]' and 'list[Sub]'
    l = e < f  # ERR '<' not supported between 'dict[str, int]' and '_OrderedDict[str, int]'
    m = Color.RED < Color.GREEN
    n = V(1) < V(2)  # ERR '<' not supported between 'V' and 'V': the @value_type 'V' defines no '__lt__', nor the reflected one
    o = g < g
    p = [e] < [f]  # ERR '<' not supported between 'list[dict[str, int]]' and 'list[_OrderedDict[str, int]]'


def displays_compared(xs: list[object], ys: list[tuple[int, ...]], c: Rich) -> None:
    a = [1] == xs
    b = xs == [1]
    d = [(1, 2)] == ys
    e = ys == [(1, 2)]
    f = [None] == xs  # ERR incompatible type: a possibly-None element in a 'list[object]' whose element type is not nullable
    g = [missing] == xs  # ERR name 'missing' is not defined
    h = [1, 2] < missing  # ERR name 'missing' is not defined
    i = [1] == [missing]  # ERR name 'missing' is not defined
    j = {1: "a"} == {1: 2}


def bounded_by_what_says_little[T: C, O: object](t: T, o: O) -> None:
    a = list(o)  # ERR 'O' object is not iterable


def negated_by_a_subclass[T: C](t: T) -> None:
    a = -t  # ERR '__neg__' is not available on type parameter 'T': its bound 'C' does not declare it


def __main__() -> int:
    return 0
