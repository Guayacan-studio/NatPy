/* Fixture driven by tests/harness/test_project_mode_e2e.py: library A's native source, compiled as C and archived
   into the bundle (so the consumer's link needs library A's archive for it). */
#ifdef __cplusplus
#error must be compiled as C
#endif

#include "e2e_liba_native.h"

int e2e_liba_native_base(void) {
    return 1000;
}
