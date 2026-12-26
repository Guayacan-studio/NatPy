// invariants.h -- what an earlier stage settled for every program that reaches S6: read through `required`, whose one
// test turns a broken promise into an internal compiler error instead of wrong C++. `what`, and the `name` it has,
// go into the message.
#pragma once

#include <optional>
#include <stdexcept>
#include <string>
#include <string_view>

namespace natpy::codegen {

[[noreturn]] inline void broken_invariant(std::string_view what, std::string_view name = {}) {
    throw std::logic_error("internal error: codegen has no " + std::string(what) + (name.empty() ? "" : " ") +
                           std::string(name));
}

template <typename T> const T& required(const T* value, std::string_view what, std::string_view name = {}) {
    if (value == nullptr) broken_invariant(what, name);
    return *value;
}

template <typename T>
const T& required(const std::optional<T>& value, std::string_view what, std::string_view name = {}) {
    return required(value.has_value() ? &*value : nullptr, what, name);
}

// The entry `at` found in a container that ends at `end`.
template <typename Iterator>
const auto& required_entry(Iterator at, Iterator end, std::string_view what, std::string_view name = {}) {
    return required(at != end ? &*at : nullptr, what, name);
}

// The value `map` holds for `key`.
template <typename Map, typename Key>
const auto& required_value(const Map& map, const Key& key, std::string_view what, std::string_view name = {}) {
    return required_entry(map.find(key), map.end(), what, name).second;
}

}  // namespace natpy::codegen
