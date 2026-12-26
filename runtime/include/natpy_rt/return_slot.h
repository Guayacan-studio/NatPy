#pragma once

// Holds a `return` value across the inline `finally` block it leaves through
// (docs/02-runtime-library/exceptions.md): the value is copied in before the finally runs and
// taken out by the jump dispatch after it.

#include <optional>
#include <utility>

namespace NatPy::rt {

template <typename T>
class ReturnSlot {
public:
    template <typename U>
    void emplace(U&& value) {
        value_.emplace(std::forward<U>(value));
    }
    T take() { return std::move(*value_); }

private:
    std::optional<T> value_;
};

template <>
class ReturnSlot<void> {
public:
    template <typename... None>
    void emplace(None&&...) {}
    void take() {}
};

}  // namespace NatPy::rt
