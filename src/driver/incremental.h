// incremental.h -- the build state an incremental build reuses work from (pipeline.md §7).
//
// Every decision compares content hashes recorded when an artifact was built with the content hashes of its inputs
// now; no file time is ever read (AGENTS.md rule 11). The state lives in `<out_dir>/natpy-state/` next to the objects
// it describes, is written only after a successful build, and is discarded whole when its format or the build's
// config key differs.
#pragma once

#include <cstddef>
#include <filesystem>
#include <map>
#include <mutex>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

namespace natpy::driver::incremental {

constexpr int kStateFormatVersion = 2;

// A compiled translation unit: the key its compile was keyed by, the content hash of the object it produced and the
// files the compiler reported reading (its depfile), whose content the next key hashes again.
struct TuRecord {
    std::string key;
    std::string object_hash;
    std::vector<std::string> deps;
};

// A linked binary, library or archived bundle: the key of its inputs and the content hash of what was produced.
struct OutputRecord {
    std::string key;
    std::string output_hash;
};

// A project module whose front end (S4-S6) a later build may skip: the key of its inputs (its source and the
// interface content of every module it reaches through imports), its own interface content (`fp_own`, what its
// importers' keys hash), the content hashes of its emitted header, source and saved interface
// (`natpy-state/iface/<module>.ntpi`), and the functions whose address it takes (refcount elision's one input that
// crosses modules the other way).
struct ModuleRecord {
    std::string key;
    std::string fp_own;
    std::string header_hash;
    std::string source_hash;
    std::string ntpi_hash;
    std::vector<std::string> address_taken_methods;
    std::vector<std::string> address_taken_functions;
};

struct BuildState {
    std::string config_key;
    std::map<std::string, TuRecord> tus;          // by object path
    std::map<std::string, OutputRecord> outputs;  // by output path
    std::map<std::string, ModuleRecord> modules;  // by dotted module name
    std::vector<std::string> redefined_methods;   // sema/redefinitions.h: a front-end input that crosses modules both ways
    std::vector<std::string> files;               // every file and directory the build wrote, for --clean
};

// `<out_dir>/natpy-state/iface/<module>.ntpi`: a module's saved interface.
std::filesystem::path interface_path(const std::string& out_dir, const std::string& dotted_name);

// `<out_dir>/natpy-state`.
std::filesystem::path state_dir(const std::string& out_dir);

// The recorded state of `out_dir`, or an empty state carrying `config_key` when there is none, it cannot be read, or
// it was written by another format version or under another config key.
BuildState load_state(const std::string& out_dir, const std::string& config_key);

// The files the last recorded build of `out_dir` wrote, whatever config key it was built under (empty when there is no
// readable state of this format).
std::vector<std::string> recorded_files(const std::string& out_dir);

// Writes the state through a temporary file renamed over the old one. False when it could not be written.
bool save_state(const std::string& out_dir, const BuildState& state);

// The content hash of a file (32 hex characters), or nullopt when it is missing or unreadable.
std::optional<std::string> hash_file(const std::filesystem::path& path);

// The content hash of every regular file under `root`, names included, in sorted order; nullopt when `root` is not a
// directory.
std::optional<std::string> hash_tree(const std::filesystem::path& root);

// File content hashes computed at most once per build, shared by the parallel compile jobs.
class FileHashes {
public:
    std::optional<std::string> get(const std::string& path);
    void forget(const std::string& path);

private:
    std::mutex mutex_;
    std::map<std::string, std::optional<std::string>> hashes_;
};

// The dependency paths of a Make-syntax depfile (`-MD -MF`): every prerequisite of its rule, with `\ ` and `$$`
// unescaped and line continuations joined.
std::vector<std::string> parse_make_depfile(std::string_view text);

// The dependency paths of an MSVC `/sourceDependencies` JSON file: its `Data.Source` and `Data.Includes`.
std::vector<std::string> parse_msvc_source_dependencies(std::string_view text);

// The key of one compile or link: `parts` (command line, tool identity, ...) in order, then each input path with its
// content hash, or nullopt when one of the inputs cannot be read (the work must be redone).
std::optional<std::string> work_key(const std::vector<std::string>& parts, const std::vector<std::string>& inputs,
                                    FileHashes& hashes);

// The files a link command reads, for its key: every argument that names an existing regular file except `output` and
// the value of `-o`, and each library a `-l<name>`/`-l:<file>` (or MSVC bare `<name>.lib`) names, found in the command's own `-L`
// (`/LIBPATH:`) directories. A library found only on the linker's default search path is covered by the tool's identity.
std::vector<std::string> link_inputs(const std::vector<std::string>& argv, const std::string& output);

}  // namespace natpy::driver::incremental
