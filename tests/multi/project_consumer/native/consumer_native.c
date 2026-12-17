/* Fixture driven by tests/harness/test_project_mode_e2e.py: the consumer's own native source, compiled as C. Its
   object precedes the archives of the bundles on the link line. */
#ifdef __cplusplus
#error must be compiled as C
#endif

#include "e2e_consumer_native.h"

int e2e_consumer_native_bonus(void) {
    return 5;
}
