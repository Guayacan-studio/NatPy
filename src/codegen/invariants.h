// invariants.h -- what an earlier stage settled for every program that reaches S6: read through `required`, whose one
// test turns a broken promise into an internal compiler error instead of wrong C++.
#pragma once

#include <optional>
#include <stdexcept>
#include <string>

namespace natpy::codegen {

[[noreturn]] inline void broken_invariant(const std::string& what) {
    throw std::logic_error("internal error: codegen has no " + what);
}

template <typename T> const T& required(const T* value, const std::string& what) {
    if (value == nullptr) broken_invariant(what);
    return *value;
}

template <typename T> const T& required(const std::optional<T>& value, const std::string& what) {
    return required(value.has_value() ? &*value : nullptr, what);
}

}  // namespace natpy::codegen
