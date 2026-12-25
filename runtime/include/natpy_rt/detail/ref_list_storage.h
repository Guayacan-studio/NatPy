// A list's storage of reference handles on the no-GC backend (collections.h's ListStorage): the vector work --
// growth, relocation, gaps -- is untyped and compiled once, by the runtime owner (detail/state_impl.h); per handle type
// only typed forwarding and a destroy thunk remain. std::vector<Ref<X>> instead compiled its whole machinery once per
// element type in every translation unit that touched a list of X.
#pragma once

#include <algorithm>
#include <cstddef>
#include <cstring>
#include <exception>
#include <initializer_list>
#include <iterator>
#include <memory>
#include <type_traits>
#include <utility>

#include "../export.h"
#include "../slicing.h"

namespace NatPy::rt::ref_list_detail {

// Pointer-sized handle slots, relocated bytewise: a handle is one pointer and nothing points at a handle in a list.
class RefSlotVector {
public:
    using Destroy = void (*)(void* first, size_t n) noexcept;

    explicit RefSlotVector(Destroy destroy) noexcept : destroy_(destroy) {}
    RefSlotVector(const RefSlotVector&) = delete;
    RefSlotVector& operator=(const RefSlotVector&) = delete;
    ~RefSlotVector() { release(); }

    void** slots() const noexcept { return slots_; }
    size_t size() const noexcept { return size_; }
    size_t capacity() const noexcept { return capacity_; }

    // Room for `n` more slots at `pos` (later slots move up); returns the first, unconstructed.
    NATPY_RT_API void* open_gap(size_t pos, size_t n);
    // Destroys slots [pos, pos + n) and closes the gap.
    NATPY_RT_API void close_gap(size_t pos, size_t n) noexcept;
    NATPY_RT_API void reserve(size_t n);
    void clear() noexcept { close_gap(0, size_); }
    // Takes `other`'s slots, releasing this one's.
    NATPY_RT_API void steal(RefSlotVector& other) noexcept;
    NATPY_RT_API void shrink_to_fit();

private:
    // Destroys every slot and frees the buffer.
    NATPY_RT_API void release() noexcept;

    void** slots_ = nullptr;
    size_t size_ = 0;
    size_t capacity_ = 0;
    Destroy destroy_;
};

}  // namespace NatPy::rt::ref_list_detail

namespace NatPy::rt {

// The ListStorage of a `Ref<X>` or `NullableRef<X>` element: std::vector's interface over RefSlotVector.
template <typename R>
class RefListStorage {
    static_assert(sizeof(R) == sizeof(void*) && std::is_standard_layout_v<R>, "a handle is one pointer");

    static void destroy_slots(void* first, size_t n) noexcept {
        R* const r = static_cast<R*>(first);
        while (n != 0) {  // from the end, as CPython does
            // A run of one object (`[x] * n`) gives up its references in one update, all but the last.
            size_t run = 1;
            while (run < n && r[n - run - 1].operator->() == r[n - 1].operator->()) ++run;
            if (run > 1) natpy_release_repeats(r[n - 1], run - 1);
            std::destroy_at(r + n - 1);
            n -= run;
        }
    }

    R* at_slot(size_t i) const noexcept { return reinterpret_cast<R*>(v_.slots() + i); }
    size_t index_of(const R* p) const noexcept { return static_cast<size_t>(p - begin()); }

    ref_list_detail::RefSlotVector v_{&destroy_slots};

public:
    using value_type = R;
    using size_type = size_t;
    using difference_type = std::ptrdiff_t;
    using reference = R&;
    using const_reference = const R&;
    using pointer = R*;
    using const_pointer = const R*;
    using iterator = R*;
    using const_iterator = const R*;
    using reverse_iterator = std::reverse_iterator<iterator>;
    using const_reverse_iterator = std::reverse_iterator<const_iterator>;

    RefListStorage() noexcept = default;
    RefListStorage(std::initializer_list<R> init) { insert(end(), init.begin(), init.end()); }
    template <typename It, typename = typename std::iterator_traits<It>::iterator_category>
    RefListStorage(It first, It last) {
        insert(end(), first, last);
    }
    RefListStorage(size_t n, const R& value) { insert(end(), n, value); }
    RefListStorage(const RefListStorage& other) { insert(end(), other.begin(), other.end()); }
    RefListStorage(RefListStorage&& other) noexcept { v_.steal(other.v_); }
    RefListStorage& operator=(const RefListStorage& other) {
        if (this != &other) assign(other.begin(), other.end());
        return *this;
    }
    RefListStorage& operator=(RefListStorage&& other) noexcept {
        if (this != &other) {
            clear();
            v_.steal(other.v_);
        }
        return *this;
    }
    RefListStorage& operator=(std::initializer_list<R> init) {
        assign(init.begin(), init.end());
        return *this;
    }

    size_t size() const noexcept { return v_.size(); }
    size_t capacity() const noexcept { return v_.capacity(); }
    bool empty() const noexcept { return v_.size() == 0; }
    R* data() noexcept { return at_slot(0); }
    const R* data() const noexcept { return at_slot(0); }

    iterator begin() noexcept { return at_slot(0); }
    iterator end() noexcept { return at_slot(v_.size()); }
    const_iterator begin() const noexcept { return at_slot(0); }
    const_iterator end() const noexcept { return at_slot(v_.size()); }
    const_iterator cbegin() const noexcept { return begin(); }
    const_iterator cend() const noexcept { return end(); }
    reverse_iterator rbegin() noexcept { return reverse_iterator(end()); }
    reverse_iterator rend() noexcept { return reverse_iterator(begin()); }
    const_reverse_iterator rbegin() const noexcept { return const_reverse_iterator(end()); }
    const_reverse_iterator rend() const noexcept { return const_reverse_iterator(begin()); }

