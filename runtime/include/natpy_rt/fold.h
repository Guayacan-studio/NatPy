// What a fused `min`/`max`/`join` over a comprehension accumulates into (control-flow.md §4a): the loop feeds
// each element here instead of storing it in a list first. And the builtins that fold a `list`, with no iterator.
#pragma once

#include <algorithm>
#include <array>
#include <cstddef>
#include <initializer_list>
#include <optional>
#include <string>
#include <string_view>
#include <type_traits>
#include <utility>

#include "collections.h"
#include "dunder_concepts.h"
#include "exceptions.h"
#include "numeric.h"
#include "object.h"
#include "string.h"

namespace NatPy::rt {

// `max`/`min` keep the first of equal elements.
template <typename T>
void natpy_keep_max(std::optional<T>& best, T x) {
    if (!best.has_value() || *best < x) best.emplace(std::move(x));
}
template <typename T>
void natpy_keep_min(std::optional<T>& best, T x) {
    if (!best.has_value() || x < *best) best.emplace(std::move(x));
}
template <typename T>
T natpy_kept(std::optional<T>&& best, const char* empty_message) {
    if (!best.has_value()) natpy_throw_value_error(empty_message);
    return std::move(*best);
}

// `sep.join(...)` item by item; `S` is `str`. A single item is the result itself, as in CPython.
template <typename S>
class StrJoiner {
public:
    explicit StrJoiner(Ref<S> sep) noexcept : sep_(std::move(sep)) {}

    void add(const Ref<S>& item) {
        if (empty_) {
            empty_ = false;
            only_.emplace(item);
            return;
        }
        next();
        put(*item);
    }
    // An item given as the pieces of its text, never built as a `str` of its own.
    void add(std::initializer_list<std::string_view> pieces) {
        if (!empty_) next();
        empty_ = false;
        for (std::string_view piece : pieces) {
            out_ += piece;
            points_ += utf8_codepoint_count(piece);
        }
    }

    Ref<S> value() {
        if (only_.has_value()) return std::move(*only_);
        return natpy_make_ref<S>(StringStorage(std::move(out_), points_));
    }

private:
    void put(const S& text) {
        out_ += text.bytes();
        points_ += text.length();
    }
    void next() {
        if (only_.has_value()) {
            put(**only_);
            only_.reset();
        }
        put(*sep_);
    }

    Ref<S> sep_;
    std::optional<Ref<S>> only_;
    std::string out_;
    size_t points_ = 0;
    bool empty_ = true;
};

// --- `sum`, `min`, `max`, `any` and `all` of a `list` ---
//
// Numbers and strings are read where they lie, since nothing that folds them runs code of the program's. A `__lt__`,
// a `__bool__` or a key may change the list: its other items are read live, by index, as the list's iterator does.
// `given` is a `List`.

template <typename T>
inline constexpr bool natpy_folds_in_place_v = std::is_arithmetic_v<T> || std::is_same_v<T, Ref<builtins::str>>;

template <typename List, typename P>
typename List::natpy_item natpy_list_sum(P* given, typename List::natpy_item total) {
    const List& items = *natpy_unchecked_cast<List>(given);
    const auto at = items.natpy_cbegin();
    const size_t n = items.len();
    for (size_t i = 0; i < n; ++i) total = natpy_arith_add(total, at[i]);
    return total;
}

// `candidate` is to be kept instead of `best`, the first of its equals: it is greater (`Most`) or less.
template <bool Most, typename T>
bool natpy_better(const T& candidate, const T& best) {
    if constexpr (Most) return natpy_less(best, candidate);
    else return natpy_less(candidate, best);
}

// The greatest (`Most`) or least item of a list that has one.
template <bool Most, typename List, typename P>
typename List::natpy_item natpy_list_best(P* given) {
    using T = typename List::natpy_item;
    const List& items = *natpy_unchecked_cast<List>(given);
    if constexpr (std::is_arithmetic_v<T>) {
        const auto at = items.natpy_cbegin();
        const size_t n = items.len();
        T best = at[0];
        for (size_t i = 1; i < n; ++i) {
            const T item = at[i];
            if (natpy_better<Most>(item, best)) best = item;
        }
        return best;
    } else if constexpr (natpy_folds_in_place_v<T>) {
        const T* const at = &*items.natpy_cbegin();
        const T* best = at;
        for (const T* item = at + 1; item != at + items.len(); ++item) {
            if (natpy_better<Most>(*item, *best)) best = item;
        }
        return *best;
    } else {
        T best = items.natpy_item_at(0);
        for (size_t i = 1; i < items.len(); ++i) {
            T item = items.natpy_item_at(i);
            if (natpy_better<Most>(item, best)) best = std::move(item);
        }
        return best;
    }
}

// The same by what `key` gives for each item, called once for each, in order.
template <bool Most, typename List, typename U, typename P, typename Key>
typename List::natpy_item natpy_list_best_by(P* given, const Key& key) {
    using T = typename List::natpy_item;
    const List& items = *natpy_unchecked_cast<List>(given);
    T best = items.natpy_item_at(0);
    U best_key = key(best);
    for (size_t i = 1; i < items.len(); ++i) {
        T item = items.natpy_item_at(i);
        U item_key = key(item);
        if (natpy_better<Most>(item_key, best_key)) {
            best = std::move(item);
            best_key = std::move(item_key);
        }
    }
    return best;
}

// Whether the truth of some item is `Truth`.
template <bool Truth, typename List, typename P>
bool natpy_list_has(P* given) {
    using T = typename List::natpy_item;
    const List& items = *natpy_unchecked_cast<List>(given);
    if constexpr (natpy_folds_in_place_v<T>) {
        const auto at = items.natpy_cbegin();
        const size_t n = items.len();
        for (size_t i = 0; i < n; ++i) {
            const T& item = at[i];
            if (natpy_truthy(item) == Truth) return true;
        }
    } else {
        for (size_t i = 0; i < items.len(); ++i) {
            const T item = items.natpy_item_at(i);
            if (natpy_truthy(item) == Truth) return true;
        }
    }
    return false;
}

// The same of the items of a display, in an array that no code of the program's can reach.
template <typename T, size_t N>
T natpy_sum_of(const std::array<T, N>& items) {
    T total{};
    for (const T& item : items) total = natpy_arith_add(total, item);
    return total;
}
template <bool Most, typename T, size_t N>
T natpy_best_of(const std::array<T, N>& items) {
    const T* best = &items[0];
    for (size_t i = 1; i < N; ++i) {
        if (natpy_better<Most>(items[i], *best)) best = &items[i];
    }
    return *best;
}
template <bool Truth, typename T, size_t N>
bool natpy_one_is(const std::array<T, N>& items) {
    return std::any_of(items.begin(), items.end(), [](const T& item) { return natpy_truthy(item) == Truth; });
}

}  // namespace NatPy::rt
