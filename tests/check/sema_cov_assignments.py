# Assignments, unpacking, `del` and blocks: each line's exact diagnostics (testing.md §4).
from __future__ import annotations

import math
from cython.libcpp import vector
from typing import Callable, ClassVar, Final

from natpy import __emit_cpp__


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


class Box[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def get(self) -> T:
        return self.v


class Err(Exception):
    pass

LIMIT: Final[int] = 3


class OwnArgs(Exception):
    args: int

    def __init__(self) -> None:
        self.args = 3


class Half:
    def __enter__(self) -> Half:
        return self


class NoOperand:
    def __iadd__(self) -> NoOperand:
        return self


class TwoOperands:
    def __iadd__(self, a: int, b: int) -> TwoOperands:
        return self

    def __isub__(self, a: int, b: int = 0) -> TwoOperands:
        return self


class OneOperandEach:
    def __xor__(self) -> int:
        return 1

    def __contains__(self) -> bool:
        return True

    def __mod__(self, a: int, b: int) -> int:
        return 1


def fn(a: int, b: str = "x") -> int:
    return a


def ident[T](a: T) -> T:
    return a


type Alias = list[int]


type GenericAlias[T] = list[T]


optional: int | None = None
anything: object = 1


def exception_args[E: Err](e: E, k: KeyError, own: OwnArgs) -> None:
    e.args = (1,)  # ERR an exception's 'args' cannot be assigned: they are what 'super().__init__(...)' is given
    k.args = (1,)  # ERR an exception's 'args' cannot be assigned: they are what 'super().__init__(...)' is given
    own.args = 4
    missing.args = 3  # ERR name 'missing' is not defined
    missing.args: int = 3  # ERR name 'missing' is not defined
    missing.args: Final = 3  # ERR name 'missing' is not defined


def targets_of_a_bounded_parameter[T: C](t: T) -> None:
    t.x = 3
    t.p = 3  # ERR property 'p' has no setter (add @<name>.setter)
    t.p += 3  # ERR property 'p' has no setter (add @<name>.setter)


def attribute_targets(c: C) -> None:
    C.kind = 3
    C.x = 3  # ERR 'C.x' is an instance attribute: assigning it on the class is not supported -- declare it 'x: ClassVar[T] = ...' for state the
    math.pi = 3.0  # ERR cannot assign 'math.pi' from another module: only module 'math' itself can rebind its variables (add a function to it that does)
    math.pi += 3.0  # ERR cannot assign 'math.pi' from another module: only module 'math' itself can rebind its variables (add a function to it that does)
    fn.x = 3  # ERR 'function' object has no attribute 'x'
    c.p += 1  # ERR property 'p' has no setter (add @<name>.setter)
    c.nope += 1  # ERR 'C' declares no field 'nope' -- declare 'nope: T' in the class body (classes-inheritance.md §4b)


def targets_without_type(a: list[int]) -> None:
    missing[0] = 3  # ERR name 'missing' is not defined
    a[missing] = 3  # ERR name 'missing' is not defined
    a[missing] += 3  # ERR name 'missing' is not defined
    a[missing + missing] += 3  # ERR name 'missing' is not defined  # ERR name 'missing' is not defined
    a[0], b = missing, 1  # ERR name 'missing' is not defined
    *c, *d = 1, 2  # ERR multiple starred expressions in one unpacking target
    a[0], missing.x = 1, 2  # ERR name 'missing' is not defined
    a[0], missing[0] = 1, 2  # ERR name 'missing' is not defined


def unpacks_wrong_counts(t: tuple[int, int]) -> None:
    a, b = 1, 2, 3  # ERR cannot unpack 3 tuple value(s) into 2 target(s)
    c, d = *t, 1  # ERR cannot unpack 3 tuple value(s) into 2 target(s)
    e, f = z = 1, 2


def augmented_names(c: C) -> None:
    GenericAlias.x = 3  # ERR 'GenericAlias' is a type alias, which exists only at compile time: it is not a value (in CPython a 'typing.TypeAliasType' object
    Alias.x = 3  # ERR 'Alias' is a type alias, which exists only at compile time: it is not a value (in CPython a 'typing.TypeAliasType' object has no
    C += 1  # ERR no matching operator overload for 'type + int': neither operand defines a compatible '__add__'/'__radd__'
    c.x += "a"  # ERR no matching operator overload for 'int + str': neither operand defines a compatible '__add__'/'__radd__'
    c.items += 3  # ERR incompatible type: 'int' is not assignable to '_Iterable[int]'


def in_place_operands(n: NoOperand, t: TwoOperands) -> None:
    n += 1  # ERR 'NoOperand.__iadd__' must take the operand, and nothing else without a default
    t += 1  # ERR 'TwoOperands.__iadd__' must take the operand, and nothing else without a default
    t -= 1
    t -= "a"  # ERR incompatible type: 'str' is not assignable to 'int'


def slices_of_an_open_list() -> None:
    a = []  # ERR cannot infer element type of empty list literal '[]' -- add an explicit annotation, e.g. 'x: list[int] = []'
    a[0:1] = [1]


def operators_without_an_operand(o: OneOperandEach) -> None:
    a = o ^ 1  # ERR no matching operator overload for 'OneOperandEach ^ int': neither operand defines a compatible '__xor__'/'__rxor__'
    b = 1 in o  # ERR 'OneOperandEach.__contains__' must take the operand, and nothing else without a default
    c = o % 1  # ERR no matching operator overload for 'OneOperandEach % int': neither operand defines a compatible '__mod__'/'__rmod__'
    d: str = o.__xor__()  # ERR incompatible type: 'int' is not assignable to 'str'


def global_none() -> None:  # ERR 'global nowhere' names no variable of the module: declare it at module level ('nowhere: <type> = <value>')
    global optional, anything, nowhere
    optional = None
    nowhere = None
    anything = None  # ERR cannot assign None to a value of type 'object': its type is not nullable here (write 'object | None' on the target to allow None)


def none_then_unknown() -> None:
    x = None
    x = None
    y = None
    y = missing  # ERR name 'missing' is not defined


def half_a_context_manager(x: Half) -> None:
    with x as y:  # ERR 'with' statement target of type 'Half' must declare both '__enter__' and '__exit__' (dunder-methods.md §9)  # ERR 'Half' object has no attribute '__exit__'  # ERR 'Half' object has no attribute '__exit__'
        pass


def deletes[S: (int, str)](s: S, v: vector[int], b: Box[int]) -> None:
    del s[0]  # ERR cannot delete subscript: class 'S' does not define '__delitem__'
    del v[0]  # ERR cannot delete subscript: class 'cython.libcpp.vector[int]' does not define '__delitem__'
    del b[0]  # ERR 'Box[int]' object is not subscriptable  # ERR cannot delete subscript: class 'Box' does not define '__delitem__'
    del fn[0]
    del missing[0]  # ERR name 'missing' is not defined


def continue_in_a_loop_of_finally() -> None:
    for i in range(3):
        try:
            pass
        finally:
            for j in range(3):
                if j == 1:
                    continue
            continue  # ERR 'continue' inside 'finally' is not allowed (it would discard an in-flight exception; PEP 765)


def glue_arguments() -> None:
    __emit_cpp__()  # ERR __emit_cpp__() requires exactly one string-literal argument
    __emit_cpp__("a", "b")  # ERR __emit_cpp__() requires exactly one string-literal argument
    __emit_cpp__(LIMIT)  # ERR __emit_cpp__() requires exactly one string-literal argument
    __emit_cpp__(1)  # ERR __emit_cpp__() requires exactly one string-literal argument


def own_emit_cpp(__emit_cpp__: Callable[[str], None]) -> None:
    __emit_cpp__("text")


def nested_results(n: int) -> int:
    def unannotated(x: int):
        return x

    def yields(x: int):  # ERR a nested 'def' (function-in-function) cannot itself be a generator -- 'yields' contains a 'yield', but only top-level
        yield x

    return unannotated(1)  # ERR cannot assign None to a value of type 'int': its type is not nullable here (write 'int | None' on the target to allow None)


def lambdas_no_slot_types(c: bool, h: Callable[[int], int]) -> None:
    a = [h if c else (lambda x: x)]
    b = [ident if c else h]  # ERR 'ident' is generic, so as a value it needs the signature to use it at: annotate the target, e.g. 'f: Callable[[list[int]], int] =
    d = [ident]  # ERR 'ident' is generic, so as a value it needs the signature to use it at: annotate the target, e.g. 'f: Callable[[list[int]], int] =


def __main__() -> int:
    return 0
