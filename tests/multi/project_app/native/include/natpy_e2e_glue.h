/* Fixture driven by tests/harness/test_project_mode_e2e.py: the C interface of the native sources of
   pyproject.toml, included by the C, C++, Objective-C and Objective-C++ sources and (through cpp-glue) by the
   NatPy module app_glue. Every function has C linkage. */
#ifndef NATPY_E2E_GLUE_H
#define NATPY_E2E_GLUE_H

#ifdef __cplusplus
extern "C" {
#endif

int natpy_e2e_c_answer(void);   /* glue_c.c: compiled as C, returns 41 */
int natpy_e2e_cpp_value(void);  /* glue_cpp.cpp: returns 100 * NATPY_E2E_VARIANT */

#ifdef NATPY_E2E_OBJC
int natpy_e2e_objc_seven(void);    /* glue_objc.m (variant gamma, macOS): returns 7 */
int natpy_e2e_objcxx_value(void);  /* glue_objcxx.mm (variant gamma, macOS): returns 6 */
#endif

/* The Objective-C functions exist only in the variants that define NATPY_E2E_OBJC; the others see 0. */
static inline int natpy_e2e_objc_seven_or_zero(void) {
#ifdef NATPY_E2E_OBJC
    return natpy_e2e_objc_seven();
#else
    return 0;
#endif
}

static inline int natpy_e2e_objcxx_value_or_zero(void) {
#ifdef NATPY_E2E_OBJC
    return natpy_e2e_objcxx_value();
#else
    return 0;
#endif
}

#ifdef __cplusplus
}
#endif

#endif /* NATPY_E2E_GLUE_H */
