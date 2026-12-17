# Fixture driven by tests/harness/test_project_mode_e2e.py (project mode, never run_tests.py): the NatPy side of the
# native sources of pyproject.toml. Each function reaches a C function, a C++ function or a macro defined by the
# variant through the cpp-glue primitives (docs/04-compiler-internals/cpp-glue.md); the header is on the
# variant's `include-dirs`.
from natpy import __cpp_include__, __emit_cpp__


@__cpp_include__("natpy_e2e_glue.h", cpp_only=True)
class _NativeGlue:
    pass


def c_answer() -> int:
    return __emit_cpp__[int]("natpy_e2e_c_answer()")


def cpp_value() -> int:
    return __emit_cpp__[int]("natpy_e2e_cpp_value()")


def variant() -> int:
    return __emit_cpp__[int]("NATPY_E2E_VARIANT")


def objc_seven() -> int:
    return __emit_cpp__[int]("natpy_e2e_objc_seven_or_zero()")


def objcxx_value() -> int:
    return __emit_cpp__[int]("natpy_e2e_objcxx_value_or_zero()")
