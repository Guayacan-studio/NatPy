// bundle_files.h -- the file operations bundle_writer.cpp and bundle_merge.cpp share: each throws when it fails, so a
// bundle is either written completely or its producer reports the one reason.
#pragma once

#include <filesystem>
#include <stdexcept>
#include <string>

#include "atomic_file.h"

namespace natpy::driver {

// Why a bundle cannot be written; caught where the work began.
struct BundleError : std::runtime_error {
    using std::runtime_error::runtime_error;
};

// A bundle under a deep workspace can pass the 260 characters legacy Windows paths stop at; copy_whole and
// write_atomically take care of that.
inline void place(const std::filesystem::path& from, const std::filesystem::path& to) {
    if (!copy_whole(from, to)) {
        throw BundleError("failed to place '" + from.string() + "' into the bundle as '" + to.string() + "'");
    }
}

inline void write(const std::filesystem::path& path, const std::string& text) {
    if (!write_atomically(path, text)) throw BundleError("failed to write '" + path.string() + "'");
}

inline void remove_tree(const std::filesystem::path& path) {
    std::error_code ec;
    std::filesystem::remove_all(extended_path(path), ec);
}

inline bool path_exists(const std::filesystem::path& path) {
    std::error_code ec;
    return std::filesystem::exists(extended_path(path), ec);
}

}  // namespace natpy::driver
