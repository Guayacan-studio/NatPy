/* Fixture driven by tests/harness/test_project_mode_e2e.py: the C interface of the consumer's native source. */
#ifndef E2E_CONSUMER_NATIVE_H
#define E2E_CONSUMER_NATIVE_H

#ifdef __cplusplus
extern "C" {
#endif

int e2e_consumer_native_bonus(void); /* consumer_native.c: returns 5 */

#ifdef __cplusplus
}
#endif

#endif /* E2E_CONSUMER_NATIVE_H */
