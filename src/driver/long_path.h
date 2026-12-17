#pragma once

// Windows' legacy path APIs fail on paths of 260+ characters (a deep test/CI workspace on a network share, or a
// uv cache path holding a library bundle, reaches that); the extended-length prefix lifts the limit. Every natpy
// read or write of a file that can live that deep goes through `extended_path`. Identity on every other platform.

#include <filesystem>
#include <string>
#include <system_error>

namespace natpy::driver {

// Idempotent: a path that already carries the `\\?\` (or device `\\.\`) prefix is returned as it is. It must not reach
// `lexically_normal`, which libc++ answers with `C:x` for the drive-and-root of `\\?\C:\x` and so drops the separator
// right after the drive.
inline std::filesystem::path extended_path(const std::filesystem::path& p) {
#if defined(_WIN32)
    namespace fs = std::filesystem;
    const std::wstring& given = p.native();
    if (given.rfind(L"\\\\?\\", 0) == 0 || given.rfind(L"\\\\.\\", 0) == 0) return p;
    std::error_code ec;
    fs::path abs = fs::absolute(p, ec).lexically_normal();
    std::wstring w = abs.native();
    if (ec || w.size() < 150) return p;
    for (wchar_t& c : w) {
        if (c == L'/') c = L'\\';
    }
    if (w.rfind(L"\\\\", 0) == 0) return fs::path(L"\\\\?\\UNC\\" + w.substr(2));
    return fs::path(L"\\\\?\\" + w);
#else
    return p;
#endif
}

}  // namespace natpy::driver
