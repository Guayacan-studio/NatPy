# Fixture driven by tests/harness/test_project_mode_e2e.py (project mode, never run_tests.py): library B, which
# builds on library A and on a C++ source of its own (native/libb_native.cpp). Its code calls both archives, so a
# consumer's link line needs A's archive after B's.
from natpy import __cpp_include__, __emit_cpp__
from e2e_liba.core import combined


@__cpp_include__("e2e_libb_native.h", cpp_only=True)
class _NativeGlue:
    pass


def native_offset() -> int:
    return __emit_cpp__[int]("e2e_libb_native_offset()")


def middle(x: int) -> int:
    return combined(x) * 2 + native_offset()
