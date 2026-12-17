# Fixture driven by tests/harness/test_project_mode_e2e.py (check 24, project mode, never run_tests.py): the entry module of
# the application built on library A's recipe. It prints library A's native value plus one, then the macros the recipe
# defines: E2E_RECIPE (from NATPY_E2E_RECIPE_VALUE, default 11) and E2E_RECIPE_HELPER (from the helper recipe the
# published one was flattened from).
from natpy import __emit_cpp__
from e2e_liba.core import combined


def recipe_value() -> int:
    return __emit_cpp__[int]("E2E_RECIPE")


def helper_value() -> int:
    return __emit_cpp__[int]("E2E_RECIPE_HELPER")


def __main__() -> int:
    print(f"{combined(1)}/{recipe_value()}/{helper_value()}")
    return 0
