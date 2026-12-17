/* Fixture driven by tests/harness/test_project_mode_e2e.py: an extra source compiled as C, never as C++
   (docs/04-compiler-internals/project-config.md section 7). */
#ifdef __cplusplus
#error must be compiled as C
#endif

#include "natpy_e2e_glue.h"

int natpy_e2e_c_answer(void) {
    return 41;
}
