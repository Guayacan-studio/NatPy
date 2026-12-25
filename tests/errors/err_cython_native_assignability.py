# natpy-test: kind=error expect=error error-stage=check
# summary: a native type is assignable only where C++ converts it: a number to and from any number, a
#   pointer, a libcpp container or iterator only to its own exact type -- an `object`, a `str`, a
#   `list[int]` or another container's element type is rejected at the return, assignment or argument,
#   as is pointer arithmetic other than `pointer ± integer`, `integer + pointer` and `pointer - pointer`;
#   and an `or` over two functions of different signatures has no Callable type
# exercises: 01-type-system/primitives.md
# expect-error: incompatible type: 'object' is not assignable to 'cython.double'
# expect-error: incompatible type: 'str' is not assignable to 'cython.int'
# expect-error: incompatible type: 'cython.double' is not assignable to 'str'
# expect-error: incompatible type: 'cython.pointer[cython.int]' is not assignable to 'int'
# expect-error: incompatible type: 'cython.libcpp.vector[cython.int]' is not assignable to 'list[int]'
# expect-error: incompatible type: 'list[int]' is not assignable to 'cython.libcpp.vector[cython.int]'
# expect-error: incompatible type: 'cython.libcpp.vector[cython.int]' is not assignable to 'cython.libcpp.vector[cython.double]'
# expect-error: unsupported pointer arithmetic 'cython.pointer[cython.int]' + 'cython.pointer[cython.int]'
# expect-error: unsupported pointer arithmetic 'int' - 'cython.pointer[cython.int]'
# expect-error: unsupported pointer arithmetic 'cython.pointer[cython.int]' + 'float'
# expect-error: the operands of 'or' are callables of different signatures ('Callable[[], int]' and 'Callable[[int], int]') with no common Callable type

import cython
from cython.libcpp import vector


def to_double(o: object) -> cython.double:
    return o


def to_int(s: str) -> None:
    y: cython.int = s
    print(y)


def to_str(d: cython.double) -> str:
    return d


def pointer_to_int(p: cython.pointer[cython.int]) -> int:
    return p


def vector_to_list(v: vector[cython.int]) -> list[int]:
    return v


def list_to_vector(v: list[int]) -> vector[cython.int]:
    return v


def widen_vector(v: vector[cython.int]) -> vector[cython.double]:
    return v


def pointer_ops(p: cython.pointer[cython.int]) -> None:
    q = p + p
    r = 1 - p
    s = p + 0.5
    print(q, r, s)


def one() -> int:
    return 1


def two(n: int) -> int:
    return n


def __main__() -> int:
    pick = one or two
    print(pick)
    return 0
