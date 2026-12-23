#pragma once

// Which subclass of OSError an errno names (docs/02-runtime-library/exceptions.md §5). `std::errc` spells the values:
// every platform defines all of them, which it does not do for the `<cerrno>` macros.

#include <cstdint>
#include <system_error>

namespace NatPy {
namespace rt {

inline const char* natpy_os_error_class_name(int64_t error_number) noexcept {
    switch (static_cast<std::errc>(error_number)) {
        case std::errc::no_such_file_or_directory: return "FileNotFoundError";
        case std::errc::file_exists: return "FileExistsError";
        case std::errc::permission_denied:
        case std::errc::operation_not_permitted: return "PermissionError";
        case std::errc::is_a_directory: return "IsADirectoryError";
        case std::errc::not_a_directory: return "NotADirectoryError";
        case std::errc::timed_out: return "TimeoutError";
        default: return "OSError";
    }
}

}  // namespace rt
}  // namespace NatPy
