#pragma once

// Pins the image containing `address` so it is never unloaded (docs/04-compiler-internals/shared-libraries.md I5):
// the collector, finalizers and thread-local destructors may run its code until the process exits. A NatPy shared
// library's generated entry TU calls it when the library loads; ELF is also linked with `-z nodelete`. Include it last:
// it brings in <windows.h> or <dlfcn.h>, whose macros the NatPy headers must not see.

#if defined(_WIN32)
#if !defined(WIN32_LEAN_AND_MEAN)
#define WIN32_LEAN_AND_MEAN
#endif
#if !defined(NOMINMAX)
#define NOMINMAX
#endif
#include <windows.h>
#else
#include <dlfcn.h>
#endif

namespace NatPy {
namespace rt {

inline bool natpy_rt_pin_image(const void* address) noexcept {
#if defined(_WIN32)
    HMODULE module = nullptr;
    return GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_PIN,
                              static_cast<LPCWSTR>(address), &module) != 0;
#else
    Dl_info info;
    if (dladdr(address, &info) == 0 || info.dli_fname == nullptr) return false;
    // Opening the image again by name only bumps its reference count; RTLD_NODELETE makes that final.
    return dlopen(info.dli_fname, RTLD_LAZY | RTLD_NOLOAD | RTLD_NODELETE) != nullptr;
#endif
}

}  // namespace rt
}  // namespace NatPy
