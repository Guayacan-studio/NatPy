#pragma once

// Glue for `locale.py` (docs/05-stdlib/modules.md's `locale` row): the C library's `setlocale` and, on Windows, the
// user's default locale name -- declared by hand rather than through <windows.h>, whose macros (`min`, `max`, `small`,
// ...) would leak into every translation unit that includes this header.

#include <clocale>
#include <string>

#ifdef _WIN32
extern "C" __declspec(dllimport) int __stdcall GetUserDefaultLocaleName(wchar_t* buffer, int size);
#endif

namespace NatPy {
namespace rt {

// `setlocale(category, locale)` with the result as text; `ok` is false when the C library refuses the setting.
// A null `locale` only queries.
inline std::string natpy_rt_setlocale(int category, const std::string* locale, bool& ok) {
    const char* result = std::setlocale(category, locale == nullptr ? nullptr : locale->c_str());
    ok = result != nullptr;
    return ok ? std::string(result) : std::string();
}

// The user's default locale as an IETF-style tag ("en-US"), or "" where the platform has no such API here.
inline std::string natpy_rt_user_default_locale() {
#ifdef _WIN32
    wchar_t buffer[85];
    const int n = GetUserDefaultLocaleName(buffer, 85);
    std::string out;
    for (int i = 0; i + 1 < n; ++i) {
        const wchar_t c = buffer[i];
        out.push_back(c < 0x80 ? static_cast<char>(c) : '?');
    }
    return out;
#else
    return std::string();
#endif
}

}  // namespace rt
}  // namespace NatPy
