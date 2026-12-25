// files.h -- the file, path and environment queries project mode, `--list-docs` and `--check-lock` share. Every one goes
// through extended_path: a bundle inside a uv cache can be deeper than a legacy Windows path allows.
#pragma once

#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <optional>
#include <sstream>
#include <string>
#include <system_error>

#include "../driver/long_path.h"

namespace natpy::project {

/// `path` in UTF-8, which JSON documents and messages carry.
inline std::string utf8(const std::filesystem::path& path) {
    const std::u8string text = path.u8string();
    return std::string(text.begin(), text.end());
}

inline bool path_exists(const std::filesystem::path& path) {
    std::error_code ec;
    return std::filesystem::exists(driver::extended_path(path), ec);
}

inline bool dir_exists(const std::filesystem::path& path) {
    std::error_code ec;
    return std::filesystem::is_directory(driver::extended_path(path), ec);
}

inline bool file_exists(const std::filesystem::path& path) {
    std::error_code ec;
    return std::filesystem::is_regular_file(driver::extended_path(path), ec);
}

/// The whole file, or nullopt when it cannot be opened.
inline std::optional<std::string> read_file(const std::filesystem::path& path) {
    std::ifstream in(driver::extended_path(path), std::ios::binary);
    if (!in) return std::nullopt;
    std::ostringstream text;
    text << in.rdbuf();
    return text.str();
}

/// The working directory; "." when it is gone.
inline std::string current_directory() {
    std::error_code ec;
    const std::filesystem::path cwd = std::filesystem::current_path(ec);
    return ec ? "." : cwd.string();
}

/// The value of an environment variable; "" when it is not set.
inline std::string env_text(const char* name) {
    const char* value = std::getenv(name);
    return value != nullptr ? value : "";
}

}  // namespace natpy::project
