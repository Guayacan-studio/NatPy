#pragma once

// Path globbing shared by `pyproject.toml` (`sources`, `license-files`, file groups) and the driver (the files a
// file group selects): `*` and `?` inside one path segment, `**` as a whole segment for any number of directories.
// Header-only so the unit tests of either side use it without linking the other.

#include <algorithm>
#include <filesystem>
#include <string>
#include <string_view>
#include <system_error>
#include <vector>

#include "long_path.h"

namespace natpy::driver {

/// `lexically_normal` without the empty trailing element it leaves for "a/b/".
inline std::filesystem::path glob_normalized(const std::filesystem::path& path) {
    std::filesystem::path result = path.lexically_normal();
    if (!result.empty() && !result.has_filename() && result != result.root_path()) result = result.parent_path();
    return result;
}

inline bool glob_has_wildcard(std::string_view segment) { return segment.find_first_of("*?") != std::string_view::npos; }

/// `*` matches any run of characters (including none) and `?` exactly one; letters match case-sensitively on every
/// platform, so a pattern means the same on every host.
inline bool wildcard_match(std::string_view pattern, std::string_view name) {
    constexpr std::size_t npos = std::string_view::npos;
    std::size_t p = 0;
    std::size_t n = 0;
    std::size_t star = npos;
    std::size_t mark = 0;
    while (n < name.size()) {
        if (p < pattern.size() && pattern[p] == '*') {
            star = p++;
            mark = n;
        } else if (p < pattern.size() && (pattern[p] == '?' || pattern[p] == name[n])) {
            ++p;
            ++n;
        } else if (star != npos) {
            p = star + 1;
            n = ++mark;
        } else {
            return false;
        }
    }
    while (p < pattern.size() && pattern[p] == '*') ++p;
    return p == pattern.size();
}

namespace glob_detail {

namespace fs = std::filesystem;

// The entries of `dir` as paths below it, sorted; empty when it cannot be read.
inline std::vector<fs::path> list_directory(const fs::path& dir) {
    std::vector<fs::path> entries;
    std::error_code ec;  // an error ends the iteration
    for (fs::directory_iterator it(extended_path(dir), ec), end; it != end; it.increment(ec)) {
        entries.push_back(dir / it->path().filename());
    }
    std::sort(entries.begin(), entries.end());
    return entries;
}

inline bool is_file(const fs::path& path) {
    std::error_code ec;
    return fs::is_regular_file(extended_path(path), ec);
}

inline bool is_dir(const fs::path& path) {
    std::error_code ec;
    return fs::is_directory(extended_path(path), ec);
}

// A directory that is not a symbolic link: `**` never follows one, so a link cycle cannot loop the walk.
inline bool is_real_directory(const fs::path& path) {
    std::error_code ec;
    const fs::path extended = extended_path(path);
    return fs::is_directory(extended, ec) && !fs::is_symlink(extended, ec);
}

inline void collect_all_files(const fs::path& dir, std::vector<fs::path>& out) {
    for (const fs::path& entry : list_directory(dir)) {
        if (is_file(entry)) {
            out.push_back(entry);
        } else if (is_real_directory(entry)) {
            collect_all_files(entry, out);
        }
    }
}

inline void collect(const fs::path& dir, const std::vector<std::string>& segments, std::size_t index,
                    std::vector<fs::path>& out) {
    const std::string& segment = segments[index];
    const bool last = index + 1 == segments.size();
    if (segment == "**") {
        if (last) {
            collect_all_files(dir, out);
            return;
        }
        collect(dir, segments, index + 1, out);  // `**` also matches zero directories
        for (const fs::path& entry : list_directory(dir)) {
            if (is_real_directory(entry)) collect(entry, segments, index, out);
        }
        return;
    }
    if (!glob_has_wildcard(segment)) {
        const fs::path next = dir / segment;
        if (last) {
            if (is_file(next)) out.push_back(next);
        } else if (is_dir(next)) {
            collect(next, segments, index + 1, out);
        }
        return;
    }
    for (const fs::path& entry : list_directory(dir)) {
        if (!wildcard_match(segment, entry.filename().string())) continue;
        if (last) {
            if (is_file(entry)) out.push_back(entry);
        } else if (is_dir(entry)) {
            collect(entry, segments, index + 1, out);
        }
    }
}

}  // namespace glob_detail

/// The regular files `pattern` names, relative to `base` unless it is absolute: normalized, sorted by their
/// `/`-separated path and without duplicates. A pattern without wildcards names one file.
inline std::vector<std::filesystem::path> expand_glob(const std::filesystem::path& base, const std::string& pattern) {
    namespace fs = std::filesystem;
    const fs::path parsed(pattern);
    const fs::path start = parsed.has_root_path() ? parsed.root_path() : base;
    std::vector<std::string> segments;
    for (const fs::path& element : parsed.relative_path()) {
        const std::string text = element.string();
        if (!text.empty() && text != ".") segments.push_back(text);
    }
    std::vector<fs::path> found;
    if (!segments.empty()) glob_detail::collect(start, segments, 0, found);
    for (fs::path& path : found) path = glob_normalized(path);
    std::sort(found.begin(), found.end(),
              [](const fs::path& a, const fs::path& b) { return a.generic_string() < b.generic_string(); });
    found.erase(std::unique(found.begin(), found.end()), found.end());
    return found;
}

}  // namespace natpy::driver
