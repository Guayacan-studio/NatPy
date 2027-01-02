// Memory for the --no-gc backend's objects and container storage: blocks of up to 256 bytes come from per-thread free
// lists, so allocating and freeing one costs a few instructions and no lock (docs/01-type-system/memory-model.md §4a).
//
// Each image keeps its own lists, but every block has the same origin: chunks the `builtins` owner carves and never
// returns to the system. A block may therefore be freed by any thread and through any image. What threads share is
// lock-free (detail/block_pool.h): none waits for another. Builds under a sanitizer use the system's allocator, which
// the sanitizer watches.
#pragma once

#include <cstddef>
#include <new>
#include <type_traits>

#include "../export.h"

#if defined(__SANITIZE_ADDRESS__) || defined(__SANITIZE_THREAD__)
#define NATPY_RT_SYSTEM_ALLOC 1
#elif defined(__has_feature)
#if __has_feature(address_sanitizer) || __has_feature(thread_sanitizer) || __has_feature(memory_sanitizer)
#define NATPY_RT_SYSTEM_ALLOC 1
#endif
#endif

namespace NatPy::rt::small_alloc {

inline constexpr size_t kGranule = 16;
inline constexpr size_t kLargest = 256;
inline constexpr size_t kClasses = kLargest / kGranule;
// A thread's list gives half its blocks back to the shared pool once it holds this many.
inline constexpr unsigned kMostCached = 512;

struct Block {
    Block* next;
};

struct FreeList {
    Block* first;
    // Frees left before the list is trimmed; 0 also in a thread that has not registered or has ended.
    unsigned room;
};

// An object with no owner left, waiting for the destruction it was found in to unwind (object::natpy_die).
struct DeadObject {
    const void* object;
    DeadObject* next;
};
inline constexpr unsigned kDeepestDeath = 64;
// How many `__del__` calls inside each other destroy at once what they drop.
inline constexpr unsigned kDeepestFinalizer = 16;

struct ThreadLists {
    FreeList classes[kClasses];
    ThreadLists* next;  // the thread's lists of another image
    bool registered;
    unsigned dying;  // how many objects are being destroyed, each inside the one before
    DeadObject* dead;
    unsigned finalizing;  // how many `__del__` calls are running, each inside the one before
};

// The slow paths, in the `builtins` owner: a block of class `c` when the thread has none, and a free into a full list.
NATPY_RT_API void* refill(ThreadLists& lists, size_t c);
NATPY_RT_API void overflow(ThreadLists& lists, size_t c, Block* block) noexcept;

// Trivially constructed and destroyed: usable at any point of a thread's life, with no guard on access.
// natpy-state: every image's lists hold blocks of the owner's one pool, so a copy per image is harmless.
inline constinit thread_local ThreadLists thread_lists{};

inline void* allocate(size_t n) {
#if !defined(NATPY_RT_SYSTEM_ALLOC)
    if (n - 1 < kLargest) {
        const size_t c = (n - 1) / kGranule;
        ThreadLists& lists = thread_lists;
        FreeList& list = lists.classes[c];
        Block* const b = list.first;
        if (b == nullptr) return refill(lists, c);
        list.first = b->next;
        ++list.room;
        return b;
    }
#endif
    return ::operator new(n);
}

inline void deallocate(void* p, size_t n) noexcept {
#if !defined(NATPY_RT_SYSTEM_ALLOC)
    if (n - 1 < kLargest) {
        const size_t c = (n - 1) / kGranule;
        ThreadLists& lists = thread_lists;
        FreeList& list = lists.classes[c];
        Block* const b = static_cast<Block*>(p);
        if (list.room == 0) return overflow(lists, c, b);
        b->next = list.first;
        list.first = b;
        --list.room;
        return;
    }
#endif
    ::operator delete(p);
}

// The standard allocator over it, for the containers behind `list`, `dict` and `set`.
template <typename T>
struct Allocator {
    using value_type = T;
    using is_always_equal = std::true_type;

    Allocator() noexcept = default;
    template <typename U>
    Allocator(const Allocator<U>&) noexcept {}

    T* allocate(size_t n) {
        if (n > static_cast<size_t>(-1) / sizeof(T)) throw std::bad_array_new_length();
        if constexpr (alignof(T) > kGranule) {
            return static_cast<T*>(::operator new(n * sizeof(T), std::align_val_t(alignof(T))));
        } else {
            return static_cast<T*>(small_alloc::allocate(n * sizeof(T)));
        }
    }
    void deallocate(T* p, size_t n) noexcept {
        if constexpr (alignof(T) > kGranule) {
            ::operator delete(p, std::align_val_t(alignof(T)));
        } else {
            small_alloc::deallocate(p, n * sizeof(T));
        }
    }
    template <typename U>
    friend bool operator==(const Allocator&, const Allocator<U>&) noexcept { return true; }
};

}  // namespace NatPy::rt::small_alloc
