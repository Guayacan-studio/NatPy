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
#elif !defined(_WIN32)
#include <fstream>
#endif

#if defined(__ANDROID__)
#include <malloc.h>
#endif

#include "../natpy.h"
#include "../async.h"
#include "../atexit_native.h"
#include "../process.h"
#include "../random.h"
#include "../sys_native.h"
#include "../threading.h"

#if !defined(NATPY_RT_NO_GC)
#include "sgcl/state_impl.h"
#else
#include "block_pool.h"
#endif

namespace NatPy {
namespace rt {

// --- class descriptors (I2) ---

NatPy::rt::Ref<type> __type() {
    static auto* const s = new NatPy::rt::Ref<type>(natpy_make_ref<type>("type", "builtins", natpy_type_info<type>()));
    return *s;
}

bool natpy_order_by_class(object* lhs, object* rhs, const char* op) {
    const bool less = op[0] == '<', or_equal = op[1] == '=';
    const auto side = [&](bool below) { return below ? (or_equal ? NATPY_BELOW_LE : NATPY_BELOW_LT) : (or_equal ? NATPY_BELOW_GE : NATPY_BELOW_GT); };
    int answer = natpy_own_compare(lhs, rhs, side(less));
    if (answer < 0) answer = natpy_own_compare(rhs, lhs, side(!less));
    if (answer < 0) natpy_throw_unordered(op, lhs, rhs);
    return answer != 0;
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

NatPy::rt::Ref<type> natpy_tuple_class() {
    static auto* const s = new NatPy::rt::Ref<type>(natpy_make_ref<type>("tuple", "builtins"));
    return *s;
}
NatPy::rt::Ref<type> natpy_none_class() {
    static auto* const s = new NatPy::rt::Ref<type>(natpy_make_ref<type>("NoneType", "builtins"));
    return *s;
}
NatPy::rt::Ref<type> natpy_function_class() {
    static auto* const s = new NatPy::rt::Ref<type>(natpy_make_ref<type>("function", "builtins"));
    return *s;
}
NatPy::rt::Ref<type> natpy_method_class() {
    static auto* const s = new NatPy::rt::Ref<type>(natpy_make_ref<type>("method", "builtins"));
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

AsyncStep*& natpy_async_step() noexcept {
    thread_local AsyncStep* step = nullptr;
    return step;
}

void*& natpy_async_loop() noexcept {
    thread_local void* loop = nullptr;
    return loop;
}

NatpyHandling*& natpy_handling_top() noexcept {
    static thread_local NatpyHandling* top = nullptr;
    return top;
}

void natpy_throw_carrier(Ref<Exception> exc) { throw NatpyThrown{std::move(exc)}; }

// --- the runtime's own classes: their TypeInfo, whose accessor anchors each vtable here (I3) ---

void object::__natpy_key_function__() {}  // the base of the overrides generated classes declare
NATPY_RT_TYPE_INFO_DEFINE(type)
NATPY_RT_TYPE_INFO_DEFINE(generic_type)
NATPY_RT_TYPE_INFO_DEFINE(EnumType)
NATPY_RT_TYPE_INFO_DEFINE(StringStorage)
NATPY_RT_TYPE_INFO_DEFINE(Exception)
NATPY_RT_TYPE_INFO_DEFINE(LookupError)
NATPY_RT_TYPE_INFO_DEFINE(KeyError)
NATPY_RT_TYPE_INFO_DEFINE(TypeError)
NATPY_RT_TYPE_INFO_DEFINE(IndexError)
NATPY_RT_TYPE_INFO_DEFINE(ValueError)
NATPY_RT_TYPE_INFO_DEFINE(AssertionError)
NATPY_RT_TYPE_INFO_DEFINE(NullPointerException)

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
        if (__argv != nullptr) out.assign(__argv, __argv + __argc);  // null in a program with a wide entry point
#elif defined(__APPLE__)
        char** const args = *_NSGetArgv();
        out.assign(args, args + *_NSGetArgc());
#else
        std::ifstream args("/proc/self/cmdline", std::ios::binary);
        for (std::string arg; std::getline(args, arg, '\0');) out.push_back(arg);
#endif
        if (out.empty()) out.emplace_back();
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

// --- small blocks (detail/small_alloc.h) ---

#if defined(NATPY_RT_NO_GC)
namespace release {
namespace {
// What one refill of a thread's list, which brings up to 512 blocks, destroys of what waits; and the memory above
// which a larger allocation destroys one more. An object costs one unit and is a block, and a list's items cost one for
// every 32 pointers, so a program that allocates destroys what waits at least as fast as it can build something new.
constexpr unsigned kHelp = 512;
constexpr size_t kBytesPerUnit = 256;
void help(size_t units) noexcept;
}  // namespace
}  // namespace release

namespace small_alloc {
namespace {
// What the threads share. Immortal and never locked.
constinit block_pool::Stacks stacks;
constinit block_pool::Stacks::Head free_chains[kClasses]{};
constinit block_pool::Fresh fresh;

void give(size_t c, Block* first) noexcept { stacks.push(free_chains[c], first); }

// Returns a chain of class `c`: one some thread gave back, or blocks never used before.
Block* take(size_t c) {
    if (void* const chain = stacks.pop(free_chains[c])) return static_cast<Block*>(chain);
    const size_t size = (c + 1) * kGranule;
    char* const at = fresh.take();
    Block* next = nullptr;
    for (size_t i = fresh.kBatch / size; i-- > 0;) next = ::new (at + i * size) Block{next};
    return next;
}

// Gives a thread's blocks back when it ends. Its lists then stay empty with no room: whatever the thread still frees
// or allocates goes through the pool.
constinit thread_local bool thread_ended = false;
struct ThreadEnd {
    ThreadLists* first = nullptr;
    bool used = false;
    ~ThreadEnd() {
        natpy_rt_release_rest();
        thread_ended = true;
        for (ThreadLists* lists = first; lists != nullptr; lists = lists->next) {
            for (size_t c = 0; c < kClasses; ++c) {
                FreeList& list = lists->classes[c];
                if (list.first != nullptr) give(c, std::exchange(list.first, nullptr));
                list.room = 0;
            }
        }
    }
};
thread_local ThreadEnd thread_end;

// Whether the thread is past its end; if not, its end will destroy what it left.
bool ends_here() noexcept {
    if (thread_ended) return true;
    thread_end.used = true;
    return false;
}

// Whether this thread may keep free blocks in `lists`, registering them at the first call.
bool caches(ThreadLists& lists) noexcept {
    if (thread_ended) return false;
    if (!lists.registered) {
        lists.registered = true;
        lists.next = std::exchange(thread_end.first, &lists);
        for (FreeList& list : lists.classes) list.room = kMostCached;
    }
    return true;
}
}  // namespace

void* refill(ThreadLists& lists, size_t c) {
    release::help(release::kHelp);  // first: what it destroys is the nearest memory there is
    if (Block* const freed = lists.classes[c].first) {
        lists.classes[c].first = freed->next;
        ++lists.classes[c].room;
        return freed;
    }
    Block* const got = take(c);
    if (got->next == nullptr) return got;
    if (!caches(lists)) {
        give(c, got->next);
        return got;
    }
    unsigned n = 0;
    for (Block* b = got->next; b != nullptr; b = b->next) ++n;
    lists.classes[c].first = got->next;
    lists.classes[c].room = kMostCached - n;  // no chain is longer: a thread keeps no more, and takes fewer new ones
    return got;
}

void overflow(ThreadLists& lists, size_t c, Block* block) noexcept {
    block->next = nullptr;
    if (!caches(lists)) return give(c, block);
    FreeList& list = lists.classes[c];
    if (list.room == 0) {
        Block* last = list.first;
        for (unsigned i = 1; i < kMostCached / 2; ++i) last = last->next;
        Block* const rest = std::exchange(last->next, nullptr);
        give(c, list.first);
        list.first = rest;
        list.room = kMostCached / 2;
    }
    block->next = list.first;
    list.first = block;
    --list.room;
}

void* allocate_from_system(size_t n) {
    release::help(n / release::kBytesPerUnit + 1);
    return ::operator new(n);
}
}  // namespace small_alloc

#include "release_impl.h"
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

#if defined(__ANDROID__) && defined(__aarch64__) && !defined(NATPY_RT_NO_GC)
// From Android 11 on, malloc returns pointers whose top byte holds a tag. SGCL finds the page of an object by its
// address, within 48 bits, so tagging is turned off before it allocates; pointers already handed out stay valid. Android 11
// (API level 30) has no call for it, only the app's manifest.
void untag_heap() {
    if (mallopt(M_BIONIC_SET_HEAP_TAGGING_LEVEL, M_HEAP_TAGGING_LEVEL_NONE) != 0) return;
    void* const probe = std::malloc(1);
    const bool tagged = (reinterpret_cast<std::uintptr_t>(probe) >> 56) != 0;
    std::free(probe);
    if (!tagged) return;
    std::fputs("natpy: the garbage collector cannot use this device's tagged heap pointers: set "
               "android:allowNativeHeapPointerTagging=\"false\" on <application> in AndroidManifest.xml, or build with "
               "--no-gc\n", stderr);
    std::abort();
}
#endif
}  // namespace

bool natpy_rt_release_some() noexcept {
#if defined(NATPY_RT_NO_GC)
    return release::some();
#else
    return false;
#endif
}

void natpy_rt_release_rest() noexcept {
#if defined(NATPY_RT_NO_GC)
    while (release::some_of_rest()) {
    }
#endif
}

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
#if defined(__ANDROID__) && defined(__aarch64__) && !defined(NATPY_RT_NO_GC)
    if (lifecycle_users == 0) untag_heap();
#endif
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
#else
    release::everything();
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

#if defined(NATPY_RT_NO_GC)
namespace ref_list_detail {

namespace {
void* allocate_slots(size_t n) { return small_alloc::allocate(n * sizeof(void*)); }
void free_slots(void** slots, size_t n) noexcept {
    if (slots != nullptr) small_alloc::deallocate(slots, n * sizeof(void*));
}
}  // namespace

// RefSlotVector (detail/ref_list_storage.h): the untyped half of every list of handles, compiled here once.
void* RefSlotVector::open_gap(size_t pos, size_t n) {
    if (size_ + n > capacity_) reserve(std::max(size_ + n, capacity_ * 2));
    if (pos < size_) std::memmove(slots_ + pos + n, slots_ + pos, (size_ - pos) * sizeof(void*));
    size_ += n;
    return slots_ + pos;
}

namespace {
struct SlotPart : release::Part {
    void** slots;
    size_t size;
    size_t capacity;
    RefSlotVector::Destroy destroy;

    static bool release_some(Part* self, unsigned& budget) noexcept {
        auto* const p = static_cast<SlotPart*>(self);
        while (p->size != 0) {
            if (budget == 0) return false;
            --budget;
            p->size = p->destroy(p->slots, p->size, release::kItemsPerUnit);
        }
        free_slots(p->slots, p->capacity);
        release::free_part(p);
        return true;
    }
};

// Releases `n` handles that left their list; false if they went, with their buffer of `capacity`, into a Part.
bool release_slots(void** slots, size_t n, size_t capacity, RefSlotVector::Destroy destroy) noexcept {
    if (n == 1) {
        destroy(slots, 1, 1);
        return true;
    }
    if (release::fits(n, n / release::kItemsPerUnit)) {
        release::Scope scope;
        destroy(slots, n, n);
        return true;
    }
    release::release_part(
        release::make_part<SlotPart>(release::Part{&SlotPart::release_some}, slots, n, capacity, destroy));
    return false;
}
}  // namespace

// The handles leave the list before they are released: a `__del__` may read the list, or change it.
void RefSlotVector::close_gap(size_t pos, size_t n) noexcept {
    if (n == 0) return;
    if (n == size_) {
        void** const removed = std::exchange(slots_, nullptr);
        const size_t capacity = std::exchange(capacity_, 0);
        size_ = 0;
        if (!release_slots(removed, n, capacity, destroy_)) return;
        if (slots_ == nullptr) {
            slots_ = removed;
            capacity_ = capacity;
        } else {
            free_slots(removed, capacity);
        }
        return;
    }
    void* few[16];
    void** const removed = n <= std::size(few) ? few : static_cast<void**>(allocate_slots(n));
    std::memcpy(removed, slots_ + pos, n * sizeof(void*));
    std::memmove(slots_ + pos, slots_ + pos + n, (size_ - pos - n) * sizeof(void*));
    size_ -= n;
    if (n == 1) {
        destroy_(few, 1, 1);
    } else if (removed == few) {
        release::Scope scope;
        destroy_(few, n, n);
    } else if (release_slots(removed, n, n, destroy_)) {
        free_slots(removed, n);
    }
}

void RefSlotVector::reserve(size_t n) {
    if (n <= capacity_) return;
    void** grown = static_cast<void**>(allocate_slots(n));
    if (size_ != 0) std::memcpy(grown, slots_, size_ * sizeof(void*));
    free_slots(slots_, capacity_);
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
        free_slots(slots_, capacity_);
        slots_ = nullptr;
        capacity_ = 0;
        return;
    }
    void** shrunk = static_cast<void**>(allocate_slots(size_));
    std::memcpy(shrunk, slots_, size_ * sizeof(void*));
    free_slots(slots_, capacity_);
    slots_ = shrunk;
    capacity_ = size_;
}

void RefSlotVector::release() noexcept {
    close_gap(0, size_);
    free_slots(slots_, capacity_);
    slots_ = nullptr;
    capacity_ = 0;
}

}  // namespace ref_list_detail
#endif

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
