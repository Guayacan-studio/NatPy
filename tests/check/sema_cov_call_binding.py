# Arguments bound to generic, overloaded, inherited and descriptor parameters: each line's exact diagnostics (testing.md §4).
from __future__ import annotations

from collections import OrderedDict
from collections.abc import Iterator
from typing import Callable, LiteralString


class C:
    x: int

    def __init__(self, x: int = 0) -> None:
        self.x = x

    def m(self, a: int = 1) -> int:
        return a

    @staticmethod
    def s(a: int) -> int:
        return a

    @classmethod
    def make(cls) -> C:
        return C(1)


def none_fn(a: int) -> None:
    pass


def ident[T](a: T) -> T:
    return a


def gen(n: int) -> Iterator[int]:
    yield n


def dbl(a: int) -> int:
    return a * 2


gcb: Callable[[int], int] = dbl


def build[T, U](t: type[T], f: Callable[[U], T], u: U) -> T:
    return f(u)


def second_of[T](t: type, x: T) -> T:
    return x


def optional_class[T, U](u: U, t: type[T] | None = None) -> U:
    return u


def class_and_lambda_arguments() -> None:
    a = build(C, lambda q: C(q), 1)
    b = second_of(C, 1)
    c = optional_class(1)
    d = optional_class(1, C)


def descriptor_of_enclosing_parameter[T](x: T, t: type[T]) -> T:

    def inner(t2: type[T]) -> T:
        return x
    return inner(t)


def update_with_displays(d: OrderedDict[str, float], e: dict[str, float], q: OrderedDict[str, C]) -> None:
    d.update({"a": 1})
    d.update({k: 1 for k in ["a"]})
    d.update([("a", 1)])
    e.update([(k, 1) for k in ["a"]])
    e.update({(k, 1) for k in ["a"]})


def pick[T](f: Callable[[T], int], *xs: T) -> int:
    return 1


def lambda_typed_by_varargs(c: bool) -> None:
    pick(lambda q: q, 1, 2)
    pick(lambda q: q, *[1])


def pick_first[T](a: T, b: Callable[[T], T]) -> T:
    return a


def lambdas_of_a_ternary(c: bool) -> None:
    pick_first(b=lambda q: q, a=1)


def only_a_lambda[T](b: Callable[[T], int]) -> int:
    return 1


def lambdas_no_argument_types(c: bool) -> None:
    only_a_lambda((lambda q: 1) if c else gcb)
    only_a_lambda(gcb if c else (lambda q: 1))


def compose[A, B, D2](f: Callable[[A], B], g: Callable[[B], D2]) -> Callable[[A], D2]:
    return lambda a: g(f(a))


def composed_lambdas() -> None:
    h3: Callable[[int], int] = compose(lambda q: q, lambda q: q)


def literal_only(s: LiteralString) -> int:
    return 1


def literal_strings(x: str) -> None:
    literal_only("a" + "b")


def none_into_type_parameter[T](x: T) -> T:
    return ident[T](none_fn(1))  # ERR cannot assign None to a value of type 'T': its type is not nullable here (write 'T | None' on the target to allow None)


def lambda_typed_by_varargs_rejected(c: bool) -> None:
    pick(lambda q: q, [], 1)  # ERR incompatible type: 'list' is not assignable to 'int'
    pick(lambda q: 1, missing)  # ERR name 'missing' is not defined  # ERR cannot infer the type of the lambda parameter 'q': no other argument of 'pick' says what 'T' is -- annotate the variable the result goes into, or pass a 'def'
    pick(lambda q: 1, [])  # ERR cannot infer the type of the lambda parameter 'q': no other argument of 'pick' says what 'T' is -- annotate the variable the result goes into, or pass a 'def'
    pick(lambda q: 1)  # ERR cannot infer the type of the lambda parameter 'q': no other argument of 'pick' says what 'T' is -- annotate the variable the result goes into, or pass a 'def'


