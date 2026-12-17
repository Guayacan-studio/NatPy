#pragma once

// Platform glue for `atexit.py` (docs/05-stdlib/modules.md Wave 4).
//
// Callbacks are held in a C++ `std::vector<std::function<void()>>`, not a
// NatPy `list[Callable[[], None]]`: `list[T]` requires `T` to be
// equality-comparable and `std::function` is not
// (tests/cases/test_registry.py notes the same).
//
// They are NOT run from a C `std::atexit` trampoline. A `std::atexit`
// handler fires during C-runtime teardown, by which point the NatPy
// object runtime (the SGCL collector) may already be shut down --
// touching a GC-managed object from a callback then is a use-after-free.
// Instead the last natpy_rt_process_shutdown calls `run_all()`, after the
// non-daemon threads are joined and before the collector stops, while the
// runtime is fully alive (process.h). This covers a normal exit and
// `sys.exit()`; it does NOT cover `std::abort` / a fatal signal, same as
// CPython on a hard crash.
//
// Callbacks run last-in-first-out. An exception from one is swallowed so
// the rest still run.

#include <functional>
#include <mutex>
#include <vector>

#include "function.h"
#include "export.h"

namespace NatPy {
namespace rt {
namespace atexit_rt {

// Defined by the `builtins` owner, so a callback registered from any image runs once (shared-libraries.md I1).
// `slots_mutex` guards both: any thread may register.
NATPY_RT_API std::mutex& slots_mutex();
NATPY_RT_API std::vector<Function<void()>>& slots();
NATPY_RT_API bool& already_ran();

inline void add(Function<void()> fn) {
    std::lock_guard<std::mutex> g(slots_mutex());
    slots().push_back(std::move(fn));
}

// Called by the last natpy_rt_process_shutdown. Idempotent. A callback may register another, which runs next.
inline void run_all() {
    {
        std::lock_guard<std::mutex> g(slots_mutex());
        if (already_ran()) {
            return;
        }
        already_ran() = true;
    }
    for (;;) {
        Function<void()> fn;
        {
            std::lock_guard<std::mutex> g(slots_mutex());
            if (slots().empty()) {
                return;
            }
            fn = std::move(slots().back());
            slots().pop_back();
        }
        if (fn) {
            try {
                fn();
            } catch (...) {
                // CPython prints a traceback and continues; NatPy has no
                // interpreter-level traceback machinery here.
            }
        }
    }
}

// Best-effort unregister: a plain function or a bound method has a comparable identity (function.h);
// a lambda or closure cannot be compared and is left in place.
inline void remove(const Function<void()>& fn) {
    std::lock_guard<std::mutex> g(slots_mutex());
    auto& s = slots();
    const NatpyCallableIdentity& target = fn.natpy_identity();
    if (target.kind == NatpyCallableIdentity::Kind::None) {
        return;
    }
    for (size_t i = s.size(); i-- > 0;) {
        if (s[i].natpy_identity() == target) {
            s.erase(s.begin() + static_cast<std::ptrdiff_t>(i));
        }
    }
}

}  // namespace atexit_rt
}  // namespace rt
}  // namespace NatPy
