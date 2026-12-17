/* Fixture driven by tests/harness/test_project_mode_e2e.py: the C interface of library B's native source. */
#ifndef E2E_LIBB_NATIVE_H
#define E2E_LIBB_NATIVE_H

#ifdef __cplusplus
extern "C" {
#endif

int e2e_libb_native_offset(void); /* libb_native.cpp: returns 3 */

#ifdef __cplusplus
}
#endif

#endif /* E2E_LIBB_NATIVE_H */