def lambdas_of_a_ternary_rejected(c: bool) -> None:
    pick_first((lambda q: q) if c else (lambda q: 1), lambda f: f)  # ERR cannot infer the type of the lambda parameter 'f': no other argument of 'pick_first' says what 'T' is -- annotate the variable the result goes into, or pass a 'def'  # ERR cannot infer the type of a lambda that is a branch next to another one: annotate the target, e.g. 'f: Callable[[int], int]'


def lambdas_no_argument_types_rejected(c: bool) -> None:
    only_a_lambda((lambda q: 1) if c else (lambda r: 2))  # ERR cannot infer the type of the lambda parameter 'q': no other argument of 'only_a_lambda' says what 'T' is -- annotate the variable the result goes into, or pass a 'def'  # ERR cannot infer the type of the lambda parameter 'r': no other argument of 'only_a_lambda' says what 'T' is -- annotate the variable the result goes into, or pass a 'def'


def composed_lambdas_rejected() -> None:
    compose(lambda: 1, lambda q: q)  # ERR this lambda takes 0 parameters, but the 'Callable' it is used as is called with 1
    compose(lambda q, r: 1, lambda q: q)  # ERR this lambda takes 2 parameters, but the 'Callable' it is used as is called with 1
    h = compose(lambda q: None, lambda q: q)  # ERR cannot infer the type of the lambda parameter 'q': no other argument of 'compose' says what 'A' is -- annotate the variable the result goes into, or pass a 'def'  # ERR cannot infer the type of the lambda parameter 'q': no other argument of 'compose' says what 'B' is -- annotate the variable the result goes into, or pass a 'def'
    h2 = compose(lambda q: gen(1), lambda q: q)  # ERR cannot infer the type of the lambda parameter 'q': no other argument of 'compose' says what 'A' is -- annotate the variable the result goes into, or pass a 'def'  # ERR cannot infer the type of the lambda parameter 'q': no other argument of 'compose' says what 'B' is -- annotate the variable the result goes into, or pass a 'def'
    h4 = compose(lambda q: missing, lambda q: q)  # ERR cannot infer the type of the lambda parameter 'q': no other argument of 'compose' says what 'A' is -- annotate the variable the result goes into, or pass a 'def'  # ERR name 'missing' is not defined  # ERR cannot infer the type of the lambda parameter 'q': no other argument of 'compose' says what 'B' is -- annotate the variable the result goes into, or pass a 'def'
    h5 = compose(len, lambda q: q)  # ERR cannot infer the argument type for the builtin 'len' passed as a value here -- pass an explicitly typed callable instead, e.g. a lambda with the surrounding call's element type known  # ERR cannot infer the type of the lambda parameter 'q': no other argument of 'compose' says what 'B' is -- annotate the variable the result goes into, or pass a 'def'


def literal_strings_rejected(x: str) -> None:
    literal_only(1)  # ERR argument to LiteralString parameter 's' must be a string literal, a literal concatenation/repetition, or an f-string of only literals -- not a value of merely static type 'str'  # ERR incompatible type: 'int' is not assignable to 'str'
    literal_only("a" + x)  # ERR argument to LiteralString parameter 's' must be a string literal, a literal concatenation/repetition, or an f-string of only literals -- not a value of merely static type 'str'
    literal_only(x + "a")  # ERR argument to LiteralString parameter 's' must be a string literal, a literal concatenation/repetition, or an f-string of only literals -- not a value of merely static type 'str'
    literal_only("a" % x)  # ERR argument to LiteralString parameter 's' must be a string literal, a literal concatenation/repetition, or an f-string of only literals -- not a value of merely static type 'str'
    literal_only(f"{x}")  # ERR argument to LiteralString parameter 's' must be a string literal, a literal concatenation/repetition, or an f-string of only literals -- not a value of merely static type 'str'


def __main__() -> int:
    return 0
