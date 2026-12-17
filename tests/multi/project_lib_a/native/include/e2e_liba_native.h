/* Fixture driven by tests/harness/test_project_mode_e2e.py: the C interface of library A's native source. */
#ifndef E2E_LIBA_NATIVE_H
#define E2E_LIBA_NATIVE_H

#ifdef __cplusplus
extern "C" {
#endif

int e2e_liba_native_base(void); /* liba_native.c: returns 1000 */

#ifdef __cplusplus
}
#endif

#endif /* E2E_LIBA_NATIVE_H */
