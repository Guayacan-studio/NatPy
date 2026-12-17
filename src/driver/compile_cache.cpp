// compile_cache.cpp -- see compile_cache.h.
#include "compile_cache.h"

#include <algorithm>
#include <atomic>
#include <cctype>
#include <fstream>
#include <functional>
#include <sstream>
#include <system_error>
#include <thread>

#include "incremental.h"
#include "long_path.h"

#if defined(_WIN32)
#include <process.h>
#else
#include <unistd.h>
#endif

namespace natpy::driver::compile_cache {

namespace fs = std::filesystem;

namespace {

constexpr std::string_view kBundleSuffix = ".natpylib";

#if defined(_WIN32)
constexpr bool kCaseInsensitivePaths = true;
#else
constexpr bool kCaseInsensitivePaths = false;
#endif

char fold(char c) {
    return kCaseInsensitivePaths ? static_cast<char>(std::tolower(static_cast<unsigned char>(c))) : c;
}

bool same_text(std::string_view a, std::string_view b) {
    if (a.size() != b.size()) return false;
    for (std::size_t i = 0; i < a.size(); ++i) {
        if (fold(a[i]) != fold(b[i])) return false;
    }
    return true;
}

// Where `needle` occurs in `hay` at or after `from` (compared as paths are on this platform), or npos.
std::size_t find_text(std::string_view hay, std::string_view needle, std::size_t from) {
    if (needle.empty() || hay.size() < needle.size()) return std::string_view::npos;
    for (std::size_t i = from; i + needle.size() <= hay.size(); ++i) {
        if (same_text(hay.substr(i, needle.size()), needle)) return i;
    }
    return std::string_view::npos;
}

// Backslashes become slashes on Windows, where both separate path components.
std::string generic(std::string_view text) {
    std::string out(text);
#if defined(_WIN32)
    std::replace(out.begin(), out.end(), '\\', '/');
#endif
    while (out.size() > 1 && out.back() == '/') out.pop_back();
    return out;
}

// The end of the first bundle directory name in `path` (just past `.natpylib`, at a separator or the end), or npos.
std::size_t bundle_root_end(std::string_view path) {
    for (std::size_t at = path.find(kBundleSuffix); at != std::string_view::npos;
         at = path.find(kBundleSuffix, at + 1)) {
        const std::size_t end = at + kBundleSuffix.size();
        if (end == path.size() || path[end] == '/') return end;
    }
    return std::string_view::npos;
}

std::optional<std::string> read_text(const fs::path& path) {
    std::ifstream in(extended_path(path), std::ios::binary);
    if (!in) return std::nullopt;
    std::ostringstream text;
    text << in.rdbuf();
    if (in.bad()) return std::nullopt;
    return text.str();
}

fs::path shard(const fs::path& dir, const std::string& name) {
    return dir / (name.size() >= 2 ? name.substr(0, 2) : std::string("__")) / name;
}

// Copies `from` to `to` through a temporary file renamed over `to`; false on any failure (and nothing left behind).
bool copy_atomically(const fs::path& from, const fs::path& to) {
    std::error_code ec;
    fs::create_directories(extended_path(to.parent_path()), ec);
    const fs::path temp = temporary_beside(to);
    fs::copy_file(extended_path(from), extended_path(temp), fs::copy_options::overwrite_existing, ec);
    if (!ec) fs::rename(extended_path(temp), extended_path(to), ec);
    if (ec) {
        std::error_code ignored;
        fs::remove(extended_path(temp), ignored);
        return false;
    }
    return true;
}

}  // namespace

std::string strip_bundle_versions(std::string_view text) {
    std::string out;
    std::size_t done = 0;
    for (std::size_t at = text.find(kBundleSuffix); at != std::string_view::npos;
         at = text.find(kBundleSuffix, at + kBundleSuffix.size())) {
        // The bundle directory name is the path segment ending here: `<name>-<version>+<flavor>`, split at its last
        // `+` and, before that, at its first `-` (a name is an identifier; a version may hold `-` and `+`). A named
        // root (`{name+flavor.natpylib}`) starts at its brace.
        std::size_t start = at;
        while (start > done && text[start - 1] != '/' && text[start - 1] != '\\' && text[start - 1] != '{') --start;
        const std::string_view segment = text.substr(start, at - start);
        const std::size_t plus = segment.rfind('+');
        const std::size_t dash = segment.find('-');
        if (plus == std::string_view::npos || dash == std::string_view::npos || dash > plus) continue;
        out.append(text.substr(done, start + dash - done));
        out.append(segment.substr(plus));
        done = at;
    }
    out.append(text.substr(done));
    return out;
}

PathMap::PathMap(const std::vector<std::pair<std::string, std::string>>& roots,
                 const std::vector<std::string>& include_dirs, bool portable)
    : portable_(portable) {
    if (!portable_) return;
    // A bundle's directory is named by its name and flavor alone, wherever it is installed; bundles come first, so a
    // bundle installed under another root is still named as a bundle.
    for (const std::string& dir : include_dirs) {
        const std::string local = generic(dir);
        const std::size_t end = bundle_root_end(local);
        if (end == std::string::npos) continue;
        const std::string root = local.substr(0, end);
        const std::size_t slash = root.rfind('/');
        const std::string name = strip_bundle_versions(slash == std::string::npos ? root : root.substr(slash + 1));
        roots_.emplace_back("{" + name + "}", root);
    }
    for (const auto& [name, dir] : roots) {
        if (!dir.empty()) roots_.emplace_back("{" + name + "}", generic(dir));
    }
}

std::string PathMap::key(std::string_view text) const {
    if (!portable_) return std::string(text);
    std::string out = generic(text);
    for (const auto& [name, dir] : roots_) {
        for (std::size_t at = find_text(out, dir, 0); at != std::string::npos;
             at = find_text(out, dir, at + 1)) {
            const std::size_t end = at + dir.size();
            if (end != out.size() && out[end] != '/') continue;
            out.replace(at, dir.size(), name);
        }
    }
    return strip_bundle_versions(out);
}

std::optional<std::string> PathMap::local(std::string_view key_path) const {
    if (!portable_) return std::string(key_path);
    for (const auto& [name, dir] : roots_) {
        if (key_path.rfind(name, 0) == 0) return dir + std::string(key_path.substr(name.size()));
    }
    // A root this build does not have, or a bundle path whose version was dropped: no file of this build.
    if (key_path.rfind('{', 0) == 0 || bundle_root_end(key_path) != std::string_view::npos) return std::nullopt;
    return std::string(key_path);
}

Store::Store(fs::path root) : root_(std::move(root) / ("v" + std::to_string(kFormatVersion))) {}

std::vector<Variant> Store::variants(const std::string& key) const {
    std::vector<Variant> out;
    const std::optional<std::string> text = read_text(shard(root_ / "tu", key));
    if (!text.has_value()) return out;
    std::istringstream in(*text);
    std::string line;
    if (!std::getline(in, line) || line != "natpy-compile-cache " + std::to_string(kFormatVersion)) return out;
    while (std::getline(in, line)) {
        std::istringstream head(line);
        std::string word;
        Variant variant;
        std::size_t count = 0;
        if (!(head >> word >> variant.object_hash >> count) || word != "variant") return {};
        for (std::size_t i = 0; i < count; ++i) {
            if (!std::getline(in, line)) return {};
            const std::size_t space = line.find(' ');
            if (space == std::string::npos) return {};
            variant.deps.push_back({line.substr(space + 1), line.substr(0, space)});
        }
        out.push_back(std::move(variant));
    }
    return out;
}

bool Store::fetch_object(const std::string& object_hash, const fs::path& destination) const {
    const fs::path stored = shard(root_ / "obj", object_hash);
    std::error_code ec;
    fs::create_directories(extended_path(destination.parent_path()), ec);
    const fs::path temp = temporary_beside(destination);
    fs::copy_file(extended_path(stored), extended_path(temp), fs::copy_options::overwrite_existing, ec);
    // A stored object whose bytes are not the ones its name records (a damaged store) is a miss, never an input.
    if (!ec && incremental::hash_file(temp) == object_hash) {
        fs::rename(extended_path(temp), extended_path(destination), ec);
        if (!ec) return true;
    }
    std::error_code ignored;
    fs::remove(extended_path(temp), ignored);
    return false;
}

void Store::put(const std::string& key, const fs::path& object, const Variant& variant) const {
    const fs::path stored = shard(root_ / "obj", variant.object_hash);
    std::error_code ec;
    if (!fs::exists(extended_path(stored), ec) && !copy_atomically(object, stored)) return;

    std::vector<Variant> all = variants(key);
    all.erase(std::remove_if(all.begin(), all.end(),
                             [&](const Variant& v) {
                                 // The same dependency contents give the same object: the newer record replaces it.
                                 return (v.deps.size() == variant.deps.size() &&
                                     std::equal(v.deps.begin(), v.deps.end(), variant.deps.begin(),
                                                [](const Dep& a, const Dep& b) {
                                                    return a.path == b.path && a.hash == b.hash;
                                                }));
                             }),
              all.end());
    all.insert(all.begin(), variant);
    if (all.size() > kMaxVariants) all.resize(kMaxVariants);

    std::string text = "natpy-compile-cache " + std::to_string(kFormatVersion) + "\n";
    for (const Variant& v : all) {
        text += "variant " + v.object_hash + " " + std::to_string(v.deps.size()) + "\n";
        for (const Dep& dep : v.deps) text += dep.hash + " " + dep.path + "\n";
    }
    write_atomically(shard(root_ / "tu", key), text);
}

fs::path Store::pch_dir(const std::string& pch_key) const { return root_ / "pch" / pch_key; }

fs::path temporary_beside(const fs::path& final_path) {
    static std::atomic<unsigned long long> counter{0};
#if defined(_WIN32)
    const long long pid = _getpid();
#else
    const long long pid = static_cast<long long>(getpid());
#endif
    const std::size_t thread = std::hash<std::thread::id>{}(std::this_thread::get_id());
    fs::path temp = final_path;
    temp += "." + std::to_string(pid) + "-" + std::to_string(thread % 1000000) + "-" +
            std::to_string(counter.fetch_add(1)) + ".tmp";
    return temp;
}

bool write_atomically(const fs::path& path, std::string_view bytes) {
    std::error_code ec;
    fs::create_directories(extended_path(path.parent_path()), ec);
    const fs::path temp = temporary_beside(path);
    {
        std::ofstream out(extended_path(temp), std::ios::binary | std::ios::trunc);
        out.write(bytes.data(), static_cast<std::streamsize>(bytes.size()));
        if (!out) {
            out.close();
            fs::remove(extended_path(temp), ec);
            return false;
        }
    }
    fs::rename(extended_path(temp), extended_path(path), ec);
    if (ec) {
        std::error_code ignored;
        fs::remove(extended_path(temp), ignored);
        return false;
    }
    return true;
}

}  // namespace natpy::driver::compile_cache
