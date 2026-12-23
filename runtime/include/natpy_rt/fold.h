// What a fused `sum`/`min`/`max`/`join` over a comprehension accumulates into (control-flow.md §4a): the loop feeds
// each element here instead of storing it in a list first.
#pragma once

#include <cmath>
#include <initializer_list>
#include <optional>
#include <string>
#include <string_view>
#include <utility>

#include "exceptions.h"
#include "object.h"
#include "string.h"

namespace NatPy::rt {

// A float sum compensated like CPython's (Neumaier, bltinmodule.c's cs_add/cs_to_double): `sum([0.1] * 10) == 1.0`.
class FloatSum {
public:
    explicit FloatSum(double start) noexcept : hi_(start) {}

    void add(double x) noexcept {
        NATPY_RT_ROUND_EACH_OP
        const double t = hi_ + x;
        lo_ += std::fabs(hi_) >= std::fabs(x) ? (hi_ - t) + x : (x - t) + hi_;
        hi_ = t;
    }
    // An infinite or NaN compensation would turn an overflowed sum into NaN, and a zero one -0.0 into 0.0.
    double value() const noexcept {
        NATPY_RT_ROUND_EACH_OP
        return lo_ != 0.0 && std::isfinite(lo_) ? hi_ + lo_ : hi_;
    }

private:
    double hi_;
    double lo_ = 0.0;
};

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

}  // namespace NatPy::rt
