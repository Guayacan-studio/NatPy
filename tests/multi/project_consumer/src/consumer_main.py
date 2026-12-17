# Fixture driven by tests/harness/test_project_mode_e2e.py (project mode, never run_tests.py): the entry module of
# the application that consumes library B. It prints (1000 + 21) * 2 + 3 + 5: 1000 comes from library A's C source,
# 3 from library B's C++ source and 5 from the application's own C source.
from natpy import __cpp_include__, __emit_cpp__
from e2e_libb.mid import middle


@__cpp_include__("e2e_consumer_native.h", cpp_only=True)
class _NativeGlue:
    pass


def bonus() -> int:
    return __emit_cpp__[int]("e2e_consumer_native_bonus()")


def __main__() -> int:
    print(middle(21) + bonus())
    return 0
