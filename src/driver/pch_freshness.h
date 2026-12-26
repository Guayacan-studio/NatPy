// pch_freshness.h -- when a precompiled header the driver built earlier can be used again (S7).
//
// Freshness is a question of content, never of mtime: a checkout, a copy between machines or a network share rewrites
// timestamps without changing a byte, and an edit can leave an older timestamp behind. The driver therefore records a
// fingerprint next to the PCH when it builds it -- a hash of everything the PCH's bytes depend on -- and reuses the PCH
// only while the fingerprint of the current inputs is the recorded one.
//
// The inputs are the PCH wrapper's text (compile-flag fingerprint, the `#include`), the compiler that builds it and the
// command line it is built with (every flag natpy adds itself), and the content of every file under the runtime
// (`natpy_rt/`) and SGCL (`sgcl/`) header trees, because the wrapper only includes the prelude (natpy_rt/natpy.h) and a
// PCH carries everything that prelude transitively reads. The natpy version is not an input: a natpy that builds the
// same PCH from the same inputs may reuse it, which is what lets a compile cache (pipeline.md §7b) outlive a release.
// This fingerprint is the only guard against a stale PCH. Clang's own check compares mtimes by default, which would
// refuse a PCH whose headers were only rewritten, so the driver builds the PCH without them (`-fno-pch-timestamp`,
// backend_build.cpp); Clang then compares sizes and does not notice an edit that keeps a header's size.
#pragma once

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <istream>
#include <iterator>
#include <string>
#include <string_view>
#include <system_error>
#include <utility>
#include <vector>

#include "long_path.h"

namespace natpy::driver {

// A 128-bit content hash: two multiply-xorshift lanes, eight bytes per step. It answers "did these bytes change", not
// "can anyone forge them", and it is fast enough to run on ~650 KB of headers at every invocation even in an unoptimized
// build (a SHA-256 took 0.8 s there). Each `field` is framed by its length, so ("ab", "c") and ("a", "bc") differ.
class ContentHash {
public:
    void field(std::string_view bytes) {
        word(bytes.size());
        words(bytes.data(), bytes.size());
    }

    // The same as `field` of the next `size` bytes of `in`, read in fixed-size chunks so that a file of any size (an
    // MSVC archive part reaches 1.5 GB) is hashed without holding it in memory; false when they cannot all be read.
    bool field_from(std::istream& in, std::uint64_t size) {
        word(size);
        constexpr std::size_t kChunk = std::size_t{1} << 20;  // a multiple of 8: words fall where `field` puts them
        std::string buffer(static_cast<std::size_t>(std::min<std::uint64_t>(size, kChunk)), '\0');
        for (std::uint64_t left = size; left > 0;) {
            const std::size_t n = static_cast<std::size_t>(std::min<std::uint64_t>(left, kChunk));
            if (!in.read(buffer.data(), static_cast<std::streamsize>(n))) return false;
            words(buffer.data(), n);
            left -= n;
        }
        return true;
    }

    // `field` of the whole content of a file; false when it cannot be read.
    bool field_file(const std::filesystem::path& path) {
        std::ifstream in(extended_path(path), std::ios::binary | std::ios::ate);
        const std::streamoff size = static_cast<std::streamoff>(in.tellg());  // -1 when the file did not open
        in.seekg(0);
        return size >= 0 && field_from(in, static_cast<std::uint64_t>(size));
    }

    // 32 lowercase hexadecimal characters.
    std::string hex() const {
        static const char digits[] = "0123456789abcdef";
        std::string out;
        for (const std::uint64_t lane : {finish(a_), finish(b_ ^ a_)}) {
            for (int shift = 60; shift >= 0; shift -= 4) out += digits[(lane >> shift) & 0xf];
        }
        return out;
    }

private:
    void words(const char* p, std::size_t left) {
        for (; left >= 8; p += 8, left -= 8) {
            std::uint64_t w;
            std::memcpy(&w, p, 8);
            word(w);
        }
        if (left > 0) {
            std::uint64_t w = 0;
            std::memcpy(&w, p, left);
            word(w);
        }
    }

    void word(std::uint64_t w) {
        a_ = (a_ ^ w) * 0x100000001b3ull;
        a_ ^= a_ >> 29;
        b_ = (b_ + w + 0x9e3779b97f4a7c15ull) * 0xff51afd7ed558ccdull;
        b_ ^= b_ >> 32;
    }
    static std::uint64_t finish(std::uint64_t h) {
        h ^= h >> 33;
        h *= 0xff51afd7ed558ccdull;
        h ^= h >> 33;
        h *= 0xc4ceb9fe1a85ec53ull;
        h ^= h >> 33;
        return h;
    }

