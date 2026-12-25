// compile_cache.cpp -- see compile_cache.h.
#include "compile_cache.h"

#include <algorithm>
#include <cctype>
#include <fstream>
#include <sstream>

#include "atomic_file.h"
#include "incremental.h"
#include "long_path.h"

namespace natpy::driver::compile_cache {

namespace fs = std::filesystem;

namespace {

constexpr std::string_view kBundleSuffix = ".natpylib";

// Whether two characters of a path are the same one on this platform.
bool same_path_char(char a, char b) {
#if defined(_WIN32)
    return std::tolower(static_cast<unsigned char>(a)) == std::tolower(static_cast<unsigned char>(b));
#else
    return a == b;
#endif
}

// Whether `text` is the path `dir`, or one inside it, from position `at` on.
bool names_path_in(std::string_view text, std::size_t at, std::string_view dir) {
    const std::size_t end = at + dir.size();
    return end <= text.size() && std::equal(dir.begin(), dir.end(), text.begin() + static_cast<std::ptrdiff_t>(at), same_path_char) &&
           (end == text.size() || text[end] == '/');
}

// Where the path in a command-line argument starts: after a flag that takes one attached, else at the beginning. A
// path anywhere else (`-DDIR=...`) is a value the object may hold.
std::size_t attached_path(std::string_view argument) {
    for (const std::string_view flag : {"-I", "-L", "-isystem", "/I", "/Fo", "/Fp", "/Fd"}) {
        if (argument.starts_with(flag)) return flag.size();
    }
    return 0;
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
    return text.str();
}

fs::path shard(const fs::path& dir, const std::string& name) {
    return dir / (name.size() >= 2 ? name.substr(0, 2) : std::string("__")) / name;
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
    const std::size_t attached = attached_path(out);
    for (const auto& [name, dir] : roots_) {
        for (const std::size_t at : {std::size_t{0}, attached}) {
            if (names_path_in(out, at, dir)) return out.replace(at, dir.size(), name);
        }
    }
    return out.find('=') == std::string::npos ? strip_bundle_versions(out) : out;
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
    std::getline(in, line);
    if (line != "natpy-compile-cache " + std::to_string(kFormatVersion)) return out;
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
    // A stored object whose bytes are not the ones its name records (a damaged store) is a miss, never an input.
    return place_atomically(destination, [&](const fs::path& temp) {
        return copy_bytes(stored, temp) && incremental::hash_file(temp) == object_hash;
    });
}

void Store::put(const std::string& key, const fs::path& object, const Variant& variant) const {
    const fs::path stored = shard(root_ / "obj", variant.object_hash);
    // A damaged object (fetch_object) is replaced here, where the compile it failed to serve ends; left in place, its
    // name would stay a miss forever.
    if (incremental::hash_file(stored) != variant.object_hash && !place_atomically(stored, [&](const fs::path& temp) { return copy_bytes(object, temp); })) return;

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

}  // namespace natpy::driver::compile_cache
