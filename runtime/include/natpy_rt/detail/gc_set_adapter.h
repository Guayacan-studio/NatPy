#pragma once

#include <utility>

#include "sgcl_external.h"

// set/frozenset backing for the default GC (SGCL) memory-model backend.
// SGCL ships vector/unordered_map/list container equivalents but no
// unordered_set (confirmed against the vendored third_party/sgcl source),
// so SetCollection<T> adapts sgcl::unordered_map<T, GcSetMarker, Hash, Equal>
// into a set: the mapped value is an unused marker, and GcSetIterator
// dereferences to the key only, so begin()/end() still yield T the same way
// std::unordered_set<T,...>'s iterators do in the --no-gc backend --
// matching the iteration contract range-based `for` and
// SetCollection::copy() rely on in collections.h.
namespace natpy_rt_detail {

struct GcSetMarker {};

template <typename MapIterator>
class GcSetIterator {
public:
    GcSetIterator() = default;
    explicit GcSetIterator(MapIterator it) noexcept : it_(it) {}

    const auto& operator*() const noexcept { return it_->first; }

    GcSetIterator& operator++() noexcept { ++it_; return *this; }

    friend bool operator==(const GcSetIterator& a, const GcSetIterator& b) noexcept {
        return a.it_ == b.it_;
    }
    friend bool operator!=(const GcSetIterator& a, const GcSetIterator& b) noexcept {
        return !(a == b);
    }

private:
    MapIterator it_;
};

} // namespace natpy_rt_detail

