// atomic_file.h -- files that appear under their final name whole or not at all: each is written to a temporary name
// beside it and renamed over it, so any number of natpy processes may write one directory at once.
#pragma once

#include <atomic>
#include <cerrno>
#include <chrono>
#include <filesystem>
#include <fstream>
#include <functional>
#include <sstream>
#include <string>
#include <string_view>
#include <system_error>
#include <thread>

#include "long_path.h"

#if defined(_WIN32)
#include <process.h>
#else
#include <unistd.h>
#endif

namespace natpy::driver {

// A name for a temporary file beside `final_path`, unique to this process and call.
inline std::filesystem::path temporary_beside(const std::filesystem::path& final_path) {
    static std::atomic<unsigned long long> counter{0};
#if defined(_WIN32)
    const long long pid = _getpid();
#else
    const long long pid = static_cast<long long>(getpid());
#endif
    const std::size_t thread = std::hash<std::thread::id>{}(std::this_thread::get_id());
    std::filesystem::path temp = final_path;
    temp += "." + std::to_string(pid) + "-" + std::to_string(thread % 1000000) + "-" +
            std::to_string(counter.fetch_add(1)) + ".tmp";
    return temp;
}

// Renames `from` over `to`, which may exist. Windows refuses while anything holds either file open, as a virus scanner or
// an indexer does for a moment with one just written, so there a refused rename is tried again after a growing pause.
inline bool rename_over(const std::filesystem::path& from, const std::filesystem::path& to) {
#if defined(_WIN32)
    constexpr int kAttempts = 6;
#else
    constexpr int kAttempts = 1;
#endif
    std::error_code ec;
    for (int attempt = 1;; ++attempt) {
        std::filesystem::rename(extended_path(from), extended_path(to), ec);
        if (!ec || attempt == kAttempts) return !ec;
        std::this_thread::sleep_for(std::chrono::milliseconds(50 * attempt));
    }
}

// Creates `path` whole: `fill` writes the temporary file it is given, which is then renamed over `path`. False when
// `fill` or the rename fails, with nothing left behind and `errno` saying why.
template <typename Fill>
bool place_atomically(const std::filesystem::path& path, Fill fill) {
    std::error_code ec;
    std::filesystem::create_directories(extended_path(path.parent_path()), ec);
    const std::filesystem::path temp = temporary_beside(path);
    if (fill(temp) && rename_over(temp, path)) return true;
    const int why = errno;
    std::filesystem::remove(extended_path(temp), ec);
    errno = why;
    return false;
}

// Copies the bytes of a file over `to`; false when it could not be read or written.
inline bool copy_bytes(const std::filesystem::path& from, const std::filesystem::path& to) {
    std::error_code ec;
    return std::filesystem::copy_file(extended_path(from), extended_path(to),
                                      std::filesystem::copy_options::overwrite_existing, ec);
}

inline bool write_atomically(const std::filesystem::path& path, std::string_view bytes) {
    return place_atomically(path, [&](const std::filesystem::path& temp) {
        std::ofstream out(extended_path(temp), std::ios::binary | std::ios::trunc);
        out.write(bytes.data(), static_cast<std::streamsize>(bytes.size()));
        out.close();
        return out.good();
    });
}

// Gives `path` the content `text`, leaving a file that already has it untouched, its time included; false when it could
// not be written.
inline bool update_file(const std::filesystem::path& path, std::string_view text) {
    {
        std::ifstream in(extended_path(path), std::ios::binary);
        std::ostringstream current;
        current << in.rdbuf();
        if (in.is_open() && current.str() == text) return true;
    }  // closed before the rename: Windows replaces no file that is open
    return write_atomically(path, text);
}

// Replaces the directory `to` with a copy of `from`. A directory cannot be renamed over a non-empty one, so the old one
// is renamed aside first and `to` is missing between two renames; it is put back when the new one cannot take its place.
inline bool replace_tree(const std::filesystem::path& from, const std::filesystem::path& to) {
    const std::filesystem::path staged = temporary_beside(to);
    const std::filesystem::path retired = temporary_beside(to);
    std::error_code ec;
    std::filesystem::create_directories(extended_path(to.parent_path()), ec);
    std::filesystem::copy(extended_path(from), extended_path(staged), std::filesystem::copy_options::recursive, ec);
    std::error_code ignored;
    if (!ec) {
        std::filesystem::rename(extended_path(to), extended_path(retired), ignored);  // there may be none
        std::filesystem::rename(extended_path(staged), extended_path(to), ec);
        if (ec) std::filesystem::rename(extended_path(retired), extended_path(to), ignored);
    }
    std::filesystem::remove_all(extended_path(staged), ignored);
    if (!ec) std::filesystem::remove_all(extended_path(retired), ignored);  // else it may be the only copy left
    return !ec;
}

// Copies the file or directory `from` to `to`, whole or not at all.
inline bool copy_whole(const std::filesystem::path& from, const std::filesystem::path& to) {
    std::error_code ec;
    if (std::filesystem::is_directory(extended_path(from), ec)) return replace_tree(from, to);
    return place_atomically(to, [&](const std::filesystem::path& temp) { return copy_bytes(from, temp); });
}

}  // namespace natpy::driver
