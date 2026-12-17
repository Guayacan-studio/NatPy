/* The C host of test_shared_host_e2e.py, linked against the library `natpy --emit shared --main hostlib.core
   --entry-name hostlib_run` built: starts it twice, runs its program body through the renamed entry function and ends
   both starts (shared-libraries.md §3d). */
#include <stdio.h>

#include "natpy_hostlib.h"

int main(int argc, char** argv) {
    int first = natpy_hostlib_init(0, NULL);
    int second = natpy_hostlib_init(argc, argv);
    printf("init %d %d\n", first, second);
    fflush(stdout);
    printf("run %d\n", hostlib_run(argc, argv));
    fflush(stdout);
    natpy_hostlib_shutdown();
    natpy_hostlib_shutdown();
    printf("done\n");
    return 0;
}