    R& operator[](size_t i) noexcept { return *at_slot(i); }
    const R& operator[](size_t i) const noexcept { return *at_slot(i); }
    R& front() noexcept { return *begin(); }
    const R& front() const noexcept { return *begin(); }
    R& back() noexcept { return *(end() - 1); }
    const R& back() const noexcept { return *(end() - 1); }

    void reserve(size_t n) { v_.reserve(n); }
    void shrink_to_fit() { v_.shrink_to_fit(); }
    void clear() noexcept { v_.clear(); }

    void push_back(const R& value) { emplace_back(value); }
    void push_back(R&& value) { emplace_back(std::move(value)); }
    template <typename... A>
    R& emplace_back(A&&... a) {
        // Built first: `a` may name an element the growth below relocates.
        R tmp(std::forward<A>(a)...);
        return *::new (v_.open_gap(v_.size(), 1)) R(std::move(tmp));
    }
    void pop_back() noexcept { v_.close_gap(v_.size() - 1, 1); }

    iterator insert(const_iterator pos, const R& value) { return emplace(pos, value); }
    iterator insert(const_iterator pos, R&& value) { return emplace(pos, std::move(value)); }
    template <typename... A>
    iterator emplace(const_iterator pos, A&&... a) {
        const size_t i = index_of(pos);
        R tmp(std::forward<A>(a)...);
        ::new (v_.open_gap(i, 1)) R(std::move(tmp));
        return at_slot(i);
    }
    iterator insert(const_iterator pos, size_t n, const R& value) {
        const size_t i = index_of(pos);
        R tmp(value);
        R* gap = static_cast<R*>(v_.open_gap(i, n));
        for (size_t k = 0; k < n; ++k) ::new (gap + k) R(tmp);
        return at_slot(i);
    }
    template <typename It, typename = typename std::iterator_traits<It>::iterator_category>
    iterator insert(const_iterator pos, It first, It last) {
        const size_t i = index_of(pos);
        if constexpr (std::is_base_of_v<std::forward_iterator_tag,
                                        typename std::iterator_traits<It>::iterator_category>) {
            // Copied out first: the range may be this storage's own, which the gap moves.
            RefListStorage copy;
            copy.reserve(static_cast<size_t>(std::distance(first, last)));
            for (; first != last; ++first) copy.emplace_back(*first);
            R* gap = static_cast<R*>(v_.open_gap(i, copy.size()));
            for (size_t k = 0; k < copy.size(); ++k) ::new (gap + k) R(std::move(copy[k]));
        } else {
            size_t at = i;
            for (; first != last; ++first) emplace(begin() + at++, *first);
        }
        return at_slot(i);
    }
    iterator insert(const_iterator pos, std::initializer_list<R> init) {
        return insert(pos, init.begin(), init.end());
    }

    // Appends the slots of `src` (which may be this storage) `times` times, bytewise: the caller has already taken
    // the references they hold (natpy_append_repeated, collections.h).
    void append_repeated_slots(const RefListStorage& src, size_t times) {
        const size_t k = src.size();
        const size_t added = k * times;
        v_.reserve(size() + added);
        void** to = static_cast<void**>(v_.open_gap(size(), added));
        std::memcpy(to, src.v_.slots(), k * sizeof(void*));
        natpy_fill_repeated(to, k, added);
    }
    // The same for one handle, `times` times.
    void append_repeated_slot(const R& item, size_t times) {
        v_.reserve(size() + times);
        void** to = static_cast<void**>(v_.open_gap(size(), times));
        void* slot;
        std::memcpy(&slot, static_cast<const void*>(&item), sizeof(slot));
        std::fill_n(to, times, slot);
    }

    iterator erase(const_iterator pos) noexcept { return erase(pos, pos + 1); }
    iterator erase(const_iterator first, const_iterator last) noexcept {
        const size_t i = index_of(first);
        v_.close_gap(i, static_cast<size_t>(last - first));
        return at_slot(i);
    }

    template <typename It, typename = typename std::iterator_traits<It>::iterator_category>
    void assign(It first, It last) {
        RefListStorage fresh(first, last);
        *this = std::move(fresh);
    }
    void assign(size_t n, const R& value) {
        RefListStorage fresh(n, value);
        *this = std::move(fresh);
    }

    // Growing needs a default handle: a NullableRef's None. A list of Refs only ever shrinks this way (std::vector's
    // resize would not compile for it at all).
    void resize(size_t n) {
        if (n <= size()) {
            v_.close_gap(n, size() - n);
            return;
        }
        if constexpr (std::is_default_constructible_v<R>) {
            const size_t added = n - size();
            R* gap = static_cast<R*>(v_.open_gap(size(), added));
            for (size_t k = 0; k < added; ++k) ::new (gap + k) R();
        } else {
            std::terminate();
        }
    }
    void resize(size_t n, const R& value) {
        if (n <= size()) {
            v_.close_gap(n, size() - n);
        } else {
            insert(end(), n - size(), value);
        }
    }

    void swap(RefListStorage& other) noexcept {
        RefListStorage tmp(std::move(other));
        other = std::move(*this);
        *this = std::move(tmp);
    }

    friend bool operator==(const RefListStorage& a, const RefListStorage& b) {
        return std::equal(a.begin(), a.end(), b.begin(), b.end());
    }
};

}  // namespace NatPy::rt
