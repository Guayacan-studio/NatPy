#pragma once

// Defines the process-wide state the runtime headers declare NATPY_RT_API (docs/04-compiler-internals/
// shared-libraries.md I1), and SGCL's. Exactly one translation unit of the image that owns it includes this file:
// the `builtins` module's own .cpp (src/codegen/emit_runtime_owner.cpp), or a test executable that links no
// `builtins`. That translation unit also defines natpy_throw_zero_division, natpy_throw_overflow_error and
// natpy_translate_foreign, which construct classes only `builtins` can name.
//
// Every object below is immortal (allocated and never destroyed) or trivially destructible: the collector, a
// finalizer or a thread still running may reach it during static destruction, which inside a shared library runs
// under the loader lock (I6).

#include <cstdio>
#include <cstdlib>
#include <new>
#include <optional>
#include <string>
#include <unordered_map>
#include <vector>

#if defined(__APPLE__)
#include <crt_externs.h>
#endif

#include "../natpy.h"
#include "../atexit_native.h"
#include "../process.h"
#include "../random.h"
#include "../sys_native.h"
#include "../threading.h"

#if !defined(NATPY_RT_NO_GC)
#include "sgcl/state_impl.h"
#endif

namespace NatPy {
namespace rt {

// --- class descriptors (I2) ---

NatPy::rt::Ref<type> __type() {
    static auto* const s = new NatPy::rt::Ref<type>(natpy_make_ref<type>("type", "builtins", natpy_type_info<type>()));
    return *s;
}

NatPy::rt::Ref<type> natpy_int_class() {
    static auto* const s = new NatPy::rt::Ref<type>(natpy_make_ref<type>("int", "builtins", natpy_type_info<Boxed<int64_t>>()));
    return *s;
}

NatPy::rt::Ref<type> natpy_float_class() {
    static auto* const s = new NatPy::rt::Ref<type>(natpy_make_ref<type>("float", "builtins", natpy_type_info<Boxed<double>>()));
    return *s;
}

NatPy::rt::Ref<type> natpy_bool_class() {
    static auto* const s = new NatPy::rt::Ref<type>(natpy_make_ref<type>("bool", "builtins", natpy_type_info<Boxed<bool>>()));
    return *s;
}

NatPy::rt::Ref<type> natpy_none_class() {
    static auto* const s = new NatPy::rt::Ref<type>(natpy_make_ref<type>("NoneType", "builtins"));
    return *s;
}

template <>
const NatpyDynOps* ti_detail::dyn_ops_of<object>() noexcept {
    return ti_detail::dyn_ops_table<object>();
}
template <>
const NatpyDynOps* ti_detail::dyn_ops_of<type>() noexcept {
    return ti_detail::dyn_ops_table<type>();
}

NatPy::rt::Ref<type> object::s__class__() {
    static auto* const s = new NatPy::rt::Ref<type>(natpy_make_ref<type>("object", "builtins", natpy_type_info<object>()));
    return *s;
}

#define NATPY_RT_DEFINE_EXCEPTION_CLASS(Class)                                                                     \
    NatPy::rt::Ref<Class::type_npy7> Class::s__class__() {                                                         \
        static auto* const s = new NatPy::rt::Ref<type_npy7>(natpy_make_ref<type_npy7>());                         \
        return *s;                                                                                                 \
    }
NATPY_RT_DEFINE_EXCEPTION_CLASS(Exception)
NATPY_RT_DEFINE_EXCEPTION_CLASS(LookupError)
NATPY_RT_DEFINE_EXCEPTION_CLASS(KeyError)
NATPY_RT_DEFINE_EXCEPTION_CLASS(TypeError)
NATPY_RT_DEFINE_EXCEPTION_CLASS(IndexError)
NATPY_RT_DEFINE_EXCEPTION_CLASS(ValueError)
NATPY_RT_DEFINE_EXCEPTION_CLASS(AssertionError)
NATPY_RT_DEFINE_EXCEPTION_CLASS(NullPointerException)
#undef NATPY_RT_DEFINE_EXCEPTION_CLASS

const void* natpy_none_identity() noexcept {
    static const char identity = 0;
    return &identity;
}

// --- the handled exception (exceptions.md §2) ---

NatpyHandling*& natpy_handling_top() noexcept {
    static thread_local NatpyHandling* top = nullptr;
    return top;
}

void natpy_throw_carrier(Ref<Exception> exc) { throw NatpyThrown{std::move(exc)}; }

// --- key functions (I3) ---

void object::__natpy_key_function__() {}
void type::__natpy_key_function__() {}
void generic_type::__natpy_key_function__() {}
void EnumType::__natpy_key_function__() {}
void IntEnumType::__natpy_key_function__() {}
void StrEnumType::__natpy_key_function__() {}
void StringStorage::__natpy_key_function__() {}
void Exception::__natpy_key_function__() {}
void LookupError::__natpy_key_function__() {}
void KeyError::__natpy_key_function__() {}
void TypeError::__natpy_key_function__() {}
void IndexError::__natpy_key_function__() {}
void ValueError::__natpy_key_function__() {}
void AssertionError::__natpy_key_function__() {}
void NullPointerException::__natpy_key_function__() {}

// --- sys.argv ---

namespace {
std::vector<std::string>& argv_storage() {
    static auto* const v = new std::vector<std::string>();
    return *v;
}
}  // namespace

void natpy_rt_set_argv(int argc, char** argv) {
    auto& v = argv_storage();
    v.clear();
    for (int i = 0; i < argc; ++i) {
        v.emplace_back(argv && argv[i] ? argv[i] : "");
    }
}

const std::vector<std::string>& _argv_effective() {
    auto& v = argv_storage();
    if (!v.empty()) {
        return v;
    }
    static auto* const fallback = new std::vector<std::string>([] {
        std::vector<std::string> out;
#if defined(_WIN32)
        for (int i = 0; i < __argc && __argv; ++i) {
            out.emplace_back(__argv[i] ? __argv[i] : "");
        }
#elif defined(__APPLE__)
        int n = *_NSGetArgc();
        char** a = *_NSGetArgv();
        for (int i = 0; i < n && a; ++i) {
            out.emplace_back(a[i] ? a[i] : "");
        }
#else
        std::FILE* f = std::fopen("/proc/self/cmdline", "rb");
        if (f) {
            std::string cur;
            int c;
            while ((c = std::fgetc(f)) != EOF) {
                if (c == 0) {
                    out.push_back(cur);
                    cur.clear();
                } else {
                    cur.push_back(static_cast<char>(c));
                }
            }
            if (!cur.empty()) {
                out.push_back(cur);
            }
            std::fclose(f);
        }
#endif
        if (out.empty()) {
            out.emplace_back("");
        }
        return out;
    }());
    return *fallback;
}

// --- atexit ---

namespace atexit_rt {
std::mutex& slots_mutex() {
    static auto* const m = new std::mutex();
    return *m;
}

std::vector<Function<void()>>& slots() {
    static auto* const v = new std::vector<Function<void()>>();
    return *v;
}

bool& already_ran() {
    static bool v = false;
    return v;
}
}  // namespace atexit_rt

// --- threading ---

int64_t natpy_rt_thread_next_counter() noexcept {
    static std::atomic<int64_t> ctr{0};
    return ctr.fetch_add(1, std::memory_order_relaxed) + 1;
}

std::atomic<int64_t>& natpy_rt_thread_active_counter() noexcept {
    static std::atomic<int64_t> c{0};
    return c;
}

namespace detail_threading {
const NatpyWorkPoolCore*& current_pool() noexcept {
    thread_local const NatpyWorkPoolCore* pool = nullptr;
    return pool;
}

std::mutex& pool_registry_mutex() noexcept {
    static auto* const m = new std::mutex();
    return *m;
}

std::vector<std::weak_ptr<NatpyWorkPoolCore>>& pool_registry() noexcept {
    static auto* const v = new std::vector<std::weak_ptr<NatpyWorkPoolCore>>();
    return *v;
}

std::mutex& registry_mutex() noexcept {
    static auto* const m = new std::mutex();
    return *m;
}

std::vector<std::shared_ptr<NatpyThreadExit>>& registry() noexcept {
    static auto* const v = new std::vector<std::shared_ptr<NatpyThreadExit>>();
    return *v;
}
}  // namespace detail_threading

// --- random ---

namespace natpy_rt_detail {
MT19937State& natpy_rt_random_engine() {
    static auto* const engine = new MT19937State([] {
        MT19937State st;
        mt19937_seed_int64(st, static_cast<int64_t>(natpy_rt_random_device_seed()));
        return st;
    }());
    return *engine;
}
}  // namespace natpy_rt_detail

// --- refcount statistics ---

#if defined(NATPY_RT_NO_GC) && defined(NATPY_RT_REFCOUNT_STATS)
std::atomic<uint64_t>& natpy_refcount_stats_retains() {
    static std::atomic<uint64_t> n{0};
    return n;
}

std::atomic<uint64_t>& natpy_refcount_stats_releases() {
    static std::atomic<uint64_t> n{0};
    return n;
}
#endif

// --- process lifecycle (I6) ---

namespace {
std::mutex& lifecycle_mutex() {
    static auto* const m = new std::mutex();
    return *m;
}
int lifecycle_users = 0;
bool lifecycle_ended = false;
std::atomic<bool> executors_closed{false};
std::atomic<bool> finalizing{false};
}  // namespace

bool natpy_rt_process_executors_closed() noexcept {
    return executors_closed.load(std::memory_order_acquire);
}

bool natpy_rt_process_finalizing() noexcept {
    return finalizing.load(std::memory_order_acquire);
}

void natpy_rt_process_init(int argc, char** argv) {
    std::lock_guard<std::mutex> g(lifecycle_mutex());
    if (lifecycle_ended) {
        std::fputs("natpy: the runtime was started again after its final shutdown\n", stderr);
        std::abort();
    }
    ++lifecycle_users;
    if (argv != nullptr && argv_storage().empty()) {
        natpy_rt_set_argv(argc, argv);
    }
}

void natpy_rt_process_shutdown() {
    {
        std::lock_guard<std::mutex> g(lifecycle_mutex());
        if (lifecycle_users == 0) {
            return;  // unmatched by an init
        }
        if (--lifecycle_users > 0) {
            return;
        }
        lifecycle_ended = true;
    }
    executors_closed.store(true, std::memory_order_release);
    detail_threading::pool_drain_all();
    detail_threading::natpy_rt_thread_join_all_nondaemon();
    atexit_rt::run_all();
    // An `atexit` callback may start threads; they finish before the collector stops, and none starts after.
    detail_threading::natpy_rt_thread_join_all_nondaemon();
    finalizing.store(true, std::memory_order_release);
#if !defined(NATPY_RT_NO_GC)
    sgcl::collector::terminate();
#endif
}

std::recursive_mutex& natpy_rt_import_lock() noexcept {
    static auto* const m = new std::recursive_mutex();
    return *m;
}

namespace {
std::atomic<bool> module_init_failed{false};
}  // namespace

void natpy_rt_mark_module_init_failed() noexcept {
    module_init_failed.store(true, std::memory_order_release);
}

bool natpy_rt_module_init_failed() noexcept {
    return module_init_failed.load(std::memory_order_acquire);
}

namespace {
struct InternEntry {
    std::once_flag made;
    void* value = nullptr;
};

// The registry entry of `key`, its value made once by `make`.
template <class Make>
void* intern(uint64_t key, Make&& make) {
    // The map's lock is held only to find the key's entry: `make` runs user code, which may block on another thread
    // that interns a different key, so each key waits only for its own first `make`, like a function-local static.
    static auto* const m = new std::mutex();
    static auto* const entries = new std::unordered_map<uint64_t, InternEntry*>();
    InternEntry* entry;
    {
        std::lock_guard<std::mutex> g(*m);
        InternEntry*& slot = (*entries)[key];
        if (slot == nullptr) slot = new InternEntry();
        entry = slot;
    }
    std::call_once(entry->made, [&] { entry->value = make(); });
    return entry->value;
}
}  // namespace

void* natpy_rt_intern(uint64_t key, void* (*make)()) { return intern(key, make); }

Ref<generic_type> natpy_generic_class_of(const TypeInfo* described, const char* name, const char* module) noexcept {
    // Every image's copy of `described` caches the one registry handle, keyed like the descriptor class it stands in
    // for (runtime-type-info.md §7).
    const void* handle = described->cls.load(std::memory_order_acquire);
    if (handle == nullptr) {
        handle = intern(natpy_type_mix(natpy_type_hash("builtins.type"), described->id), [&]() -> void* {
            return new Ref<generic_type>(natpy_make_ref<generic_type>(name, module, described));
        });
        described->cls.store(handle, std::memory_order_release);
    }
    return *static_cast<const Ref<generic_type>*>(handle);
}

namespace {
struct RegisteredType {
    uint64_t origin;
    std::vector<uint64_t> args;
    const char* qualname;
};
}  // namespace

void natpy_rt_register_type(const TypeInfo& ti) noexcept {
    // One entry per id for the whole process, whichever image binds first: a second, structurally different type
    // with the same 64-bit id would make the two indistinguishable to every type test (runtime-type-info.md §2).
    static auto* const m = new std::mutex();
    static auto* const types = new std::unordered_map<uint64_t, RegisteredType>();
    std::vector<uint64_t> args(ti.args, ti.args + ti.n_args);
    std::lock_guard<std::mutex> g(*m);
    auto [it, inserted] = types->try_emplace(ti.id, RegisteredType{ti.origin, args, ti.qualname});
    if (!inserted && (it->second.origin != ti.origin || it->second.args != args)) {
        std::fprintf(stderr, "natpy: fatal: type id collision between '%s' and '%s'\n", it->second.qualname,
                     ti.qualname);
        std::abort();
    }
}

namespace ref_list_detail {

// RefSlotVector (detail/ref_list_storage.h): the untyped half of every list of handles, compiled here once.
void* RefSlotVector::open_gap(size_t pos, size_t n) {
    if (size_ + n > capacity_) reserve(std::max(size_ + n, capacity_ * 2));
    if (pos < size_) std::memmove(slots_ + pos + n, slots_ + pos, (size_ - pos) * sizeof(void*));
    size_ += n;
    return slots_ + pos;
}

void RefSlotVector::close_gap(size_t pos, size_t n) noexcept {
    for (size_t i = pos; i < pos + n; ++i) destroy_(slots_ + i);
    if (pos + n < size_) std::memmove(slots_ + pos, slots_ + pos + n, (size_ - pos - n) * sizeof(void*));
    size_ -= n;
}

void RefSlotVector::reserve(size_t n) {
    if (n <= capacity_) return;
    void** grown = static_cast<void**>(::operator new(n * sizeof(void*)));
    if (size_ != 0) std::memcpy(grown, slots_, size_ * sizeof(void*));
    ::operator delete(slots_);
    slots_ = grown;
    capacity_ = n;
}

void RefSlotVector::steal(RefSlotVector& other) noexcept {
    release();
    slots_ = std::exchange(other.slots_, nullptr);
    size_ = std::exchange(other.size_, 0);
    capacity_ = std::exchange(other.capacity_, 0);
}

void RefSlotVector::shrink_to_fit() {
    if (size_ == capacity_) return;
    if (size_ == 0) {
        ::operator delete(slots_);
        slots_ = nullptr;
        capacity_ = 0;
        return;
    }
    void** shrunk = static_cast<void**>(::operator new(size_ * sizeof(void*)));
    std::memcpy(shrunk, slots_, size_ * sizeof(void*));
    ::operator delete(slots_);
    slots_ = shrunk;
    capacity_ = size_;
}

void RefSlotVector::release() noexcept {
    close_gap(0, size_);
    ::operator delete(slots_);
    slots_ = nullptr;
    capacity_ = 0;
}

}  // namespace ref_list_detail

void natpy_rt_bind_type(TypeInfo& ti, NatpyDisplayEntry* deep, NatpySecondaryEntry* secondary,
                        const NatpyBindPlan& plan, const int32_t* display_deltas,
                        const int32_t* secondary_deltas) noexcept {
    uint32_t f = ti.flags.load(std::memory_order_acquire);
    while ((f & NATPY_TI_UNBOUND) != 0) {
        if ((f & NATPY_TI_BINDING) == 0 &&
            ti.flags.compare_exchange_weak(f, f | NATPY_TI_BINDING, std::memory_order_acq_rel)) {
            // A variance view publishes nothing: every lookup misses and retries on the viewed object, so a view
            // never answers for its own class (generic-variance.md §6, "Transparency").
            if ((ti.flags.load(std::memory_order_relaxed) & NATPY_TI_VIEW) == 0) {
                for (size_t k = 0; k < plan.n_display; ++k) {
                    NatpyDisplayEntry& e = k < kNatpyDisplaySize ? ti.display[k] : deep[k - kNatpyDisplaySize];
                    e.delta = display_deltas[k];
                    e.id.store(plan.display_ids[k], std::memory_order_release);
                }
                for (size_t i = 0; i < plan.n_secondary; ++i) {
                    secondary[i].delta = secondary_deltas[plan.secondary_source[i]];
                }
                ti.secondary_bitmap.store(plan.bitmap, std::memory_order_release);
            }
            natpy_rt_register_type(ti);
            ti.flags.fetch_and(~(NATPY_TI_UNBOUND | NATPY_TI_BINDING), std::memory_order_release);
            return;
        }
        std::this_thread::yield();
        f = ti.flags.load(std::memory_order_acquire);
    }
}

}  // namespace rt
}  // namespace NatPy
