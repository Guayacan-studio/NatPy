#include "writer.h"

#include <filesystem>
#include <fstream>
#include <optional>
#include <sstream>
#include <stdexcept>
#include <string>

namespace natpy::codegen {

namespace fs = std::filesystem;

namespace {

// Reads the whole file at `path` as bytes. Returns std::nullopt if the file
// does not exist or cannot be opened (any other failure -- permissions,
// etc. -- also degrades to "treat as absent", which just means we'll write
// through, the safe default).
std::optional<std::string> read_existing(const std::string& path) {
    std::ifstream in(path, std::ios::binary);
    if (!in.is_open()) return std::nullopt;
    std::ostringstream buffer;
    buffer << in.rdbuf();
    return buffer.str();
}

}  // namespace

bool write_if_changed(const std::string& path, const std::string& content) {
    std::optional<std::string> existing = read_existing(path);
    if (existing.has_value() && *existing == content) {
        return false;  // byte-identical: leave mtime untouched (pipeline.md S6a)
    }

    fs::path fs_path(path);
    if (fs_path.has_parent_path()) {
        std::error_code ec;
        fs::create_directories(fs_path.parent_path(), ec);
        if (ec) {
            throw std::runtime_error("natpy: failed to create output directory '" +
                                      fs_path.parent_path().string() + "': " + ec.message());
        }
    }

    // Create-temp + atomic rename would be the fully concurrency-safe move
    // (pipeline.md §7's cache-store convention), but S6's output tree isn't
    // a shared content-addressed cache yet -- a direct write is sufficient
    // for a single compiler invocation.
    std::ofstream out(path, std::ios::binary | std::ios::trunc);
    if (!out.is_open()) {
        throw std::runtime_error("natpy: failed to write '" + path + "'");
    }
    out << content;
    if (!out.good()) {
        throw std::runtime_error("natpy: failed while writing '" + path + "'");
    }
    return true;
}

}  // namespace natpy::codegen
