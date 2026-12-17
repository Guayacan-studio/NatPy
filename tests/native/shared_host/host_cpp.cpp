// The C++ host of test_shared_host_e2e.py, compiled and linked with what `natpy --host-flags` prints for the shared
// bundle: starts the library through its C entry point, calls its functions through the module header and ends the
// start (shared-libraries.md §3d).
#include <cstdio>

#include "hostlib/core.h"
#include "natpy_hostlib.h"

int main(int argc, char** argv) {
    if (natpy_hostlib_init(argc, argv) != 0) return 1;
    std::printf("add %lld answer %lld\n", static_cast<long long>(NatPy::hostlib::core::add(2, 3)),
                static_cast<long long>(NatPy::hostlib::core::answer()));
    std::fflush(stdout);
    natpy_hostlib_shutdown();
    return 0;
}
