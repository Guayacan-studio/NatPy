// install_layout.cpp -- see install_layout.h.
#include "install_layout.h"

#include <algorithm>
#include <cctype>
#include <cstdlib>
#include <filesystem>
#include <thread>

#include "atomic_file.h"

namespace natpy::driver {

namespace fs = std::filesystem;

namespace {

bool path_exists(const fs::path& path) {
    std::error_code ec;
    return fs::exists(path, ec);
}

// The value of a variable, empty when it is unset too: an empty path variable means "not set" everywhere here.
std::string env_text(const EnvLookup& env, const char* name) { return env(name).value_or(""); }

// `<dir of the executable>/<relative>`, absolute, with its `.` and `..` elements resolved lexically and not left to the
// file system: the Win32 API takes `..` literally in an extended-length path, so `<dir>\..\lib` would name a directory
// that does not exist.
fs::path beside_executable(const std::string& executable_path, const char* relative) {
    std::error_code ec;
    return (fs::absolute(fs::path(executable_path), ec).parent_path() / relative).lexically_normal();
}

// The first of `dirs` that holds `marker`, or empty.
std::string first_holding(const std::vector<fs::path>& dirs, const fs::path& marker) {
    for (const fs::path& dir : dirs) {
        if (path_exists(dir / marker)) return dir.string();
    }
    return {};
}

// The include directory of one part of the runtime: `<prefix>/include` of an install, else `<tree>/<source_dir>` where
// the executable sits in `<tree>`, up to two levels below it, or four (SCons: build/scons/<key>/bin), else a checkout
// that is the working directory or its parent.
std::string find_include_dir(const std::string& executable_path, const std::string& install_prefix,
                             const std::string& source_dir, const fs::path& marker) {
    std::vector<fs::path> dirs;
    if (!install_prefix.empty()) dirs.push_back(fs::path(install_prefix) / "include");
    for (const char* up : {".", "..", "../..", "../../../.."}) {
        dirs.push_back(beside_executable(executable_path, up) / source_dir);
    }
    dirs.push_back(source_dir);
    dirs.push_back(fs::path("..") / source_dir);
    return first_holding(dirs, marker);
}

// A Python virtual environment keeps its `pyvenv.cfg` at the root. natpy installed by `uv` lives in one, with the
// environment's `include/`, `lib/` and `site-packages` around it (project-layout.md §4a).
bool is_venv_prefix(const std::string& prefix) { return path_exists(fs::path(prefix) / "pyvenv.cfg"); }

// Copies the file or directory `src` to `dst`, creating directories with default, writable permissions: only the content
// of files comes from the source, which may be installed read-only. An earlier, incomplete copy is replaced.
bool copy_writable(const fs::path& src, const fs::path& dst) {
    std::error_code ec;
    if (!fs::is_directory(src, ec)) {
        return place_atomically(dst, [&](const fs::path& temp) { return copy_bytes(src, temp); });
    }
    for (const fs::directory_entry& entry : fs::directory_iterator(src, ec)) {
        if (!copy_writable(entry.path(), dst / entry.path().filename())) return false;
    }
    return !ec;
}

}  // namespace

std::string find_install_prefix(const std::string& executable_path, const EnvLookup& env) {
    std::vector<fs::path> prefixes;
    for (const char* name : {"NATPY_PREFIX", "NATPY_INSTALL_PREFIX"}) {
        const std::string prefix = env_text(env, name);
        std::error_code ec;
        if (!prefix.empty()) prefixes.push_back(fs::absolute(prefix, ec));
    }
    // `../Resources`: a macOS app keeps natpy in Contents/MacOS and everything else in Contents/Resources.
    for (const char* up : {".", "..", "../..", "../Resources"}) prefixes.push_back(beside_executable(executable_path, up));
    return first_holding(prefixes, fs::path("include") / "natpy_rt" / "object.h");
}

std::string user_cache_dir(const EnvLookup& env) {
    const std::string override_dir = env_text(env, "NATPY_CACHE_DIR");
    if (!override_dir.empty()) return override_dir;
    // Each variable with the path natpy's cache has under it.
#if defined(__APPLE__)
    const std::vector<std::pair<const char*, const char*>> bases = {{"HOME", "Library/Caches/co.skivent.natpy"}};
#elif defined(_WIN32)
    const std::vector<std::pair<const char*, const char*>> bases = {
        {"LOCALAPPDATA", "Skivent/NatPy/Cache"},
        {"USERPROFILE", "AppData/Local/Skivent/NatPy/Cache"},
        {"APPDATA", "Skivent/NatPy/Cache"}};
#else
    const std::vector<std::pair<const char*, const char*>> bases = {{"XDG_CACHE_HOME", "co.skivent.natpy"},
                                                                    {"HOME", ".cache/co.skivent.natpy"}};
#endif
    for (const auto& [variable, below] : bases) {
        const std::string base = env_text(env, variable);
        if (!base.empty()) return (fs::path(base) / below).make_preferred().string();
    }
    return {};
}

std::string home_prefix(const std::string& install_prefix, const std::string& natpy_version,
                        const std::string& cache_root) {
    if (install_prefix.empty() || cache_root.empty() || is_venv_prefix(install_prefix)) return install_prefix;
    std::string version = natpy_version.empty() ? "dev" : natpy_version;
    std::replace_if(
        version.begin(), version.end(),
        [](char c) { return std::isalnum(static_cast<unsigned char>(c)) == 0 && c != '-'; }, '_');

    const fs::path target = fs::path(cache_root) / "stdlib" / version;
    const fs::path marker = target / ".complete";
    if (path_exists(marker)) return target.string();
    // Any other prefix may be shared with other software, so only natpy's own subtrees are copied.
    for (const char* owned : {"include/natpy_rt", "include/sgcl", "include/miniz.h", "lib/natpy/stdlib", "share/natpy"}) {
        const fs::path source = fs::path(install_prefix) / owned;
        if (path_exists(source) && !copy_writable(source, target / owned)) return install_prefix;
    }
    return write_atomically(marker, "") ? target.string() : install_prefix;
}

std::string resolve_install_prefix(const std::string& executable_path, const std::string& natpy_version) {
    return home_prefix(find_install_prefix(executable_path, process_environment), natpy_version,
                       user_cache_dir(process_environment));
}

std::vector<std::string> RuntimeIncludeDirs::list() const {
    std::vector<std::string> dirs;
    for (const std::string& dir : {runtime, sgcl, miniz}) {
        if (!dir.empty()) dirs.push_back(dir);
    }
    return dirs;
}

RuntimeIncludeDirs find_runtime_include_dirs(const std::string& executable_path, const std::string& install_prefix) {
    const auto find = [&](const char* source_dir, const fs::path& marker) {
        return find_include_dir(executable_path, install_prefix, source_dir, marker);
    };
    return {find("runtime/include", fs::path("natpy_rt") / "object.h"),
            find("third_party/sgcl", fs::path("sgcl") / "sgcl.h"), find("third_party/miniz", "miniz.h")};
}

std::string missing_runtime_headers(const RuntimeIncludeDirs& dirs, bool no_gc) {
    if (dirs.runtime.empty()) {
        return "NatPy runtime headers not found (looked for runtime/include/natpy_rt/object.h)";
    }
    if (dirs.sgcl.empty() && !no_gc) {
        return "SGCL headers not found (looked for third_party/sgcl/sgcl/sgcl.h); "
               "pass --no-gc to build without the default garbage collector";
    }
    return {};
}

StdlibLocations stdlib_locations(const std::string& executable_path, const std::string& install_prefix,
                                 const std::string& target) {
    StdlibLocations found;
    const fs::path bundles = fs::path("lib") / "natpy";
    std::vector<fs::path> fixed;
    if (!install_prefix.empty()) {
        if (is_venv_prefix(install_prefix)) {
            found.venv_dir = (fs::path(install_prefix) / bundles / "bundles" / target).string();
            found.candidates.push_back(found.venv_dir);
        }
        fixed.push_back(fs::path(install_prefix) / bundles / "stdlib");
    }
    fixed.push_back(beside_executable(executable_path, "lib/natpy/stdlib"));
    fixed.push_back(beside_executable(executable_path, "../lib/natpy/stdlib"));
    fixed.push_back(beside_executable(executable_path, "../stdlib/bundles"));  // a build tree: beside bin/
    for (const fs::path& dir : fixed) found.candidates.push_back(dir.string());
    found.fixed_dir = first_holding(fixed, "");
    return found;
}

std::string find_ast_dump_script(const std::string& executable_path) {
    const fs::path script = fs::path("share") / "natpy" / "tools" / "natpy_ast_dump.py";
    const std::string root =
        first_holding({beside_executable(executable_path, "."), beside_executable(executable_path, "..")}, script);
    return root.empty() ? std::string("tools/natpy_ast_dump.py") : (fs::path(root) / script).string();
}

std::string lto_cache_dir(const cli::Config& config) {
    if (config.no_lto_cache) return {};
    if (!config.lto_cache.empty()) return config.lto_cache;
    return (fs::path(config.cache_dir.empty() ? ".natpy-cache" : config.cache_dir) / "lto").string();
}

std::size_t job_count(int configured_jobs, const EnvLookup& env) {
    if (configured_jobs >= 1) return static_cast<std::size_t>(configured_jobs);
    const std::string text = env_text(env, "NATPY_JOBS");
    char* end = nullptr;
    const long jobs = std::strtol(text.c_str(), &end, 10);
    if (jobs >= 1 && *end == '\0') return static_cast<std::size_t>(jobs);
    return std::max(1u, std::thread::hardware_concurrency());
}

}  // namespace natpy::driver
