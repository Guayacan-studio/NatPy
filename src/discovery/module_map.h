#pragma once

#include <cstdint>
#include <map>
#include <string>
#include <vector>

namespace natpy::discovery {

struct ModuleEntry {
    std::string dotted_name;   // e.g. "security.auth"
    std::string file_path;     // absolute filesystem path to the .py file
    std::string display_path;  // path relative to the matched source root (for
                                // diagnostics/#line -- stable across checkouts,
                                // unlike file_path); falls back to file_path
                                // when no source root matched
    uint64_t src_hash = 0;     // content hash of the file's bytes (see hash_file_contents)
};

// Deterministic 64-bit FNV-1a hash over raw bytes. Not cryptographic; chosen
// only for stability across runs/platforms until a real content-addressed
// cache (Phase 8) picks a final algorithm -- see pipeline.md §3's SrcHash.
uint64_t fnv1a_hash(const std::string& bytes);

// Reads the file at `path` and returns fnv1a_hash of its raw bytes. Throws
// std::runtime_error if the file cannot be read.
uint64_t hash_file_contents(const std::string& path);

// Given a dotted module name and a source root directory, returns the
// filesystem path the module maps to: "a.b.c" under root "src" -> "src/a/b/c.py".
std::string dotted_name_to_path(const std::string& dotted_name, const std::string& source_root);

// Given a .py file path and the source root it was found under, returns its
// dotted module name: "src/a/b/c.py" under root "src" -> "a.b.c", and a package's
// "src/a/b/__init__.py" -> "a.b". Returns an empty string if `file_path` is not actually under `source_root`.
std::string path_to_dotted_name(const std::string& file_path, const std::string& source_root);

// Discovers the full module set. `source_roots` are the -I directories.
// `explicit_inputs` are the positional CLI arguments: each may be a .py file
// path, a directory (walked recursively for all .py files under it, each
// becoming a module relative to whichever source_root contains it -- or
// relative to the directory itself if it is not under any source_root), or
// a dotted module name (resolved against source_roots). When several files
// have one dotted name, the earliest source root wins, then the earliest
// input outside every root; within one root a package wins over a module
// (docs/04-compiler-internals/cli.md §1). Returns a map keyed by dotted module name so lookups
// are simple; iteration order is therefore alphabetical by dotted name,
// which is fine since S3 computes the real build order later.
std::map<std::string, ModuleEntry> discover_modules(
    const std::vector<std::string>& source_roots,
    const std::vector<std::string>& explicit_inputs);

}  // namespace natpy::discovery