    std::uint64_t a_ = 0xcbf29ce484222325ull;
    std::uint64_t b_ = 0x84222325cbf29ce4ull;
};

namespace pch_detail {

// Every regular file under `root`, as (path relative to `root` in generic form, absolute path), sorted by the relative
// path: directory iteration order is unspecified, and the fingerprint must not depend on it.
inline std::vector<std::pair<std::string, std::filesystem::path>> sorted_files(const std::filesystem::path& root) {
    std::vector<std::pair<std::string, std::filesystem::path>> files;
    std::error_code ec;  // an unreadable or absent directory is the end iterator
    std::filesystem::recursive_directory_iterator it(root, std::filesystem::directory_options::skip_permission_denied,
                                                     ec);
    const std::filesystem::recursive_directory_iterator end;
    for (; it != end; it.increment(ec)) {
        std::error_code entry_ec;
        if (!it->is_regular_file(entry_ec)) continue;
        files.emplace_back(it->path().lexically_relative(root).generic_string(), it->path());
    }
    std::sort(files.begin(), files.end());
    return files;
}

inline void append_tree(ContentHash& hash, const std::string& tag, const std::filesystem::path& root) {
    for (const auto& [relative, path] : sorted_files(root)) {
        hash.field(tag + "/" + relative);
        // An unreadable header cannot match any readable one, so it never aliases the content it hides.
        if (!hash.field_file(path)) hash.field("unreadable");
    }
}

}  // namespace pch_detail

// The fingerprint of a PCH: 32 lowercase hexadecimal characters hashing `wrapper_text`, `compiler`, `command` (the
// compile command with its file names replaced) and the name and content of every file under
// `<runtime_include_dir>/natpy_rt` and `<sgcl_include_dir>/sgcl` (either may be empty or absent, as the SGCL one is
// under --no-gc). Equal for equal content wherever the trees live.
inline std::string pch_fingerprint(const std::string& wrapper_text, const std::string& compiler,
                                   const std::string& runtime_include_dir, const std::string& sgcl_include_dir,
                                   const std::string& command = std::string()) {
    ContentHash hash;
    hash.field("wrapper");
    hash.field(wrapper_text);
    hash.field("compiler");
    hash.field(compiler);
    hash.field("command");
    hash.field(command);
    if (!runtime_include_dir.empty()) {
        pch_detail::append_tree(hash, "natpy_rt", std::filesystem::path(runtime_include_dir) / "natpy_rt");
    }
    if (!sgcl_include_dir.empty()) {
        pch_detail::append_tree(hash, "sgcl", std::filesystem::path(sgcl_include_dir) / "sgcl");
    }
    return hash.hex();
}

// Where the fingerprint a PCH was built with is recorded: next to the PCH.
inline std::filesystem::path pch_stamp_path(const std::filesystem::path& pch_path) {
    std::filesystem::path stamp = pch_path;
    stamp += ".fingerprint";
    return stamp;
}

// True when the PCH exists and was built with exactly this fingerprint. A missing or different record -- including the
// one an interrupted or failed build leaves behind, which is none -- means rebuild.
inline bool pch_is_fresh(const std::filesystem::path& pch_path, const std::string& fingerprint) {
    std::error_code ec;
    if (!std::filesystem::exists(pch_path, ec)) return false;
    std::ifstream stamp(pch_stamp_path(pch_path), std::ios::binary);
    std::string recorded;
    return std::getline(stamp, recorded) && recorded == fingerprint;
}

// Called after the PCH was built successfully.
inline void record_pch_fingerprint(const std::filesystem::path& pch_path, const std::string& fingerprint) {
    std::ofstream stamp(pch_stamp_path(pch_path), std::ios::binary | std::ios::trunc);
    stamp << fingerprint << "\n";
}

// Called before a rebuild and after a failed one: neither the PCH nor its record may outlive the inputs they describe,
// or a PCH that could not be rebuilt would still be handed to the compiler.
inline void discard_pch(const std::filesystem::path& pch_path) {
    std::error_code ec;
    std::filesystem::remove(pch_path, ec);
    std::filesystem::remove(pch_stamp_path(pch_path), ec);
}

}  // namespace natpy::driver
