# Nested functions, ':=' and calls of callables: each line's exact diagnostics (testing.md §4).
from __future__ import annotations

from collections.abc import Iterator
from typing import Callable, ClassVar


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


def ident[T](a: T) -> T:
    return a


def gen(n: int) -> Iterator[int]:
    yield n


def calls_of_a_nested_def(xs: list[int], m: dict[str, int]) -> None:
    def one(a: int) -> int:
        return a

    def two(a: int, /, b: int = 1, *, c: int, d: int = 2) -> int:
        return a + b + c + d

    def loose(a, b=1):  # ERR parameter 'a' of nested def 'loose' has no type annotation  # ERR parameter 'b' of nested def 'loose'
        return a

    one(*xs)  # ERR cannot spread '*' argument into this call: only a trailing '*args' parameter collects a '*expr' whose length is not known at  # ERR cannot spread '*' arguments into nested def 'one'
    one(1, 2)  # ERR nested def 'one' takes 1 positional argument but more were given
    two(1, 2, 3, c=4)  # ERR nested def 'two' takes 2 positional arguments but more were given
    two(1)  # ERR nested def 'two' is missing the argument 'c'
    two(a=1, c=2)  # ERR nested def 'two' got an unexpected keyword argument 'a'
    two(1, c="x")  # ERR incompatible type: 'str' is not assignable to 'int'
    two(1, 2, b=3, c=4)  # ERR nested def 'two' got multiple values for argument 'b'
    two(1, e=5, c=2)  # ERR nested def 'two' got an unexpected keyword argument 'e'
    two(1, **m)  # ERR cannot spread '**' arguments into nested def 'two'
    two("x", c=1)  # ERR incompatible type: 'str' is not assignable to 'int'
    loose(1)


def named_after_it_was_rebound() -> None:
    def g(a: int = 1) -> int:
        return a

    g = lambda a: a
    g()  # ERR nested def 'g' is rebound in its scope, so a call cannot bind keywords or take defaults through its name (control-flow.md §2a)


def binds_what_no_function_has() -> None:
    def g() -> None:
        nonlocal nowhere
        nowhere = 2

    g()


def rebound_defs(n: int, taken: int) -> None:
    def taken() -> int:  # ERR nested def 'taken' rebinds 'taken', which holds a 'int' here -- a local keeps one type; rename one of them
        return 1

    def same(a: int) -> int:
        return a

    def same(a: int) -> int:
        return a + 1

    def same(a: str) -> int:  # ERR nested def 'same' rebinds 'same', which holds a 'Callable[[int], int]' here -- a local keeps one type; rename one of them
        return 1

    known = missing  # ERR name 'missing' is not defined

    def known() -> int:
        return 1

    def again(a: int = 1) -> int:
        return a

    again()
    again = lambda a: a  # ERR nested def 'again' is rebound in its scope, so a call cannot bind keywords or take defaults through its name (control-flow.md §2a)

    def bare_value(a: int, *, b: int) -> int:
        return a

    f: Callable[[int], int] = bare_value  # ERR nested def 'bare_value' has the keyword-only parameter 'b', so it has no positional Callable signature to pass as a value -- wrap  # ERR cannot convert 'Callable[[int, int], int]' to 'Callable[[int], int]': it takes 2 parameters, the slot passes 1 (wrap it in a


def self_reference(n: int) -> int:
    def fact(k: int) -> int:  # ERR closures cannot self-reference: nested def 'fact' calls itself, and NatPy closures do not support self-recursive nested
        return fact(k - 1)

    return fact(n)


def rebinds_the_outer(n: int) -> None:
    def g() -> None:  # ERR closures cannot mutate a captured outer variable -- NatPy closures capture by value: 'n' is reassigned via 'nonlocal' inside
        nonlocal n
        n = 2

    g()


