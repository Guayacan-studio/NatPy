// Fixture driven by tests/harness/test_project_mode_e2e.py: an extra source compiled as C++ with the variant's
// `defines` (NATPY_E2E_VARIANT) and `include-dirs`.
#include "natpy_e2e_glue.h"

#ifndef NATPY_E2E_VARIANT
#error the variant must define NATPY_E2E_VARIANT
#endif

extern "C" int natpy_e2e_cpp_value(void) {
    return 100 * NATPY_E2E_VARIANT;
}
