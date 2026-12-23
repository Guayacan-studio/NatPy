// keyword.h -- the fields of a `<name>__KwOnly` bundle (docs/03-semantics/functions-and-calls.md §8a).
#pragma once

#include <optional>
#include <type_traits>
#include <utility>

namespace NatPy::rt {

// A keyword-only argument that has a default: the value the call gave, or nothing, and then the callee takes the default.
// A None the call gave is a value: only a default-constructed one is empty.
template <typename T>
class Keyword {
public:
    Keyword() = default;
    template <typename U>
        requires(std::is_convertible_v<U &&, T> && !std::is_same_v<std::remove_cvref_t<U>, Keyword>)
    Keyword(U&& value) : value_(std::in_place, std::forward<U>(value)) {}

    explicit operator bool() const noexcept { return value_.has_value(); }
    const T& operator*() const noexcept { return *value_; }

private:
    std::optional<T> value_;
};

}  // namespace NatPy::rt