def yields_in_expressions(n: int) -> Iterator[int]:
    a = yield 1  # ERR 'yield' is only supported as a bare statement ('yield <expr>') -- using its value (e.g. 'x = yield y') is not supported, NatPy
    b = yield from gen(n)  # ERR the value of 'yield from' (the delegated generator's return value) is not supported -- use it as a bare statement ('yield from
    c = lambda: (yield 1)  # ERR 'yield' is only supported as a bare statement ('yield <expr>') -- using its value (e.g. 'x = yield y') is not supported, NatPy

    def g(k: int) -> int:  # ERR a nested 'def' (function-in-function) cannot itself be a generator -- 'g' contains a 'yield', but only top-level
        d = yield from gen(k)  # ERR the value of 'yield from' (the delegated generator's return value) is not supported -- use it as a bare statement ('yield from
        return k

    yield n


def calls_of_values(f: Callable[[int, str], int], g: Callable[[int], int], h: Callable[[], int], xs: list[int]) -> None:
    f(1)  # ERR a 'Callable[[int, str], int]' value takes 2 arguments, 1 given
    g(1, 2)  # ERR a 'Callable[[int], int]' value takes 1 argument, 2 given
    h(1)  # ERR a 'Callable[[], int]' value takes 0 arguments, 1 given
    f("a", "b")  # ERR incompatible type: 'str' is not assignable to 'int'
    g(*xs)  # ERR cannot spread '*' argument into this call: only a trailing '*args' parameter collects a '*expr' whose length is not known at  # ERR cannot spread '*' arguments into a 'Callable[[int], int]' value: it takes a fixed number of positional arguments
    g(a=1)  # ERR a 'Callable[[int], int]' value takes positional arguments only


def nested_empty_generator() -> None:
    def g() -> int:  # ERR a nested 'def' (function-in-function) cannot itself be a generator -- 'g' contains a 'yield', but only top-level
        yield from ()


def yields_without_a_type():
    yield from ()


def walruses[T](t: T, u: T | None, o: object, i: int) -> None:
    (a := str(a := 1))  # ERR incompatible type: 'str' is not assignable to 'int'
    n: None = None
    (n := 3)  # ERR incompatible type: 'int' is not assignable to 'None'
    (t := i)  # ERR incompatible type: 'int' is not assignable to 'T'
    (i := t)  # ERR incompatible type: 'T' is not assignable to 'int'
    (i := None)  # ERR cannot assign None to a value of type 'int': its type is not nullable here (write 'int | None' on the target to allow None)
    (u := t)
    (o := None)  # ERR cannot assign None to a value of type 'object': its type is not nullable here (write 'object | None' on the target to allow None)
    (b := ident)  # ERR 'ident' is generic, so as a value it needs the signature to use it at: annotate the target, e.g. 'f: Callable[[list[int]], int] =
    (c := lambda x: x)  # ERR cannot infer the type of the lambda ':=' gives 'c' -- annotate the variable first, e.g. 'c: Callable[[int], int]'
    (i := missing)  # ERR name 'missing' is not defined
    (d := missing)  # ERR name 'missing' is not defined
    (i := ident)  # ERR incompatible type: 'function ident' is not assignable to 'int'
    (d := [ident])


def callables_of_an_or(f: Callable[[int], int], g: Callable[[str], int]) -> None:
    a = f or g  # ERR the operands of 'or' are callables of different signatures ('Callable[[int], int]' and 'Callable[[str], int]') with no common
    b = f and g  # ERR the operands of 'and' are callables of different signatures ('Callable[[int], int]' and 'Callable[[str], int]') with no common


def spreads(xs: list[int], m: dict[str, int]) -> None:
    a = str(*xs)  # ERR cannot spread '*' argument into 'str()': only a trailing '*args' parameter collects a '*expr' whose length is not known at
    b = C(*xs)  # ERR cannot spread '*' argument into '__init__': only a trailing '*args' parameter collects a '*expr' whose length is not known at
    c = isinstance(*xs)  # ERR isinstance() cannot take a '*' spread


def root_exception_as_a_value() -> None:
    a = BaseException  # ERR 'BaseException' is only an 'except' target in NatPy; use 'Exception'
    b = BaseException("a")  # ERR 'BaseException()' with 1 positional argument is not supported by NatPy
    print(BaseException)  # ERR 'BaseException' is only an 'except' target in NatPy; use 'Exception'


def own_base_exception(BaseException: int) -> int:
    return BaseException


def __main__() -> int:
    return 0
