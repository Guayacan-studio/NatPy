// The C++ host of a static library (`--emit static`, modules.md §6.6), compiled and linked with what `natpy --host-flags`
// prints for the bundles the library uses: runs the process lifecycle itself and calls the module's functions.
#include <cstdio>
#include <mutex>

#include "hostlib/core.h"

int main(int argc, char** argv) {
    NatPy::rt::natpy_rt_process_init(argc, argv);
    {
        std::lock_guard<std::recursive_mutex> importing(NatPy::rt::natpy_rt_import_lock());
        NatPy::hostlib::core::__natpy_init_module__();
    }
    std::printf("add %lld answer %lld churn %lld\n", static_cast<long long>(NatPy::hostlib::core::add(2, 3)),
                static_cast<long long>(NatPy::hostlib::core::answer()),
                static_cast<long long>(NatPy::hostlib::core::churn(100)));
    std::fflush(stdout);
    NatPy::rt::natpy_rt_process_shutdown();
    return 0;
}
