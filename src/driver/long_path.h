#pragma once

// Windows' legacy path APIs fail on paths of 260+ characters (a deep test/CI workspace on a network share, or a
// uv cache path holding a library bundle, reaches that); the extended-length prefix lifts the limit. Every natpy
// read or write of a file that can live that deep goes through `extended_path`. Identity on every other platform.

#include <filesystem>
#include <string>
#include <system_error>
#include <vector>

namespace natpy::driver {

// The empty path stays empty: made absolute it would name the working directory. Idempotent: a path that already carries the `\\?\` (or device `\\.\`) prefix is returned as it is. It must not reach
// `lexically_normal`, which libc++ answers with `C:x` for the drive-and-root of `\\?\C:\x` and so drops the separator
// right after the drive.
inline std::filesystem::path extended_path(const std::filesystem::path& p) {
#if defined(_WIN32)
    namespace fs = std::filesystem;
    const std::wstring& given = p.native();
    if (given.empty()) return p;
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

// The entries of a directory: none when it is missing, those read before an error `ec` reports otherwise.
inline std::vector<std::filesystem::directory_entry> directory_entries(const std::filesystem::path& dir, std::error_code& ec) {
    std::vector<std::filesystem::directory_entry> entries;
    for (std::filesystem::directory_iterator it(extended_path(dir), ec), end; !ec && it != end; it.increment(ec)) {
        entries.push_back(*it);
    }
    return entries;
}

// Whether something is there; the empty path names nothing.
inline bool path_exists(const std::filesystem::path& p) {
    std::error_code ec;
    return std::filesystem::exists(extended_path(p), ec);
}

}  // namespace natpy::driver
