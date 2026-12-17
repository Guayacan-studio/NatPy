// compile_cache.h -- the compile cache several builds share (`--compile-cache`, pipeline.md §7b).
//
// A translation unit's object is stored under a key over its compile command, its compiler's identity, its source's
// content and the PCH it loads; with each object the store records the files the compile read (its depfile) and their
// content hashes, and a later compile with the same key reuses the object only when every one of those files still has
// the recorded content. Nothing is ever decided by file times (AGENTS.md rule 11).
//
// Paths are stored in a portable form, so that builds in other output directories, other checkouts, and against
// another version of a library bundle share entries: the build's output directory, the runtime's header directories
// and every library bundle it searches become named roots (`{out}`, `{rt}`, `{natpy_stdlib+o0.natpylib}`, ...: a
// bundle by its name and flavor, without its version or where it is installed). The content of every file is still
// compared, so a bundle of another version whose headers are the same serves the entry, and one whose headers differ
// does not. A build with debug information keeps its paths as they are: its objects record them.
//
// Writers never leave a partial file under a final name (each file is written to a temporary name and renamed), so
// any number of natpy processes may use one store at once; a lost update only costs a later miss.
#pragma once

#include <filesystem>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

namespace natpy::driver::compile_cache {

constexpr int kFormatVersion = 1;
// Variants kept per key, newest first: one per set of dependency contents a key was compiled against.
constexpr std::size_t kMaxVariants = 8;

// `text` with the version removed from every bundle directory name in it (`<name>-<version>+<flavor>.natpylib` ->
// `<name>+<flavor>.natpylib`, library-bundles.md §4a.1).
std::string strip_bundle_versions(std::string_view text);

// Maps the paths and arguments of one build to their portable form and back.
class PathMap {
public:
    // `roots`: (name, directory) pairs; a path under a directory becomes `{name}` and the rest of it, the first
    // matching root winning. `include_dirs`: the directories the build's compiles search, where its library bundles'
    // headers live; each bundle among them is a root ahead of `roots`. `portable` false: every path is kept as it is
    // (a build with debug information).
    PathMap(const std::vector<std::pair<std::string, std::string>>& roots, const std::vector<std::string>& include_dirs,
            bool portable);

    // The portable form of a path or of a command-line argument holding paths.
    std::string key(std::string_view text) const;

    // The path in this build of a portable path; nullopt when it names a root (a bundle) this build does not have.
    std::optional<std::string> local(std::string_view key_path) const;

private:
    bool portable_;
    std::vector<std::pair<std::string, std::string>> roots_;  // "{name}" -> directory, generic form
};

// A dependency of a compile: its portable path and its content hash.
struct Dep {
    std::string path;
    std::string hash;
};

// One object stored under a key, and the dependency contents it was compiled against.
struct Variant {
    std::string object_hash;
    std::vector<Dep> deps;
};

class Store {
public:
    explicit Store(std::filesystem::path root);

    // The variants recorded under `key`, newest first (none when the entry is missing or unreadable).
    std::vector<Variant> variants(const std::string& key) const;

    // Copies the stored object `object_hash` to `destination`; false when it is missing or its content is not the
    // recorded one.
    bool fetch_object(const std::string& object_hash, const std::filesystem::path& destination) const;

    // Stores `object` (whose content hash is `variant.object_hash`) and records `variant` first under `key`.
    void put(const std::string& key, const std::filesystem::path& object, const Variant& variant) const;

    // The directory holding the shared precompiled header of key `pch_key`.
    std::filesystem::path pch_dir(const std::string& pch_key) const;

private:
    std::filesystem::path root_;
};

// A name for a temporary file beside `final_path`, unique to this process and call.
std::filesystem::path temporary_beside(const std::filesystem::path& final_path);

// Writes `bytes` to `path` through a temporary file renamed over it; false when it could not be written.
bool write_atomically(const std::filesystem::path& path, std::string_view bytes);

}  // namespace natpy::driver::compile_cache
