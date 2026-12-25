// install_layout.h -- where a running natpy finds its own resources: the runtime headers, the stdlib bundles and the
// fallback AST script, in an install, a virtual environment, a packaged app or a build tree
// (docs/04-compiler-internals/project-layout.md §4a). Fixed candidates only, never a filesystem search.
#pragma once

#include <string>
#include <vector>

#include "../cli/config.h"
#include "native_build.h"

namespace natpy::driver {


// The prefix natpy is installed under, recognized by its runtime headers: `$NATPY_PREFIX`, `$NATPY_INSTALL_PREFIX`, or a
// directory around the executable. Empty for a build tree.
std::string find_install_prefix(const std::string& executable_path, const EnvLookup& env);

// The directory of natpy's per-user copy of an install's resources: `$NATPY_CACHE_DIR` (for a test harness or a developer
// whose install changes content without changing version), else the platform's own convention -- `~/Library/Caches/
// co.skivent.natpy`, `%LOCALAPPDATA%\Skivent\NatPy\Cache`, `$XDG_CACHE_HOME/co.skivent.natpy` or `~/.cache/...`. Empty
// when the environment names none.
std::string user_cache_dir(const EnvLookup& env);

// The prefix natpy reads its resources from. An installed or packaged tree may not be writable by the user, and a
// notarized one must not be written into (packaging.md), so natpy's own subtrees are copied once per version into
// `cache_root` and read from there; a failed copy, or no cache, leaves `install_prefix` itself. A virtual environment is
// writable, so it is used in place.
std::string home_prefix(const std::string& install_prefix, const std::string& natpy_version,
                        const std::string& cache_root);

// find_install_prefix and home_prefix for this process.
std::string resolve_install_prefix(const std::string& executable_path, const std::string& natpy_version);

// The include directories of the runtime and of the two libraries its headers use; empty when not found. miniz is
// optional: only the `zlib` module needs it.
struct RuntimeIncludeDirs {
    std::string runtime;
    std::string sgcl;
    std::string miniz;

    // The ones found, in search order.
    std::vector<std::string> list() const;
};
RuntimeIncludeDirs find_runtime_include_dirs(const std::string& executable_path, const std::string& install_prefix);

// Why a build of this memory model cannot start without what is missing from `dirs`, or empty.
std::string missing_runtime_headers(const RuntimeIncludeDirs& dirs, bool no_gc);

// Where the implicit stdlib bundle can be besides the `--lib-search`/`--venv` directories, in precedence order
// (module-resolution.md §2.1): `<prefix>/lib/natpy/bundles/<target>` when natpy is installed in a virtual environment
// (`venv_dir`, which may not exist), then the fixed directory holding one `natpy_stdlib-<version>+<flavor>.natpylib` per
// flavor (`fixed_dir`, empty when none exists). `candidates` are all of them, for the "not found" message.
struct StdlibLocations {
    std::string venv_dir;
    std::string fixed_dir;
    std::vector<std::string> candidates;
};
StdlibLocations stdlib_locations(const std::string& executable_path, const std::string& install_prefix,
                                 const std::string& target);

// The `--ast-bridge python` fallback's helper script.
std::string find_ast_dump_script(const std::string& executable_path);

// The ThinLTO / incremental-LTO cache directory: --lto-cache, else `<cache-dir>/lto`; empty (pass no cache flag) under
// --no-lto-cache, because the flag is spelled for the machine natpy runs on and the linker of a cross target may not
// know it.
std::string lto_cache_dir(const cli::Config& config);

// -j/--jobs (cli.md §2): the option, else NATPY_JOBS -- the -j of every natpy a parent process starts without one, such as
// a test harness sharing out the CPUs --, else one per hardware thread.
std::size_t job_count(int configured_jobs, const EnvLookup& env);

}  // namespace natpy::driver
