#pragma once

// Platform glue for `sys.py` (docs/05-stdlib/modules.md Wave 4).
//
// Holds the process argument vector. natpy_rt_process_init records the argv it is given; a host that starts the
// runtime without one (a shared library's init entry called with none) gets the platform's own snapshot instead.
// The `builtins` owner defines both (detail/state_impl.h).

#include <cstdint>
#include <string>
#include <vector>

#include "export.h"

namespace NatPy {
namespace rt {

// Records argv for `sys.argv`; natpy_rt_process_init calls it.
NATPY_RT_API void natpy_rt_set_argv(int argc, char** argv);

// The recorded argv, else the platform's own snapshot, else a single empty string.
NATPY_RT_API const std::vector<std::string>& _argv_effective();

inline int64_t natpy_rt_argv_count() {
    return static_cast<int64_t>(_argv_effective().size());
}

inline const char* natpy_rt_argv_at(int64_t i) {
    const auto& v = _argv_effective();
    if (i < 0 || static_cast<size_t>(i) >= v.size()) {
        return "";
    }
    return v[static_cast<size_t>(i)].c_str();
}

}  // namespace rt
}  // namespace NatPy
