# natpy-test: kind=native-only expect=run
# summary: what a frozen loop may do with native values: read and store through a raw pointer, drop a pointer or a vector of
#   numbers, but not a vector whose objects have a `__del__`, nor a class with C++ members of its own. Native because
#   `cython.*` and `__emit_cpp__` have no CPython counterpart
# exercises: 04-compiler-internals/refcount-elision.md, 01-type-system/primitives.md
from __future__ import annotations

from array import array
from typing import final

import cython
from cython.libc.stdint import int64_t
from cython.libcpp import vector
from natpy import __emit_cpp__


class Loud:
    log: list[int]

    def __init__(self, log: list[int]) -> None:
        self.log = log

    def __del__(self) -> None:
        self.log.append(1)


@final
class Pack:
    held: vector[Loud]
    size: cython.int

    def __init__(self, log: list[int]) -> None:
        self.held.push_back(Loud(log))
        self.size = 1


@final
class Raw:
    log: list[int]
    # A destructor may use what it points to only where it runs at the last release, not in the collector's sweep.
    __emit_cpp__("""
    struct Growing {
        Raw* of = nullptr;
        ~Growing() {
    #if defined(NATPY_RT_NO_GC)
            of->log->append(1);
    #endif
        }
    } growing;
    """)

    def __init__(self, log: list[int]) -> None:
        self.log = log
        __emit_cpp__("this->growing.of = this;")


def through_pointers(xs: list[int], data: array[int]) -> int:
    p: cython.pointer[int64_t] = cython.cast(cython.pointer[int64_t], data.buffer_info()[0])
    q = p
    t = 0
    for i in range(len(xs)):
        t += p[i]
    for x in xs:
        q = p
        t += x
    for i in range(len(xs)):
        p[i] = xs[i]
    return t if q == p else 0


def pointer_to_pointers(xs: list[int], rows: cython.pointer[cython.pointer[int64_t]]) -> int:
    t = 0
    for i in range(len(xs)):
        t += xs[i] * rows[0][i]
    return t


def vector_of_objects(xs: list[int]) -> int:
    boxes: vector[Loud] = vector[Loud]()
    log: list[int] = []
    boxes.push_back(Loud(log))
    t = 0
    for x in xs:
        t += x + len(boxes[0].log)
    return t


def drops_vectors(xs: list[int]) -> int:
    empty: vector[cython.int] = vector[cython.int]()
    v = empty
    t = 0
    for x in xs:
        t += x
        v = empty
    return t + cython.cast(int, v.size())


def drops_packs(xs: list[int], spare: list[Pack]) -> int:
    held = Pack(xs)
    t = 0
    for x in xs:
        t += x
        held = spare[0]
    return t + cython.cast(int, held.size)


def drops_raw(xs: list[int], spare: list[Raw]) -> int:
    held = Raw(xs)
    t = 0
    for x in xs:
        t += x
        held = spare[0]
    return t + len(held.log)


def test_native() -> None:
    data = array("q", [10, 20, 30])
    assert through_pointers([1, 2, 3], data) == 66
    assert data.tolist() == [1, 2, 3]
    first: cython.pointer[int64_t] = cython.cast(cython.pointer[int64_t], data.buffer_info()[0])
    rows = array("q", [cython.cast(int, first)])
    assert pointer_to_pointers(
        [1, 2], cython.cast(cython.pointer[cython.pointer[int64_t]], rows.buffer_info()[0])) == 5
    assert vector_of_objects([1, 2]) == 3
    assert drops_vectors([1, 2]) == 3
    # When an object goes away is unspecified (memory-model.md §4).
    assert drops_packs([1, 2, 3], [Pack([])]) in (7, 8)
    assert drops_raw([1, 2, 3], [Raw([])]) in (6, 7)


def __main__() -> int:
    test_native()
    return 0
