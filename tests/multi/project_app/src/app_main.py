# Fixture driven by tests/harness/test_project_mode_e2e.py (project mode, never run_tests.py): the entry module.
# `alpha` prints 41/100/1 and `beta` 41/200/2 (C answer / C++ value / the variant's NATPY_E2E_VARIANT define); a
# variant that links the Objective-C sources (`gamma`, macOS) prints a second line.
from app_glue import c_answer, cpp_value, objc_seven, objcxx_value, variant


def __main__() -> int:
    print(f"{c_answer()}/{cpp_value()}/{variant()}")
    if objc_seven() != 0:
        print(f"objc/{objc_seven()}/{objcxx_value()}")
    return 0
