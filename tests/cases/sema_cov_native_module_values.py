# natpy-test: kind=native-only expect=run
# summary: module variables read from cython.libcpp containers of the module, and classes whose constructor is hand-written C++
from __future__ import annotations

import cython
from cython.libcpp import unordered_map, vector
from natpy import __emit_cpp__

NUMBERS: vector[cython.int] = vector[cython.int]()
COUNTS: unordered_map[cython.int, cython.int] = unordered_map[cython.int, cython.int]()
SIZE: int = NUMBERS.size()
ADDED: cython.int = COUNTS[1]


class Counter:
    __emit_cpp__("public: int64_t start = 0; explicit Counter(int64_t from) : start(from) {}")

    def value(self) -> int:
        found: int = 0
        __emit_cpp__("found = this->start;")
        return found


class Named(Counter):
    __emit_cpp__("public: explicit Named(int64_t from) { start = 2 * from; }")


def __main__() -> int:
    assert SIZE == 0 and ADDED == 0 and NUMBERS.size() == 0 and COUNTS.size() == 1
    assert Counter(3).value() == 3 and Named(4).value() == 8
    return 0
