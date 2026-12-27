# Calls of a lambda that do not fit its parameters, names rebound in a block after a closure captured them, tuples whose items
# have no conversion, `isinstance` of an abstract set, and `del` of an item where nothing deletes one.
from __future__ import annotations

from collections.abc import Callable, Set

import cython
from cython.libcpp import unordered_map, vector


class Called:
    def __call__(self, a: int) -> int:
        return a


def calls_that_do_not_fit(xs: list[int]) -> None:
    (lambda s: s.nope)(3)  # ERR 'int' object has no attribute 'nope'
    (lambda s: s)(3, 4)  # ERR this lambda takes 1 positional argument but more were given
    (lambda s, t: s)(3)  # ERR this lambda is missing the argument 't'
    (lambda s: s)(t=3)  # ERR this lambda got an unexpected keyword argument 't'
    (lambda s: s)(3, s=3)  # ERR this lambda got multiple values for argument 's'
    (lambda s: s)(*xs)  # ERR cannot spread '*' arguments into this lambda
    (lambda s, k=xs: k)(3)  # ERR a lambda parameter cannot have a default value
    held = lambda s, t: s
    held(1)  # ERR this lambda is missing the argument 't'
    held(1, 2, 3)  # ERR this lambda takes 2 positional arguments but more were given


def argument_without_an_element_type() -> None:
    later = []  # ERR cannot infer element type of empty list literal '[]'
    print((lambda s: len(s))(later))
    later.append(1)


def tuple_of_no_class(t: tuple[int, int]) -> bool:
    return isinstance(t, nope)  # ERR name 'nope' is not defined


def rebound_in_a_block(a: int, c: bool) -> int:
    g = lambda: a
    if c:  # ERR 'a' is reassigned after a closure already captured it
        a = 3
    return g()


def rebound_by_a_handler(a: int) -> None:
    def g() -> int:
        return a

    try:  # ERR 'a' is reassigned after a closure already captured it
        g()
    except ValueError as a:
        pass


def captured_through_an_annotation(a: int) -> int:
    empty: int
    g: Callable[[], int] = lambda: a
    a = 3  # ERR 'a' is reassigned after a closure already captured it
    return g()


def tuples_of_other_items(
    f: tuple[Callable[[int], int], int], c: tuple[Called, int], x: tuple[tuple[list[int], int], int]
) -> None:
    a: tuple[Callable[[str], int], int] = f  # ERR 'tuple[Callable[[int], int], int]' is not assignable to 'tuple[Callable[[str], int], int]'
    b: tuple[Callable[[int], int], int] = c  # ERR 'tuple[Called, int]' is not assignable to 'tuple[Callable[[int], int], int]'
    d: tuple[tuple[list[str], int], int] = x  # ERR is not assignable to 'tuple[tuple[list[str], int], int]'


def which_set(s: Set[int]) -> bool:
    return isinstance(s, set)  # ERR isinstance() against bare 'set' needs an operand typed as that container


def deletes(v: vector[cython.int], m: unordered_map[cython.int, cython.int], p: cython.pointer[cython.int]) -> None:
    del v[0]  # ERR class 'cython.libcpp.vector[cython.int]' does not define '__delitem__'
    del m[0]  # ERR class 'cython.libcpp.unordered_map[cython.int, cython.int]' does not define '__delitem__'
    del p[0]  # ERR class 'cython.pointer[cython.int]' does not define '__delitem__'
