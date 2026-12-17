# Fixture driven by tests/harness/test_project_mode_e2e.py (project mode, never run_tests.py): library A. The value
# comes from a C source of the library (native/liba_native.c) archived into the bundle next to this module's object.
from natpy import __cpp_include__, __emit_cpp__


@__cpp_include__("e2e_liba_native.h", cpp_only=True)
class _NativeGlue:
    pass


def native_base() -> int:
    return __emit_cpp__[int]("e2e_liba_native_base()")


def combined(x: int) -> int:
    return native_base() + x
