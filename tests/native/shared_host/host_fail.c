/* The C host of test_shared_host_e2e.py for a library whose initialization raises, linked with it and with hostlib:
   the failing library's entry function reports the failure, its init and hostlib's (another library of the process)
   then refuse to start (shared-libraries.md §3b, §3d), and the host itself carries on. */
#include <stdio.h>

#include "natpy_hostfail.h"
#include "natpy_hostlib.h"

int main(void) {
    int run = hostfail_run(0, NULL);
    int init = natpy_hostfail_init(0, NULL);
    int other = natpy_hostlib_init(0, NULL);
    printf("fail %d %d %d\n", run, init, other);
    return 0;
}
