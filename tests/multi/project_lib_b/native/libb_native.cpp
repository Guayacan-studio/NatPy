// Fixture driven by tests/harness/test_project_mode_e2e.py: library B's native source, compiled as C++ and archived
// into the bundle next to the objects of B's modules.
#include "e2e_libb_native.h"

extern "C" int e2e_libb_native_offset(void) {
    return 3;
}
