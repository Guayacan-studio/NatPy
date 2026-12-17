#pragma once

#include <string>

#include "../export.h"

namespace NatPy {
namespace rt {

// Forward declarations for "raise a real NatPy exception" call sites that
// live in headers which must not include exceptions.h/object.h directly
[[noreturn]] void natpy_throw_index_error(const std::string& msg);
[[noreturn]] void natpy_throw_value_error(const std::string& msg);
[[noreturn]] void natpy_throw_type_error(const std::string& msg);
[[noreturn]] void natpy_throw_null_pointer_exception(const std::string& msg);

// Out-of-line `const char*` forms (the message is built inside the helper, not at the call site).
[[noreturn]] NATPY_RT_COLD_NOINLINE void natpy_throw_index_error(const char* msg);
[[noreturn]] NATPY_RT_COLD_NOINLINE void natpy_throw_value_error(const char* msg);
[[noreturn]] NATPY_RT_COLD_NOINLINE void natpy_throw_type_error(const char* msg);
[[noreturn]] NATPY_RT_COLD_NOINLINE void natpy_throw_null_pointer_exception(const char* msg);

} // namespace rt
} // namespace NatPy

