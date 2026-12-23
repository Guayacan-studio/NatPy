# natpy-test: kind=case expect=run
# summary: Python names that a C or C++ compiler claims (MSVC's `_leave`/`__try` SEH keywords, GNU `__attribute__`, C's `_Bool`, standard keywords, macros of the C headers every generated file includes, C type names) as methods, fields, parameters, locals, functions and private methods
# exercises: 99-codegen-reference/mapping-tables.md, type_mapping.cpp's cpp_safe_identifier

from __future__ import annotations
from typing import Final
from test_registry import ITestRegistry


class Session:
    _leave: int
    delete: int
    _Bool: bool

    def __init__(self) -> None:
        self._leave = 1
        self.delete = 2
        self._Bool = True

    def _try(self, _except: int) -> int:
        return _except + self._leave

    def __finally(self) -> int:
        return self.delete * 10

    def close(self) -> int:
        return self.__finally()

    def register(self, union: int, __int64: int) -> int:
        return union + __int64


def _asm(__leave: int) -> int:
    _finally = __leave + 1
    __attribute__ = _finally * 2
    return __attribute__


def test_reserved_cpp_identifiers() -> None:
    s = Session()
    assert s._try(4) == 5
    assert s.close() == 20
    assert s.register(1, 2) == 3
    assert s._Bool
    assert _asm(1) == 4
    _cdecl = [s._leave, s.delete]
    assert _cdecl == [1, 2]


M_PI: Final = 3.0
SIGINT: Final = 7
ENOENT: int = 1
true: bool = False


class Limits:
    INT64_C: int
    alloca: int
    uint8_t: int

    def __init__(self, EINTR: int) -> None:
        self.INT64_C = EINTR
        self.alloca = 2
        self.uint8_t = 3

    def howmany(self, size_t: int) -> int:
        return self.INT64_C + size_t


def popen(CLOCKS_PER_SEC: int, int64_t: int = 5) -> int:
    int32_t = CLOCKS_PER_SEC + int64_t
    return int32_t


def test_names_of_prelude_macros_and_c_types() -> None:
    _FLOAT_H_ = 1  # Apple Clang and LLVM headers
    __libcpp_snprintf_l = 2  # libc++, a family renamed whole
    assert _FLOAT_H_ + __libcpp_snprintf_l == 3
    limits = Limits(4)
    assert limits.howmany(1) == 5 and limits.alloca == 2 and limits.uint8_t == 3
    assert popen(1) == 6 and popen(1, int64_t=2) == 3
    assert M_PI == 3.0 and SIGINT == 7 and ENOENT == 1 and not true
    int64_t = 9
    uint64_t: list[int] = [int64_t for int64_t in range(3)]
    assert int64_t == 9 and uint64_t == [0, 1, 2] and int64_t // 2 == 4


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_reserved_cpp_identifiers, test_reserved_cpp_identifiers.__name__)
    registry.add_test_method(test_names_of_prelude_macros_and_c_types,
                             test_names_of_prelude_macros_and_c_types.__name__)
