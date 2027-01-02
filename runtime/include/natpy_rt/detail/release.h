// Bounded release on the --no-gc backend (docs/01-type-system/memory-model.md §4b): a release destroys at most
// kAtOnce objects and items; what is left of a larger structure waits, and the thread destroys it a part at a time as
// it goes on allocating and releasing. The functions are the `builtins` owner's (release_impl.h).
//
// What waits runs no Python code when it dies. That is what allows it to die inside an allocation, and it is required
// even at a later release: S5.8 (store-effects.md) has told the code around that release what it may run. So nothing
// is put off while the process holds an object whose destruction runs Python code, which the `owes_code` counts say.
#pragma once

#include <cstddef>
#include <cstdint>
#include <initializer_list>
#include <type_traits>
#include <unordered_map>
#include <utility>

#include "../export.h"
#include "small_alloc.h"

namespace NatPy::rt {
class object;
}

namespace NatPy::rt::release {

// Objects destroyed by one release. About 10 us: little enough to happen while holding a lock others want.
inline constexpr unsigned kAtOnce = 512;
// A container of no more items than this is destroyed like a plain C++ one: its items are not counted, but the objects
// they hold are, as part of the release of the object that holds the container.
inline constexpr size_t kFewItems = 16;
// How many items that do not die with their container cost as much as one object that does.
inline constexpr size_t kItemsPerUnit = 32;

// The items of a container, being released a few at a time.
struct Part {
    // Releases items until `budget` is used up; true once none is left and the Part itself is freed.
    bool (*some)(Part* self, unsigned& budget) noexcept;
};

// Releases `part`, which allocate_part() made.
NATPY_RT_API void release_part(Part* part) noexcept;
// Whether `n` items, costing `units` besides what dies with them, may all be released here and now: then a Scope of
// their release follows. Else the caller makes a Part of them.
NATPY_RT_API bool fits(size_t n, size_t units) noexcept;
// Runs `items(what)` as one release.
NATPY_RT_API void release_here(void (*items)(void* what) noexcept, void* what) noexcept;

// An object, or a suspended generator, whose destruction will run Python code: counted from when it exists until that
// code starts.
NATPY_RT_API void owes_code() noexcept;
NATPY_RT_API void pays_code() noexcept;
// Whether the calling thread is destroying what an earlier release left. Code found owed there is not run: it waits for
// gc.collect() or the end of the process, through owe().
NATPY_RT_API bool of_earlier() noexcept;
NATPY_RT_API void owe(Part* code) noexcept;
// A module declares a `@value_type` with a `__del__`, whose instances cannot be counted: nothing is put off any more.
NATPY_RT_API void value_finalizers() noexcept;

// Destroys a part of what the thread left; false once it has nothing waiting.
NATPY_RT_API bool some_of_rest() noexcept;
// The same, then of what other threads gave up; false once nothing waits for either.
NATPY_RT_API bool some() noexcept;
// Destroys all that waits in the process for no thread in particular, and runs the code owed.
NATPY_RT_API void everything() noexcept;

template <typename P, typename... A>
P* make_part(A&&... a) {
    static_assert(alignof(P) <= small_alloc::kGranule);
    return ::new (small_alloc::allocate(sizeof(P))) P{std::forward<A>(a)...};
}
template <typename P>
void free_part(P* p) noexcept {
    p->~P();
    small_alloc::deallocate(p, sizeof(P));
}

// Whether `C` can give up one item without running Python code: a hashed container finds the item's bucket, which
// MSVC's computes from the key again, and libstdc++'s where it takes the hash for cheap.
template <typename C>
constexpr bool gives_up_items() {
    if constexpr (requires { typename C::hasher; }) {
#if defined(_LIBCPP_VERSION)
        return true;
#else
        using K = typename C::key_type;
        bool cached = std::is_arithmetic_v<K>;
#if defined(__GLIBCXX__)
        cached = cached || !std::is_nothrow_invocable_v<const typename C::hasher&, const K&>;
#endif
        return cached;
#endif
    } else {
        return true;
    }
}

template <typename C>
struct ContainerPart : Part {
    C items;

    static bool release_some(Part* self, unsigned& budget) noexcept {
        auto* const p = static_cast<ContainerPart*>(self);
        while (!p->items.empty()) {
            if (budget == 0) return false;
            --budget;
            if constexpr (requires { typename C::hasher; }) {
                p->items.erase(p->items.begin());
            } else {
                for (size_t i = 0; i < kItemsPerUnit && !p->items.empty(); ++i) p->items.pop_back();
            }
        }
        free_part(p);
        return true;
    }
};

// Releases the items of `c`, which is about to be destroyed or assigned.
template <typename C>
void release_items(C& c) noexcept {
    constexpr bool hashed = requires { typename C::hasher; };
    const size_t n = c.size();
    if constexpr (gives_up_items<C>()) {
        if (!fits(n, hashed ? n : n / kItemsPerUnit)) {
            auto* const part = make_part<ContainerPart<C>>(Part{&ContainerPart<C>::release_some}, C());
            part->items.swap(c);
            release_part(part);
            return;
        }
    }
    release_here([](void* items) noexcept { static_cast<C*>(items)->clear(); }, &c);
}

// A standard container (`Base`) whose items are released as above, whatever makes it let go of them all.
template <typename Base>
struct Container : Base {
    using Base::Base;
    Container() = default;
    Container(const Container&) = default;
    Container(Container&&) = default;
    ~Container() {
        if (this->size() > kFewItems) release_items(static_cast<Base&>(*this));
    }
    Container& operator=(const Container& other) { return *this = Container(other); }
    Container& operator=(Container&& other) noexcept {
        Container old;
        old.swap(*this);
        this->swap(other);
        return *this;
    }
    Container& operator=(std::initializer_list<typename Base::value_type> items) { return *this = Container(items); }
    void clear() noexcept {
        if (this->size() > 1) release_items(static_cast<Base&>(*this));
        Base::clear();
    }
    using Base::erase;
    typename Base::iterator erase(typename Base::const_iterator first, typename Base::const_iterator last) {
        if (first != this->cbegin() || last != this->cend()) return Base::erase(first, last);
        clear();
        return this->end();
    }
};

}  // namespace NatPy::rt::release
