#pragma once

// The C++ library half of natpy_translate_foreign (docs/02-runtime-library/exceptions.md §7): which NatPy class a C++
// library exception becomes. It names no NatPy type; the `builtins` owner constructs the class it names.

#include <cstdint>
#include <optional>
#include <string>

namespace NatPy {
namespace rt {
namespace detail {

// The NatPy exception class CPython raises for an in-flight C++ exception.
enum class NatpyForeignClass : uint8_t {
    MemoryError,
    OSError,
    FileNotFoundError,
    FileExistsError,
    PermissionError,
    IsADirectoryError,
    NotADirectoryError,
    TimeoutError,
    IndexError,
    NullPointerException,
    OverflowError,
    ArithmeticError,
    ValueError,
    TypeError,
    RuntimeError,
    Unknown,
};

struct NatpyForeignError {
    NatpyForeignClass cls = NatpyForeignClass::Unknown;
    std::string message;                 // `what()`, or an OSError's strerror text
    std::optional<int64_t> error_number;  // an OSError's errno, from a POSIX error condition
    std::optional<std::string> filename;  // a filesystem error's first path, UTF-8
};

// Inside a `catch (...)` whose exception is not NatPy's own: what it is. Defined by foreign_impl.h, which the
// `builtins` owner includes.
NatpyForeignError natpy_classify_foreign();

}  // namespace detail
}  // namespace rt
}  // namespace NatPy
