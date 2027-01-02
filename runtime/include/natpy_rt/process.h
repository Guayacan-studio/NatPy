#pragma once

// The process lifecycle and the process-wide services every image reaches through the `builtins` owner
// (docs/04-compiler-internals/shared-libraries.md I1, I2, I6). detail/state_impl.h defines them.

#include <cstdint>
#include <mutex>
#include <string>

#include "export.h"
#include "type_id.h"

namespace NatPy {
namespace rt {

// Starts one user of the NatPy runtime; a non-null `argv` is recorded for `sys.argv` unless an earlier user set it
// (the `sys` module reads it once, at its initialization, else the process's own arguments). Each call
// is matched by one natpy_rt_process_shutdown, and initializing again after the last one aborts.
NATPY_RT_API void natpy_rt_process_init(int argc, char** argv);

// Ends one user. The last one, on the calling thread: drains executor pools, joins non-daemon threads, runs the
// `atexit` callbacks and stops the collector -- CPython's order, and never from static destruction or `std::atexit`,
// which run under the Windows loader lock after the other threads are gone.
NATPY_RT_API void natpy_rt_process_shutdown();

// Under --no-gc a release of a large structure leaves part of it for later (detail/release.h). `some` destroys a part
// of what the calling thread left, or else of what others gave up, in some 10 us, and returns whether more waits;
// `rest` destroys all that the calling thread left. On the
// default backend there is never any.
NATPY_RT_API bool natpy_rt_release_some() noexcept;
NATPY_RT_API void natpy_rt_release_rest() noexcept;

// True once the last natpy_rt_process_shutdown has drained the executor pools: `submit` refuses from then on, as
// CPython's does from its `atexit` callbacks ("cannot schedule new futures after interpreter shutdown").
NATPY_RT_API bool natpy_rt_process_executors_closed() noexcept;

// True once the last natpy_rt_process_shutdown has waited for the non-daemon threads a final time, after the
// `atexit` callbacks: a thread started later -- from a finalizer during the collector's last cycles -- would never be
// waited for, so `Thread.start()` refuses ("can't create new thread at interpreter shutdown").
NATPY_RT_API bool natpy_rt_process_finalizing() noexcept;

// Held while modules initialize: a module's `__natpy_init_module__` guard is a plain flag that relies on it
// (modules.md §6.4). Recursive, since initializing a module initializes its imports first.
NATPY_RT_API std::recursive_mutex& natpy_rt_import_lock() noexcept;

// A module's initialization raised. Its guard, like every guard it set on the way, already reads "initialized"
// (modules.md §6.4), and the guards are process-wide, so no library entry point may run code on those modules from
// then on (shared-libraries.md §3b). Both are called with natpy_rt_import_lock() held.
NATPY_RT_API void natpy_rt_mark_module_init_failed() noexcept;
NATPY_RT_API bool natpy_rt_module_init_failed() noexcept;

// The process-wide object registered under `key`, made by `make` on the first request and never destroyed
// (shared-libraries.md I2).
NATPY_RT_API void* natpy_rt_intern(uint64_t key, void* (*make)());

// The registry key of a tag type, the same in every image that instantiates it: a tag's own static
// `natpy_registry_key()` (natpy emits one per site, mixing in the ids of the type parameters in scope; a function,
// since a tag local to a function cannot have a static data member), else the tag's NTI type id (a class descriptor).
template <class Tag>
constexpr uint64_t natpy_registry_key() noexcept {
    if constexpr (requires { Tag::natpy_registry_key(); }) {
        return Tag::natpy_registry_key();
    } else {
        return natpy_type_id_v<Tag>;
    }
}

// One `T` per process for `Tag`, initialized on first use from what the captureless `Make` returns. Each image caches
// the registry's pointer, which is the same in all of them, so the static below is immutable once set.
template <class Tag, class T, class Make>
T& natpy_process_static(Make) {
    // natpy-state: caches the process-wide registry entry, the same pointer in every image
    static T* const instance = static_cast<T*>(natpy_rt_intern(natpy_registry_key<Tag>(), []() -> void* {
        return new T(Make{}());
    }));
    return *instance;
}

// One value-initialized `T` per process for `Tag`.
template <class Tag, class T>
T& natpy_process_static() {
    return natpy_process_static<Tag, T>([] { return T(); });
}

}  // namespace rt
}  // namespace NatPy
