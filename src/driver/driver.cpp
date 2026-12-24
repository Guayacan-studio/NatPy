#include "driver.h"

#include <algorithm>
#include <array>
#include <atomic>
#include <chrono>
#include <cctype>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <map>
#include <mutex>
#include <random>
#include <set>
#include <sstream>
#include <string>
#include <string_view>
#include <thread>
#include <vector>

#include "../backend/cxx_invoke.h"
#include "../backend/process.h"
#include "../backend/vcxproj.h"
#include "../cli/terminal.h"
#include "../codegen/emit_bootstrap.h"
#include "../codegen/emit_library_entry.h"
#include "../codegen/emit_header.h"
#include "../codegen/emit_source.h"
#include "../codegen/type_mapping.h"
#include "../codegen/writer.h"
#include "../discovery/module_map.h"
#include "../frontend/desugar_with.h"
#include "../frontend/desugar_yield_from.h"
#include "../frontend/desugar_method_alias.h"
#include "../frontend/desugar_tstring.h"
#include "../frontend/unsupported_syntax.h"
#include "../frontend/json.h"
#include "../frontend/outline.h"
#include "../frontend/parser.h"
#include "../analysis/definite_assign.h"
#include "../analysis/definite_init.h"
#include "../analysis/conversion_verify.h"
#include "../analysis/noexcept_inference.h"
#include "../analysis/refcount_elision.h"
#include "../analysis/operand_use.h"
#include "../analysis/ownership_verify.h"
#include "../analysis/store_effects.h"
#include "../graph/conditional_imports.h"
#include "../graph/import_graph.h"
#include "../graph/module_refs.h"
#include "../ir/typed_ir.h"
#include "../package/pep.h"
#include "../sema/checker.h"
#include "../sema/interface.h"
#include "../sema/interface_io.h"
#include "../sema/redefinitions.h"
#include "bundle_search.h"
#include "compile_cache.h"
#include "file_groups.h"
#include "flavor.h"
#include "incremental.h"
#include "long_path.h"
#include "native_build.h"
#include "pch_freshness.h"
#include "thread_pool.h"

namespace natpy::driver {

using natpy::diagnostics::Diagnostic;
using natpy::diagnostics::Severity;
using natpy::diagnostics::SourceSpan;
using natpy::diagnostics::Stage;
using natpy::frontend::ModuleOutline;
using natpy::sema::ResolvedInterface;

namespace fs = std::filesystem;

namespace {

// Threads the --no-gc memory-model choice into the backend invocation. Both
// modes emit identical C++ (Ref<T>/natpy_make_ref/object are macro-selected inside
// natpy_rt/object.h, not by codegen -- see memory-model.md); this only picks
// which natpy_rt implementation gets compiled and, for the default SGCL-
// backed mode, links the background collector's std::thread dependency.
void apply_memory_model_backend_flags(const natpy::cli::Config& config,
                                       std::vector<std::string>& cxxflags,
                                       std::vector<std::string>& ldflags) {
    if (config.no_gc) {
        cxxflags.push_back("-DNATPY_RT_NO_GC");
    } else {
#ifndef _WIN32
        // SGCL's collector runs on a detached std::thread. Apple Clang/libc++
        // and LLVM-mingw link threading support implicitly; only the Linux
        // clang toolchain needs -pthread spelled explicitly. This #ifndef
        // already excludes MSVC too (both Windows toolchain families link
        // threading support implicitly via the CRT -- cl.exe has no
        // -pthread/-Wl,-pthread equivalent at all, unlike Linux clang).
#if defined(__linux__)
        cxxflags.push_back("-pthread");
        ldflags.push_back("-pthread");
#endif
#endif
    }
}

// Maps config.windows_toolchain ("mingw"|"msvc"|"clang-cl", validated by args.cpp) to
// the backend's WindowsToolchain enum. _WIN32-only significance -- ignored
// by resolve_toolchain() on every other platform.
natpy::backend::WindowsToolchain parse_windows_toolchain(const natpy::cli::Config& config) {
    return natpy::backend::windows_toolchain_from_name(config.windows_toolchain);
}

}  // namespace

namespace {

// `path` with its `.` and `..` elements resolved lexically. Candidate paths built from the executable's directory
// are normalized here and not left to the file system: the Win32 API takes `..` literally in an extended-length
// path, so `<dir>\..\lib` would name a directory that does not exist.
std::string normalized(const fs::path& path) {
    return path.lexically_normal().string();
}

// The directory holding the running executable, absolute. Empty when the
// caller had no argv[0] to give (a hosted/embedded use of driver::run).
fs::path executable_dir(const std::string& executable_path) {
    if (executable_path.empty()) return {};
    std::error_code ec;
    fs::path exe_path(executable_path);
    if (!exe_path.is_absolute()) {
        fs::path abs = fs::absolute(exe_path, ec);
        if (!ec) exe_path = abs;
    }
    return exe_path.parent_path();
}

// The `--ast-bridge python` fallback's helper script, at its fixed offset
// from the executable in both layouts (project-layout.md):
// `<prefix>/share/natpy/tools/` installed, `<build>/share/natpy/tools/` in
// the build tree. Falls back to the repo-relative path, which works when
// natpy is invoked from a checkout root.
std::string resolve_ast_dump_script(const std::string& executable_path) {
    const fs::path exe_dir = executable_dir(executable_path);
    if (!exe_dir.empty()) {
        std::error_code ec;
        for (const fs::path& base : {exe_dir, fs::path(normalized(exe_dir / ".."))}) {
            fs::path cand = base / "share" / "natpy" / "tools" / "natpy_ast_dump.py";
            if (fs::exists(cand, ec)) return cand.string();
        }
    }
    return "tools/natpy_ast_dump.py";
}

std::string resolve_install_prefix(const std::string& executable_path) {
    std::vector<std::string> candidates;
    if (const char* env_prefix = std::getenv("NATPY_PREFIX")) {
        if (env_prefix[0] != '\0') {
            candidates.push_back(env_prefix);
        }
    }
    if (const char* env_prefix = std::getenv("NATPY_INSTALL_PREFIX")) {
        if (env_prefix[0] != '\0') {
            candidates.push_back(env_prefix);
        }
    }
    if (!executable_path.empty()) {
        fs::path exe_path = fs::path(executable_path);
        if (!exe_path.is_absolute()) {
            std::error_code ec;
            exe_path = fs::absolute(exe_path, ec);
            if (ec) {
                exe_path = fs::path(executable_path);
            }
        }
        fs::path exe_dir = exe_path.parent_path();
        if (!exe_dir.empty()) {
            candidates.push_back(exe_dir.string());
            candidates.push_back(normalized(exe_dir / ".."));
            candidates.push_back(normalized(exe_dir / ".." / ".."));
            // macOS packaged distribution: natpy lives at
            // NatPy.app/Contents/MacOS/natpy while every other resource
            // (include/, lib/natpy/, share/natpy/) sits one level over in
            // Contents/Resources/ -- see docs on packaging.
            candidates.push_back(normalized(exe_dir / ".." / "Resources"));
            if (exe_dir.filename() == "bin") {
                candidates.push_back(exe_dir.parent_path().string());
            }
        }
    }

    std::set<std::string> seen;
    for (const std::string& candidate : candidates) {
        if (candidate.empty()) continue;
        if (!seen.insert(candidate).second) continue;
        std::error_code ec;
        fs::path prefix(candidate);
        if (!prefix.is_absolute()) {
            prefix = fs::absolute(prefix, ec);
            if (ec) continue;
        }
        fs::path include_marker = prefix / "include" / "natpy_rt" / "object.h";
        if (fs::exists(include_marker, ec)) {
            return prefix.string();
        }
    }
    return {};
}

// Base cache directory for natpy's own per-user resource cache (see
// bootstrap_home_prefix below), following each platform's own cache-
// directory convention and keyed to the co.skivent.natpy/Skivent\NatPy
// identifier (matching tools/packaging/package_macos.py's BUNDLE_ID):
//   macOS:   ~/Library/Caches/co.skivent.natpy
//   Windows: %LOCALAPPDATA%\Skivent\NatPy\Cache (falls back to
//            %USERPROFILE%\AppData\Local, then %APPDATA%, as the base if
//            LOCALAPPDATA itself isn't set)
//   other POSIX (Linux): $XDG_CACHE_HOME/co.skivent.natpy, or
//            ~/.cache/co.skivent.natpy if XDG_CACHE_HOME isn't set
// NATPY_CACHE_DIR overrides all of the above on every platform. This exists
// so a test harness or a developer re-running an installed-prefix build
// against unreleased/uncommitted
// stdlib changes can point at a fresh directory instead of the persistent
// per-user cache -- bootstrap_home_prefix below trusts a version-keyed
// subdirectory's completion marker indefinitely once written, which is
// correct for a genuinely immutable packaged release but means an install
// prefix that changed content without the version fingerprint changing
// would otherwise keep serving whatever was cached the first time.
// Returns "" if no usable base directory can be determined.
std::string cache_root_dir() {
    if (const char* override_dir = std::getenv("NATPY_CACHE_DIR")) {
        if (override_dir[0] != '\0') {
            return std::string(override_dir);
        }
    }
#ifdef __APPLE__
    if (const char* home = std::getenv("HOME")) {
        if (home[0] != '\0') {
            return (fs::path(home) / "Library" / "Caches" / "co.skivent.natpy").string();
        }
    }
    return {};
#elif defined(_WIN32)
    if (const char* local_appdata = std::getenv("LOCALAPPDATA")) {
        if (local_appdata[0] != '\0') {
            return (fs::path(local_appdata) / "Skivent" / "NatPy" / "Cache").string();
        }
    }
    if (const char* user_profile = std::getenv("USERPROFILE")) {
        if (user_profile[0] != '\0') {
            return (fs::path(user_profile) / "AppData" / "Local" / "Skivent" / "NatPy" / "Cache").string();
        }
    }
    if (const char* appdata = std::getenv("APPDATA")) {
        if (appdata[0] != '\0') {
            return (fs::path(appdata) / "Skivent" / "NatPy" / "Cache").string();
        }
    }
    return {};
#else
    if (const char* xdg_cache = std::getenv("XDG_CACHE_HOME")) {
        if (xdg_cache[0] != '\0') {
            return (fs::path(xdg_cache) / "co.skivent.natpy").string();
        }
    }
    if (const char* home = std::getenv("HOME")) {
        if (home[0] != '\0') {
            return (fs::path(home) / ".cache" / "co.skivent.natpy").string();
        }
    }
    return {};
#endif
}

// Recursively copies `src` into `dst`, creating every destination directory
// fresh (default, writable permissions) rather than via fs::copy's
// recursive mode -- which creates each destination directory with
// create_directory(to, from), copying the *source* directory's permission
// bits onto the destination. A read-only-installed source (e.g. natpy's own
// resources inside a notarized .app bundle or a read-only package install)
// would then produce read-only destination directories too, and every copy
// into them past the first would fail with EACCES before they were even
// populated. Walking manually sidesteps that: only file *contents* come
// from the source, never directory *permissions*.
bool copy_tree_writable(const fs::path& src, const fs::path& dst) {
    std::error_code ec;
    fs::create_directories(dst, ec);
    if (ec) return false;
    fs::recursive_directory_iterator it(src, ec);
    const fs::recursive_directory_iterator end;
    for (; !ec && it != end; it.increment(ec)) {
        fs::path rel = fs::relative(it->path(), src, ec);
        if (ec) return false;
        fs::path target = dst / rel;
        if (it->is_directory(ec)) {
            fs::create_directories(target, ec);
        } else {
            fs::copy_file(it->path(), target, fs::copy_options::overwrite_existing, ec);
        }
        if (ec) return false;
    }
    return !ec;
}

// Copies `src` onto `dst` via a temp-directory-then-rename swap: a
// crash/interrupt mid-copy leaves only an orphaned `.tmp` directory behind,
// never a partially-populated `dst` that a later run could mistake for
// complete. Returns false (leaving `dst` untouched) on any failure.
bool atomic_copy_dir(const fs::path& src, const fs::path& dst) {
    std::error_code ec;
    fs::path tmp_dst = dst;
    tmp_dst += ".tmp";
    fs::remove_all(tmp_dst, ec);
    if (!copy_tree_writable(src, tmp_dst)) {
        fs::remove_all(tmp_dst, ec);
        return false;
    }
    fs::remove_all(dst, ec);
    fs::rename(tmp_dst, dst, ec);
    if (ec) {
        fs::remove_all(tmp_dst, ec);
        return false;
    }
    return true;
}

// Copies one file to `dst`, creating its directories with default, writable permissions (see copy_tree_writable). A
// read-only file left by an earlier, incomplete copy is removed first, since overwriting it would fail.
bool copy_file_writable(const fs::path& src, const fs::path& dst) {
    std::error_code ec;
    fs::create_directories(dst.parent_path(), ec);
    if (ec) return false;
    fs::remove(dst, ec);
    fs::copy_file(src, dst, fs::copy_options::overwrite_existing, ec);
    return !ec;
}

// A Python virtual environment keeps its `pyvenv.cfg` at the root. natpy installed by `uv` lives in one, with the
// environment's `include/`, `lib/` and `site-packages` around it (project-layout.md §4a).
bool is_venv_prefix(const fs::path& prefix) {
    std::error_code ec;
    return fs::exists(prefix / "pyvenv.cfg", ec);
}

// A packaged macOS/Windows distribution puts natpy's own resources
// (include/, lib/natpy/, share/natpy/) inside the signed/notarized
// distributable itself (a .app bundle's Contents/Resources/ on macOS, the
// extracted zip's install tree on Windows). Once installed for real (e.g. an
// .app copied into /Applications), that location may not be writable by a
// standard user -- and natpy has no business writing into it anyway, since
// mutating a notarized bundle after the fact would defeat the point of
// signing it (see docs/04-compiler-internals/packaging.md).
//
// So on any run where `install_prefix` resolved to something (i.e. natpy is
// running from an installed/packaged tree, not a dev build), that tree's
// resources are copied *once* into cache_root_dir()'s per-user cache
// (e.g. ~/Library/Caches/co.skivent.natpy/stdlib/<version>/ on macOS), keyed
// by version so a natpy upgrade gets a fresh copy rather than reusing
// a stale one -- and every subsequent stdlib/runtime lookup reads from there
// instead. Falls back to returning `install_prefix` unchanged if no cache
// directory is available or the copy fails, so this can only ever be a
// strictly-better resolution, never a new hard requirement (dev builds,
// which have no install_prefix at all, are untouched -- they resolve
// against the build tree's own copy of the layout instead).
//
// A virtual environment (`pyvenv.cfg`, see is_venv_prefix) is writable, and copying it would drag along
// site-packages and every installed bundle, so it is used in place. Any other prefix may be shared with other
// software, so only natpy's own subtrees are copied (project-layout.md §4a), not whole include/, lib/ and share/
// directories.
std::string bootstrap_home_prefix(const std::string& install_prefix,
                                  const std::string& natpy_version) {
    if (install_prefix.empty()) return install_prefix;
    if (is_venv_prefix(install_prefix)) return install_prefix;

    const std::string cache_root = cache_root_dir();
    if (cache_root.empty()) return install_prefix;

    std::string fingerprint = natpy_version.empty() ? "dev" : natpy_version;
    for (char& c : fingerprint) {
        if (!std::isalnum(static_cast<unsigned char>(c)) && c != '-') c = '_';
    }

    const fs::path target = fs::path(cache_root) / "stdlib" / fingerprint;
    const fs::path marker = target / ".complete";

    std::error_code ec;
    if (fs::exists(marker, ec)) {
        return target.string();
    }

    bool any_copied = false;
    for (const char* owned : {"include/natpy_rt", "include/sgcl", "include/miniz.h", "lib/natpy/stdlib",
                              "share/natpy"}) {
        const fs::path src = fs::path(install_prefix) / owned;
        if (!fs::exists(src, ec)) continue;
        const bool copied = fs::is_directory(src, ec) ? atomic_copy_dir(src, target / owned)
                                                      : copy_file_writable(src, target / owned);
        if (!copied) {
            return install_prefix;  // partial/failed copy -- don't trust it, fall back
        }
        any_copied = true;
    }
    if (!any_copied) return install_prefix;

    std::ofstream marker_stream(marker);  // touch the completion marker
    marker_stream.close();
    return target.string();
}

std::string resolve_runtime_include_dir(const std::string& executable_path,
                                        const std::string& install_prefix) {
    std::vector<std::string> candidates;
    if (!install_prefix.empty()) {
        candidates.push_back((fs::path(install_prefix) / "include").string());
    }
    if (!executable_path.empty()) {
        fs::path exe_path = fs::path(executable_path);
        if (!exe_path.is_absolute()) {
            std::error_code ec;
            exe_path = fs::absolute(exe_path, ec);
            if (ec) {
                exe_path = fs::path(executable_path);
            }
        }
        fs::path exe_dir = exe_path.parent_path();
        if (!exe_dir.empty()) {
            candidates.push_back((exe_dir / "runtime" / "include").string());
            candidates.push_back(normalized(exe_dir / ".." / "runtime" / "include"));
            candidates.push_back(normalized(exe_dir / ".." / ".." / "runtime" / "include"));
            // SCons dev layout: bin/ -> <cache_key>/ -> scons/ -> build/ -> repo root.
            candidates.push_back(normalized(exe_dir / ".." / ".." / ".." / ".." / "runtime" / "include"));
        }
    }
    candidates.push_back("runtime/include");
    candidates.push_back("../runtime/include");
    std::set<std::string> seen;
    for (const std::string& candidate : candidates) {
        if (candidate.empty()) continue;
        if (!seen.insert(candidate).second) continue;
        std::error_code ec;
        fs::path probe = fs::path(candidate) / "natpy_rt" / "object.h";
        if (fs::exists(probe, ec)) {
            return candidate;
        }
    }
    return {};
}

std::string resolve_sgcl_include_dir(const std::string& executable_path,
                                     const std::string& install_prefix) {
    std::vector<std::string> candidates;
    if (!install_prefix.empty()) {
        candidates.push_back((fs::path(install_prefix) / "include").string());
    }
    if (!executable_path.empty()) {
        fs::path exe_path = fs::path(executable_path);
        if (!exe_path.is_absolute()) {
            std::error_code ec;
            exe_path = fs::absolute(exe_path, ec);
            if (ec) {
                exe_path = fs::path(executable_path);
            }
        }
        fs::path exe_dir = exe_path.parent_path();
        if (!exe_dir.empty()) {
            candidates.push_back((exe_dir / "third_party" / "sgcl").string());
            candidates.push_back(normalized(exe_dir / ".." / "third_party" / "sgcl"));
            candidates.push_back(normalized(exe_dir / ".." / ".." / "third_party" / "sgcl"));
            // SCons dev layout: bin/ -> <cache_key>/ -> scons/ -> build/ -> repo root.
            candidates.push_back(normalized(exe_dir / ".." / ".." / ".." / ".." / "third_party" / "sgcl"));
        }
    }
    candidates.push_back("third_party/sgcl");
    candidates.push_back("../third_party/sgcl");
    std::set<std::string> seen;
    for (const std::string& candidate : candidates) {
        if (candidate.empty()) continue;
        if (!seen.insert(candidate).second) continue;
        std::error_code ec;
        fs::path probe = fs::path(candidate) / "sgcl" / "sgcl.h";
        if (fs::exists(probe, ec)) {
            return candidate;
        }
    }
    return {};
}

// Resolves the vendored miniz include dir (third_party/miniz/miniz.h) like resolve_sgcl_include_dir; installed
// directly under <prefix>/include, matching the bare `#include <miniz.h>` in natpy_rt/zlib.h.
std::string resolve_miniz_include_dir(const std::string& executable_path,
                                      const std::string& install_prefix) {
    std::vector<std::string> candidates;
    if (!install_prefix.empty()) {
        candidates.push_back((fs::path(install_prefix) / "include").string());
    }
    if (!executable_path.empty()) {
        fs::path exe_path = fs::path(executable_path);
        if (!exe_path.is_absolute()) {
            std::error_code ec;
            exe_path = fs::absolute(exe_path, ec);
            if (ec) {
                exe_path = fs::path(executable_path);
            }
        }
        fs::path exe_dir = exe_path.parent_path();
        if (!exe_dir.empty()) {
            candidates.push_back((exe_dir / "third_party" / "miniz").string());
            candidates.push_back(normalized(exe_dir / ".." / "third_party" / "miniz"));
            candidates.push_back(normalized(exe_dir / ".." / ".." / "third_party" / "miniz"));
            // SCons dev layout: bin/ -> <cache_key>/ -> scons/ -> build/ -> repo root.
            candidates.push_back(normalized(exe_dir / ".." / ".." / ".." / ".." / "third_party" / "miniz"));
        }
    }
    candidates.push_back("third_party/miniz");
    candidates.push_back("../third_party/miniz");
    std::set<std::string> seen;
    for (const std::string& candidate : candidates) {
        if (candidate.empty()) continue;
        if (!seen.insert(candidate).second) continue;
        std::error_code ec;
        fs::path probe = fs::path(candidate) / "miniz.h";
        if (fs::exists(probe, ec)) {
            return candidate;
        }
    }
    return {};
}

void verbose_log(const natpy::cli::Config& config, const std::string& message);

// Where the implicit stdlib bundle can be found besides the `--lib-search`/`--venv` directories, in precedence order
// (module-resolution.md §2.1): `<prefix>/lib/natpy/bundles/<target>` when natpy is installed in a virtual environment
// (`venv_dir`, which may not exist), then the fixed directory holding one `natpy_stdlib-<version>+<flavor>.natpylib`
// per flavor (library-bundles.md §4a) -- `<prefix>/lib/natpy/stdlib` in an install, `<build>/stdlib/bundles` in the
// SCons dev tree -- which is the return value. Fixed candidates only, never a filesystem search. `tried` collects
// every candidate for the "not found" diagnostic.
std::string resolve_stdlib_bundle_root(const std::string& executable_path, const std::string& install_prefix,
                                       const std::string& target, std::string& venv_dir,
                                       std::vector<std::string>& tried) {
    venv_dir.clear();
    if (!install_prefix.empty() && is_venv_prefix(install_prefix)) {
        venv_dir = (fs::path(install_prefix) / "lib" / "natpy" / "bundles" / target).string();
        tried.push_back(venv_dir);
    }
    std::vector<std::string> candidates;
    if (!install_prefix.empty()) {
        candidates.push_back((fs::path(install_prefix) / "lib" / "natpy" / "stdlib").string());
    }
    const fs::path exe_dir = executable_dir(executable_path);
    if (!exe_dir.empty()) {
        candidates.push_back((exe_dir / "lib" / "natpy" / "stdlib").string());
        candidates.push_back(normalized(exe_dir / ".." / "lib" / "natpy" / "stdlib"));
        // SCons dev layout: stdlib/ is a sibling of bin/.
        candidates.push_back(normalized(exe_dir / ".." / "stdlib" / "bundles"));
    }
    std::set<std::string> seen;
    for (const std::string& candidate : candidates) {
        if (candidate.empty() || !seen.insert(candidate).second) continue;
        tried.push_back(candidate);
        std::error_code ec;
        if (fs::is_directory(candidate, ec)) return candidate;
    }
    return {};
}

// Resolves the ThinLTO / incremental-LTO cache directory. --lto-cache wins;
// otherwise "<cache-dir>/lto" with cache-dir defaulting to ".natpy-cache".
// Only meaningful when -flto is set; the cache path is otherwise unused.
// `--no-lto-cache` resolves to "", which every backend request reads as "pass no cache flag": the flag is spelled
// for the machine natpy runs on, and the linker of a cross target may not know it.
std::string resolve_lto_cache_dir(const natpy::cli::Config& config) {
    if (config.no_lto_cache) {
        return {};
    }
    if (!config.lto_cache.empty()) {
        return config.lto_cache;
    }
    const std::string cache_dir =
        config.cache_dir.empty() ? ".natpy-cache" : config.cache_dir;
    return (fs::path(cache_dir) / "lto").string();
}

// The key every recorded build state is valid under (incremental.h): the content of the natpy executable -- a
// development version string names many different builds -- this run's options that can change an artifact, and the
// environment variables the compilers, linkers and natpy itself read for search paths, SDKs and flags.
std::string build_config_key(const natpy::cli::Config& config, const std::string& executable_path) {
    ContentHash hash;
    hash.field("natpy");
    const std::optional<std::string> exe = executable_path.empty()
                                               ? std::nullopt
                                               : natpy::driver::incremental::hash_file(executable_path);
    hash.field(exe.value_or("unknown executable"));
    hash.field("options");
    for (const std::string& token : config.build_options) hash.field(token);
    hash.field("environment");
    static const char* const kBuildEnvironment[] = {
        "CPATH", "C_INCLUDE_PATH", "CPLUS_INCLUDE_PATH", "OBJC_INCLUDE_PATH", "LIBRARY_PATH", "SDKROOT",
        "DEVELOPER_DIR", "MACOSX_DEPLOYMENT_TARGET", "IPHONEOS_DEPLOYMENT_TARGET", "INCLUDE", "LIB", "LIBPATH",
        "EXTERNAL_INCLUDE", "CL", "_CL_", "LINK", "_LINK_", "NATPY_ARCHIVE_SPLIT_BYTES"};
    for (const char* name : kBuildEnvironment) {
        const char* value = std::getenv(name);
        hash.field(name);
        hash.field(value != nullptr ? std::string("=") + value : std::string("unset"));
    }
    return hash.hex();
}

// --clean: removes every file and directory the last recorded build of `out_dir` wrote, and its build state. Nothing
// else is touched, so a user's own files survive; the recorded paths are absolute, so the directory --clean runs from
// does not matter.
void clean_recorded_outputs(const std::string& out_dir) {
    std::error_code ec;
    for (const std::string& path : natpy::driver::incremental::recorded_files(out_dir)) {
        if (fs::path(path).is_absolute()) fs::remove_all(extended_path(fs::path(path)), ec);
    }
    fs::remove_all(extended_path(natpy::driver::incremental::state_dir(out_dir)), ec);
}

// The file a link to `output` produced: Windows linkers append `.exe` (or `.dll`) to a name without an extension.
std::string linked_output_path(const std::string& output) {
    std::error_code ec;
    if (fs::is_regular_file(extended_path(fs::path(output)), ec) || fs::path(output).has_extension()) return output;
    for (const char* suffix : {".exe", ".dll"}) {
        if (fs::is_regular_file(extended_path(fs::path(output + suffix)), ec)) return output + suffix;
    }
    return output;
}

// The emitted modules grouped into the translation units of a unity build (`--unity-build <size>`, pipeline.md §7c):
// in name order, a unit closes after a module whose name hashes to a multiple of `size`, or once it holds twice `size`
// modules. A boundary depends on the names next to it only, so adding or removing a module changes its own unit and
// leaves every other one, and the objects compiled from them, as they were.
std::vector<std::vector<std::string>> unity_units(std::vector<std::string> modules, int size) {
    std::sort(modules.begin(), modules.end());
    std::vector<std::vector<std::string>> units;
    std::vector<std::string> unit;
    for (std::string& module : modules) {
        ContentHash hash;
        hash.field(module);
        const std::uint64_t bucket = std::stoull(hash.hex().substr(0, 12), nullptr, 16);
        unit.push_back(std::move(module));
        if (bucket % static_cast<std::uint64_t>(size) == 0 || unit.size() >= static_cast<std::size_t>(2 * size)) {
            units.push_back(std::move(unit));
            unit.clear();
        }
    }
    if (!unit.empty()) units.push_back(std::move(unit));
    return units;
}

// The identity of a compiler a compile cache entry may be shared under (pipeline.md §7b): what the compiler says it is
// and the content of the executable named, never its path, which differs between checkouts and machines. The file name
// stays part of it: a cross compiler such as `x86_64-w64-mingw32-clang++` takes its target from its own name.
class ContentCompilerIdentities {
public:
    std::string get(const natpy::backend::ResolvedToolchain& rt) {
        std::lock_guard<std::mutex> lock(mutex_);
        auto it = ids_.find(rt.cxx_path);
        if (it == ids_.end()) {
            std::string said = natpy::backend::compiler_identity(rt);
            const std::size_t first_line = said.find('\n');
            said = first_line == std::string::npos ? std::string() : said.substr(first_line + 1);
            const std::optional<std::string> content = incremental::hash_file(rt.cxx_path);
            it = ids_.emplace(rt.cxx_path, fs::path(rt.cxx_path).filename().generic_string() + "\n" +
                                               content.value_or("unreadable") + "\n" + said)
                     .first;
        }
        return it->second;
    }

private:
    std::mutex mutex_;
    std::map<std::string, std::string> ids_;
};

// The identity of each compiler a build runs, computed once per compiler per build (it spawns the compiler).
class CompilerIdentities {
public:
    std::string get(const natpy::backend::ResolvedToolchain& rt) {
        std::lock_guard<std::mutex> lock(mutex_);
        auto it = ids_.find(rt.cxx_path);
        if (it == ids_.end()) it = ids_.emplace(rt.cxx_path, natpy::backend::compiler_identity(rt)).first;
        return it->second;
    }

private:
    std::mutex mutex_;
    std::map<std::string, std::string> ids_;
};

// Guards stderr writes below -- verbose_log() is now called concurrently
// from worker-pool threads (parallel_for over S1/S2, S4 waves, S5, S6a/S6b),
// so without this a `-v`/`-vv` run could interleave/corrupt lines.
std::mutex g_verbose_log_mutex;

void verbose_log(const natpy::cli::Config& config, const std::string& message) {
    if (config.verbose) {
        std::lock_guard<std::mutex> lock(g_verbose_log_mutex);
        std::cerr << natpy::cli::decorate_log_line(message, natpy::cli::terminal_style()) << "\n";
    }
}

// -j/--jobs (cli.md §2): worker-pool size for the S1-S7 stage-batched
// parallel_for calls below. -1 (unset) resolves to hardware concurrency;
// -j1 forces serial execution (parallel_for's own inline path -- no threads
// spawned at all), matching cli.md's documented "-j1 forces serial
// execution (useful for deterministic diagnostics while debugging the
// compiler)" contract.
std::size_t resolve_job_count(int configured_jobs) {
    if (configured_jobs >= 1) {
        return static_cast<std::size_t>(configured_jobs);
    }
    // NATPY_JOBS: the -j of every natpy a parent process starts without one (a test harness sharing out the CPUs).
    if (const char* env_jobs = std::getenv("NATPY_JOBS")) {
        char* end = nullptr;
        const long n = std::strtol(env_jobs, &end, 10);
        if (end != env_jobs && *end == '\0' && n >= 1) return static_cast<std::size_t>(n);
    }
    unsigned int hw = std::thread::hardware_concurrency();
    return hw > 0 ? static_cast<std::size_t>(hw) : 1;
}

// ==========================================================================
// Precompiled library bundles (docs/04-compiler-internals/library-bundles.md)
// ==========================================================================

// Bumped only when a change would affect object/Ref<T>/vtable layout or C++
// name mangling (library-bundles.md §6) -- a bundle whose manifest carries a
// different epoch is refused rather than linked, since a layout mismatch
// would otherwise be silent memory corruption (value types have no RTTI to
// catch it at runtime). Deliberately not bumped for ordinary feature work.
//
// §6's open question on multi-triple epoch numbering is resolved as:
// per-triple, independent counters (each new triple, including
// windows-x86_64-msvc, starts its own count at 1) rather than one globally
// synchronized value across every triple -- a layout change only needs to
// bump the triple(s) it actually affects. This constant is still a single
// value today because every triple this compiler currently produces
// shares one epoch; the day a triple's epoch first needs to diverge from
// another's, this becomes a per-triple table instead of one constant, not
// a redesign of the numbering scheme itself.
constexpr int kNatpyAbiEpoch = 8;

// The manifest `schema_version` this compiler reads and writes (library-bundles.md §6, "Manifest compatibility"). A
// manifest is written at 2 unless a slot carries one of the compile exports (`ccflags`, `defines`, `include_dirs`),
// which make it 3, or the bundle is a shared library, whose slots also list `runtime` and `debug` files, which makes it
// 4; a compiler refuses a manifest from a newer schema instead of ignoring keys it cannot honor.
constexpr int kManifestSchemaBase = 2;
constexpr int kManifestSchemaCompileExports = 3;
constexpr int kManifestSchemaShared = 4;
constexpr int kManifestSchemaMax = kManifestSchemaShared;

int manifest_schema_version(bool has_compile_exports, bool shared) {
    if (shared) return kManifestSchemaShared;
    return has_compile_exports ? kManifestSchemaCompileExports : kManifestSchemaBase;
}

// A library bundle's manifest + the ResolvedInterfaces it contributes,
// loaded from one `--lib` root. `link_dir` is the directory this run should
// link from (<bundle>/lib/<target>/<backend>); `link_files` are the archives
// the manifest declares for that slot. The bundle's flavor is part of the
// bundle itself (library-bundles.md §4a), never a path level.
struct LoadedLibraryBundle {
    std::string bundle_dir;
    std::string name;
    std::string version;                   // manifest `version`
    std::string flavor;
    std::string distribution;              // manifest `distribution` (the umbrella dist name); empty when absent
    std::vector<std::string> dependency_names;  // manifest `dependencies[].name`: the non-stdlib bundles it imports
    std::vector<std::string> dependency_versions;  // manifest `dependencies[].version`, parallel to dependency_names
    std::vector<std::string> dependency_headers;   // manifest `dependencies[].headers`, parallel; empty when absent
    // Manifest `headers_fingerprint` (shared bundles): the content of its include/ tree, what a shared library linked
    // against it was compiled against.
    std::string headers_fingerprint;
    std::string include_dir;               // <bundle>/include
    // Loaded for its interfaces and headers only (a build that links nothing): there is no slot, nothing of this
    // bundle reaches the link line, and `link_dir`, `link_files` and `export_ldflags` are empty.
    bool interface_only = false;
    std::string link_dir;                  // <bundle>/lib/<target>/<backend>
    std::vector<std::string> link_files;   // archive file names inside link_dir (manifest `targets[].link`)
    // A shared bundle's matched slot (shared-libraries.md): the files a program loads at run time
    // (`targets[].runtime`: the DSO, or a framework) and their debug files (`targets[].debug`: an MSVC `.pdb`), both
    // inside link_dir; deployed next to whatever links the bundle.
    bool shared = false;
    std::vector<std::string> runtime_files;
    std::vector<std::string> debug_files;
    // Manifest `targets[].ldflags` of the matched slot: raw link flags the bundle exports to its consumers,
    // `${NAME}` / `${NAME:-default}` / `$$` not yet expanded (the consumer's environment expands them at link).
    std::vector<std::string> export_ldflags;
    // Manifest `targets[].ccflags`, `defines` and `include_dirs` of the matched slot: the compile settings the bundle
    // exports, unexpanded like `export_ldflags`. Kept for an interface-only bundle too: a library build compiles code
    // that includes its dependencies' headers.
    std::vector<std::string> export_ccflags;
    std::vector<std::string> export_defines;
    std::vector<std::string> export_include_dirs;
    std::map<std::string, ResolvedInterface> interfaces;  // dotted_name -> deserialized .ntpi
    // True when this bundle has no precompiled slot for the consumer's
    // (target, backend) and the manifest's `embeds_source` let the load
    // fall back rather than hard-fail (library-bundles.md §5.5/§5.6) --
    // `link_dir` is meaningless when this is set; `src_dir` (<bundle>/src)
    // is where this bundle's per-module `.cpp` files live instead, added
    // directly to the consumer's own compile set.
    bool source_fallback = false;
    std::string src_dir;
};

// Loads one `--lib <bundle_dir>` root: parses natpylib-manifest.json,
// validates abi_epoch (hard failure on mismatch -- library-bundles.md §6),
// and deserializes every listed module's `.ntpi` file directly into a
// ResolvedInterface -- S1 (parse) and S2 (outline) never run for these
// modules at all; this stands in for the whole S1->S4 chain, per
// library-bundles.md §5.2. `.natpylib` is currently an on-disk directory
// tree in this native layout (not yet zip-compressed -- see the design
// doc's §10 implementation-status note); `bundle_path` may be given with or
// without a trailing path separator.
std::optional<LoadedLibraryBundle> load_library_bundle(const std::string& bundle_path,
                                                        const natpy::cli::Config& config,
                                                        natpy::diagnostics::DiagnosticSink& diagnostics,
                                                        bool enforce_link = true) {
    // A bundle installed by uv can sit deeper than a legacy Windows path allows, so every probe of its tree goes
    // through the extended-length spelling (`bundle_dir` itself stays the plain path the messages and the link line use).
    fs::path bundle_dir(bundle_path);
    std::error_code ec;
    if (!fs::is_directory(extended_path(bundle_dir), ec)) {
        diagnostics.emplace_back(Severity::Error, Stage::Internal,
                                  "--lib '" + bundle_path + "': not a directory (expected a .natpylib bundle)");
        return std::nullopt;
    }

    fs::path manifest_path = bundle_dir / "natpylib-manifest.json";
    std::ifstream manifest_file(extended_path(manifest_path), std::ios::binary);
    if (!manifest_file) {
        diagnostics.emplace_back(Severity::Error, Stage::Internal,
                                  "--lib '" + bundle_path + "': missing natpylib-manifest.json");
        return std::nullopt;
    }
    std::ostringstream manifest_stream;
    manifest_stream << manifest_file.rdbuf();

    natpy::frontend::json::JsonValue manifest;
    try {
        manifest = natpy::frontend::json::parse(manifest_stream.str());
    } catch (const natpy::frontend::json::JsonParseError& e) {
        diagnostics.emplace_back(Severity::Error, Stage::Internal,
                                  "--lib '" + bundle_path + "': malformed natpylib-manifest.json: " + e.what());
        return std::nullopt;
    }

    if (const auto* schema_value = manifest.find("schema_version")) {
        if (schema_value->as_int() > kManifestSchemaMax) {
            diagnostics.emplace_back(
                Severity::Error, Stage::Internal,
                "--lib '" + bundle_path + "': the manifest has schema_version " + std::to_string(schema_value->as_int()) +
                    ", written by a newer natpy (this compiler reads up to " + std::to_string(kManifestSchemaMax) +
                    "); use a natpy at least as new as the one that built it (library-bundles.md §6)");
            return std::nullopt;
        }
    }

    LoadedLibraryBundle bundle;
    bundle.bundle_dir = bundle_dir.string();
    if (const auto* name_value = manifest.find("name")) {
        bundle.name = name_value->as_string();
    }
    if (const auto* version_value = manifest.find("version")) bundle.version = version_value->as_string();
    if (const auto* distribution_value = manifest.find("distribution")) {
        bundle.distribution = distribution_value->as_string();
    }
    if (const auto* dependencies_value = manifest.find("dependencies")) {
        for (const auto& dependency : dependencies_value->as_array()) {
            if (const auto* dependency_name = dependency.find("name")) {
                bundle.dependency_names.push_back(dependency_name->as_string());
                const auto* dependency_version = dependency.find("version");
                bundle.dependency_versions.push_back(dependency_version != nullptr ? dependency_version->as_string()
                                                                                   : std::string());
                const auto* dependency_headers = dependency.find("headers");
                bundle.dependency_headers.push_back(dependency_headers != nullptr ? dependency_headers->as_string()
                                                                                  : std::string());
            }
        }
    }
    if (const auto* headers_value = manifest.find("headers_fingerprint")) {
        bundle.headers_fingerprint = headers_value->as_string();
    }

    const auto* abi_epoch_value = manifest.find("abi_epoch");
    int64_t manifest_abi_epoch = abi_epoch_value != nullptr ? abi_epoch_value->as_int() : -1;
    if (manifest_abi_epoch != kNatpyAbiEpoch) {
        diagnostics.emplace_back(
            Severity::Error, Stage::Internal,
            "--lib '" + bundle_path + "': abi_epoch mismatch (bundle=" + std::to_string(manifest_abi_epoch) +
                ", this compiler=" + std::to_string(kNatpyAbiEpoch) +
                ") -- rebuild the bundle with a matching natpy version (library-bundles.md §6)");
        return std::nullopt;
    }
    if (const auto* compiler_version_value = manifest.find("natpy_compiler_version")) {
        // A manifest carries natpy's PEP 440 version; the raw `git describe` spelling is the same version.
        const std::string pep440_version =
            natpy::package::version_from_git_describe(config.version).value_or(config.version);
        if (compiler_version_value->as_string() != config.version &&
            compiler_version_value->as_string() != pep440_version) {
            verbose_log(config, "--lib '" + bundle_path + "': natpy_compiler_version mismatch (bundle=" +
                                     compiler_version_value->as_string() + ", this compiler=" + config.version +
                                     ") -- proceeding since abi_epoch matched");
        }
    }

    if (const auto* flavor_value = manifest.find("flavor")) bundle.flavor = flavor_value->as_string();

    // The bundle's `compat` must hold for this build (library-bundles.md §4a). The consumer's toolchain
    // identity is only probed when it can matter (LTO bitcode, or an MSVC bundle's STL version).
    const BundleCompat bundle_compat = compat_from_json(manifest.find("compat"));
    bundle.shared = bundle_compat.shared;
    if (enforce_link) {
        natpy::backend::CxxInvokeRequest probe;
        probe.cxx = config.cxx;
        probe.windows_toolchain = parse_windows_toolchain(config);
        const natpy::backend::ResolvedToolchain probe_rt = natpy::backend::resolve_toolchain(probe);
        const ToolchainIdentity identity =
            bundle_compat.lto || bundle_compat.toolchain.family == "msvc" || bundle_compat.toolchain.msvc_stl != 0
                ? detect_toolchain_identity(probe_rt)
                : ToolchainIdentity{};
        const BundleCompat consumer_compat =
            compat_from_config(config, identity, natpy::backend::uses_msvc_abi(probe_rt));
        if (const std::optional<std::string> mismatch = compat_mismatch(bundle_compat, consumer_compat)) {
            diagnostics.emplace_back(Severity::Error, Stage::Internal,
                                      "--lib '" + bundle_path + "' (flavor '" + bundle.flavor +
                                          "') cannot link into this build: " + *mismatch);
            return std::nullopt;
        }
    }

    // The slot is the build's own `--target` (default: the host triple) in every build kind
    // (library-bundles.md §4a.3). A build that links nothing -- --check, -c, --emit library -- loads its bundles
    // with `enforce_link` off, so the slot, the compatibility rules and the source fallback do not apply.
    const std::string target = !config.target.empty() ? config.target : host_triple(parse_windows_toolchain(config));
    const std::string backend = config.no_gc ? "no_gc" : "gc";
    bundle.link_dir = (bundle_dir / "lib" / target / backend).string();
    if (const auto* targets_value = manifest.find("targets")) {
        for (const auto& entry : targets_value->as_array()) {
            const auto* platform = entry.find("platform");
            const auto* entry_backend = entry.find("backend");
            const auto* link = entry.find("link");
            if (platform == nullptr || entry_backend == nullptr || link == nullptr) continue;
            if (platform->as_string() != target || entry_backend->as_string() != backend) continue;
            for (const auto& file : link->as_array()) bundle.link_files.push_back(file.as_string());
            if (const auto* runtime = entry.find("runtime")) {
                for (const auto& file : runtime->as_array()) bundle.runtime_files.push_back(file.as_string());
            }
            if (const auto* debug = entry.find("debug")) {
                for (const auto& file : debug->as_array()) bundle.debug_files.push_back(file.as_string());
            }
            if (const auto* ldflags = entry.find("ldflags")) {
                for (const auto& flag : ldflags->as_array()) bundle.export_ldflags.push_back(flag.as_string());
            }
            if (const auto* ccflags = entry.find("ccflags")) {
                for (const auto& flag : ccflags->as_array()) bundle.export_ccflags.push_back(flag.as_string());
            }
            if (const auto* defines = entry.find("defines")) {
                for (const auto& definition : defines->as_array()) bundle.export_defines.push_back(definition.as_string());
            }
            if (const auto* include_dirs = entry.find("include_dirs")) {
                for (const auto& dir : include_dirs->as_array()) bundle.export_include_dirs.push_back(dir.as_string());
            }
        }
    }
    // Each is joined to the slot's directory, and the runtime and debug files to the output's when deployed (which
    // --clean later deletes): a path could reach outside both.
    for (const std::vector<std::string>* names : {&bundle.link_files, &bundle.runtime_files, &bundle.debug_files}) {
        for (const std::string& name : *names) {
            if (is_plain_file_name(name)) continue;
            diagnostics.emplace_back(Severity::Error, Stage::Internal,
                                      "library bundle '" + bundle_path + "' lists '" + name +
                                          "' in its slot, which is not a plain file name");
            return std::nullopt;
        }
    }
    if (!enforce_link) {
        // Interface-only build: nothing links, so the slot is irrelevant.
        bundle.interface_only = true;
        bundle.link_dir.clear();
        bundle.link_files.clear();
        bundle.runtime_files.clear();
        bundle.debug_files.clear();
        bundle.export_ldflags.clear();
    } else if (!fs::exists(extended_path(fs::path(bundle.link_dir)), ec)) {
        const auto* embeds_source_value = manifest.find("embeds_source");
        const bool embeds_source = embeds_source_value != nullptr && embeds_source_value->as_bool();
        if (!embeds_source) {
            diagnostics.emplace_back(
                Severity::Error, Stage::Internal,
                "--lib '" + bundle_path + "': no '" + target + "/" + backend +
                    "' slot in this bundle, and it does not embed source to fall back to "
                    "(library-bundles.md §4/§5.5 -- rebuild the producer with --embed-source to allow this)");
            return std::nullopt;
        }
        // Source-fallback mode (library-bundles.md §5.6): every module in
        // this bundle compiles from `src/<module>.cpp` directly into the
        // consumer's own build instead of linking a precompiled archive.
        bundle.source_fallback = true;
        bundle.src_dir = (bundle_dir / "src").string();
        bundle.link_dir.clear();
        verbose_log(config, "--lib '" + bundle_path + "': no '" + target + "/" + backend +
                                 "' slot, falling back to embedded source (library-bundles.md §5.6)");
    }
    bundle.include_dir = (bundle_dir / "include").string();

    const auto* modules_value = manifest.find("modules");
    if (modules_value == nullptr || modules_value->type() != natpy::frontend::json::JsonType::Array) {
        diagnostics.emplace_back(Severity::Error, Stage::Internal,
                                  "--lib '" + bundle_path + "': manifest has no 'modules' array");
        return std::nullopt;
    }
    for (const auto& module_entry : modules_value->as_array()) {
        const auto* dotted_name_value = module_entry.find("dotted_name");
        if (dotted_name_value == nullptr) continue;
        std::string dotted_name = dotted_name_value->as_string();
        std::string rel_path = dotted_name;
        for (char& c : rel_path) {
            if (c == '.') c = '/';
        }
        fs::path ntpi_path = bundle_dir / "interfaces" / (rel_path + ".ntpi");
        std::ifstream ntpi_file(extended_path(ntpi_path), std::ios::binary);
        if (!ntpi_file) {
            diagnostics.emplace_back(Severity::Error, Stage::Internal,
                                      "--lib '" + bundle_path + "': missing interfaces/" + rel_path + ".ntpi" +
                                          " for module '" + dotted_name + "'");
            return std::nullopt;
        }
        std::ostringstream ntpi_stream;
        ntpi_stream << ntpi_file.rdbuf();
        std::optional<ResolvedInterface> iface =
            natpy::sema::deserialize_interface(ntpi_stream.str(), diagnostics);
        if (!iface.has_value()) {
            return std::nullopt;  // deserialize_interface already appended the diagnostic
        }
        bundle.interfaces.emplace(dotted_name, std::move(*iface));
    }

    return bundle;
}

// A header this build emits for one of its modules (`render/engine_shaders.h` for `render.engine_shaders`) at the
// same relative path as a header in a user include directory: `out_dir` comes first on the include path, so every
// `#include "render/engine_shaders.h"` of the hand-written one would silently get the generated one instead.
bool report_generated_header_collisions(const std::vector<std::string>& emitted_modules, const std::string& out_dir,
                                        const std::vector<std::string>& exported_include_dirs,
                                        const std::vector<std::string>& user_include_dirs,
                                        std::vector<natpy::diagnostics::Diagnostic>& diagnostics) {
    bool ok = true;
    for (const std::string& dotted_name : emitted_modules) {
        const std::string header_rel = natpy::codegen::module_header_relpath(dotted_name);
        for (const std::vector<std::string>* dirs : {&exported_include_dirs, &user_include_dirs}) {
            for (const std::string& dir : *dirs) {
                std::error_code ec;
                const fs::path existing = fs::path(dir) / header_rel;
                if (!fs::is_regular_file(extended_path(existing), ec)) continue;
                ok = false;
                diagnostics.emplace_back(
                    natpy::diagnostics::Severity::Error, natpy::diagnostics::Stage::Codegen,
                    "the header generated for module '" + dotted_name + "' ('" + header_rel +
                        "') has the same include path as '" + existing.generic_string() +
                        "' in an include directory; the generated one would shadow it in every '#include \"" +
                        header_rel + "\"' -- rename one of them",
                    natpy::diagnostics::SourceSpan{out_dir + "/" + header_rel});
            }
        }
    }
    return ok;
}

// Appends what the link line carries for one bundle (library-bundles.md §5.2): the archives its manifest declares for
// this slot (`targets[].link`: the bundle's own archive plus any native archive shipped with it, e.g. the stdlib's
// miniz) followed by the slot's export flags, expanded from the environment. A manifest without a link list links
// every file found in the slot. `bundle_link_arguments` (native_build.h) spells the archives. On failure `exit_code`
// is 2 for an export flag that cannot be expanded (a usage error) and 3 for a slot with nothing to link.
bool append_library_archive_link(const LoadedLibraryBundle& bundle, std::vector<std::string>& ldflags, bool msvc_abi,
                                 natpy::diagnostics::DiagnosticSink& diagnostics, int& exit_code) {
    std::vector<std::string> files = bundle.link_files;
    if (files.empty()) {
        std::error_code ec;
        for (const fs::directory_entry& entry : fs::directory_iterator(extended_path(fs::path(bundle.link_dir)), ec)) {
            files.push_back(entry.path().filename().string());
        }
        std::sort(files.begin(), files.end());
    }
    // A manifest without a name is still told apart by its directory in a message.
    const std::string label = bundle.name.empty() ? fs::path(bundle.bundle_dir).filename().string() : bundle.name;
    const BundleLinkResult linked =
        bundle_link_arguments(label, bundle.link_dir, files, bundle.export_ldflags, msvc_abi, process_environment,
                              ldflags, bundle.shared);
    if (!linked.ok) {
        diagnostics.emplace_back(Severity::Error, Stage::Backend, linked.error);
        exit_code = linked.exit_code;
        return false;
    }
    return true;
}

// A framework's CFBundleIdentifier: --lib-bundle-id, else org.natpy.<lib> (an identifier's underscores are not allowed
// in one).
std::string framework_bundle_id(const natpy::cli::Config& config) {
    if (!config.lib_bundle_id.empty()) return config.lib_bundle_id;
    std::string name = config.lib_name;
    std::replace(name.begin(), name.end(), '_', '-');
    return "org.natpy." + name;
}

// A framework's CFBundleVersion: the library's version when it is what Apple accepts -- one to three dot-separated
// numbers -- else 1.0.
std::string framework_version(const natpy::cli::Config& config) {
    const std::string& version = config.lib_version;
    int components = 0;
    bool ok = !version.empty();
    std::size_t start = 0;
    while (ok && start <= version.size()) {
        const std::size_t dot = version.find('.', start);
        const std::string part = version.substr(start, dot == std::string::npos ? std::string::npos : dot - start);
        ok = !part.empty() && std::all_of(part.begin(), part.end(), [](char c) {
            return std::isdigit(static_cast<unsigned char>(c)) != 0;
        });
        ++components;
        if (dot == std::string::npos) break;
        start = dot + 1;
    }
    return ok && components <= 3 ? version : std::string("1.0");
}

// Whether two file names name one file in a directory: compared without case, as Windows and macOS's default file
// systems do (the strictest of the targets a bundle or a deployment may land on).
bool same_file_name(const std::string& a, const std::string& b) {
    return a.size() == b.size() && std::equal(a.begin(), a.end(), b.begin(), [](char x, char y) {
               return std::tolower(static_cast<unsigned char>(x)) == std::tolower(static_cast<unsigned char>(y));
           });
}

// A name part no other process picks at the same time: the temporary files of concurrent builds sharing a directory.
std::string random_hex_suffix() {
    static const char digits[] = "0123456789abcdef";
    static std::atomic<std::uint64_t> counter{0};
    std::uint64_t seed = static_cast<std::uint64_t>(std::chrono::steady_clock::now().time_since_epoch().count()) ^
                         (counter.fetch_add(1) << 48) ^ std::hash<std::thread::id>{}(std::this_thread::get_id());
    try {
        seed ^= static_cast<std::uint64_t>(std::random_device{}()) << 16;
    } catch (const std::exception&) {
        // No entropy source: the clock, the thread and the counter still tell concurrent builds apart.
    }
    std::mt19937_64 engine(seed);
    std::string suffix;
    for (int i = 0; i < 2; ++i) {
        std::uint64_t value = engine();
        for (int j = 0; j < 16; ++j, value >>= 4) suffix += digits[value & 0xF];
    }
    return suffix;
}

// What deployment places beside an output: the build's own --runtime-file files, then the run-time and debug files of
// every shared library among `bundles` it links (`linked_names`, null = all). Nullopt, with the error, when two of
// them share a name.
std::optional<std::vector<DeployedFile>> runtime_deployment(const std::vector<LoadedLibraryBundle>& bundles,
                                                            const std::set<std::string>* linked_names,
                                                            const natpy::cli::Config& config,
                                                            natpy::diagnostics::DiagnosticSink& diagnostics) {
    std::vector<std::pair<std::string, std::vector<std::string>>> files;
    for (const std::string& file : config.runtime_files) {
        const fs::path path(file);
        files.push_back({path.parent_path().empty() ? std::string(".") : path.parent_path().string(),
                         {path.filename().string()}});
    }
    for (const LoadedLibraryBundle& bundle : bundles) {
        if (!bundle.shared || bundle.interface_only) continue;
        if (linked_names != nullptr && !bundle.name.empty() && linked_names->count(bundle.name) == 0) continue;
        std::vector<std::string> names = bundle.runtime_files;
        names.insert(names.end(), bundle.debug_files.begin(), bundle.debug_files.end());
        files.emplace_back(bundle.link_dir, std::move(names));
    }
    std::pair<std::string, std::string> collision;
    std::optional<std::vector<DeployedFile>> plan = plan_deployment(files, &collision);
    if (!plan.has_value()) {
        diagnostics.emplace_back(Severity::Error, Stage::Backend,
                                  "cannot deploy both '" + collision.first + "' and '" + collision.second +
                                      "' next to the output: they share a file name");
    }
    return plan;
}

// Places runtime_deployment's files next to the linked `output`, so it loads them from its own directory
// (shared-libraries.md, "Deployment"); Windows has no other way to find them. An iOS-family program finds its
// frameworks in Frameworks/ beside it instead (`into_frameworks`, §3e); a framework is a directory, copied whole. A
// file already there with the same content is left untouched. A file this build copied, or an earlier build of it
// (`previously_written`, its recorded files) placed, joins `written_files`, so --clean removes it; one another build
// placed stays that build's.
bool deploy_runtime_files(const std::vector<LoadedLibraryBundle>& bundles, const std::set<std::string>* linked_names,
                          const std::string& output, bool into_frameworks, const natpy::cli::Config& config,
                          const std::vector<std::string>& previously_written,
                          std::vector<std::string>& written_files, natpy::diagnostics::DiagnosticSink& diagnostics) {
    const std::optional<std::vector<DeployedFile>> plan =
        runtime_deployment(bundles, linked_names, config, diagnostics);
    if (!plan.has_value()) return false;
    fs::path output_dir = fs::path(output).parent_path();
    if (output_dir.empty()) output_dir = ".";
    const auto content_hash = [](const fs::path& path) {
        std::error_code ec;
        return fs::is_directory(extended_path(path), ec) ? natpy::driver::incremental::hash_tree(path)
                                                         : natpy::driver::incremental::hash_file(path);
    };
    for (const DeployedFile& file : *plan) {
        const bool framework = into_frameworks && is_framework_name(file.name);
        const fs::path dir = framework ? output_dir / "Frameworks" : output_dir;
        if (!framework && same_file_name(file.name, fs::path(output).filename().string())) {
            diagnostics.emplace_back(Severity::Error, Stage::Backend,
                                      "cannot deploy '" + file.source + "': it has the output's own name");
            return false;
        }
        std::error_code dir_ec;
        fs::create_directories(extended_path(dir), dir_ec);
        const fs::path destination = dir / file.name;
        std::error_code abs_ec;
        const std::string recorded_name = fs::absolute(destination, abs_ec).lexically_normal().string();
        bool placed = std::find(previously_written.begin(), previously_written.end(), recorded_name) !=
                      previously_written.end();
        const std::optional<std::string> source_hash = content_hash(file.source);
        if (!source_hash.has_value()) {
            diagnostics.emplace_back(Severity::Error, Stage::Backend, "cannot read '" + file.source + "' to deploy it");
            return false;
        }
        if (content_hash(destination) != source_hash) {
            // Copied beside the destination, then renamed over it: builds sharing an output directory deploy the same
            // files at once, and a program may already run from the old copy, so the destination is never seen
            // half written (a directory is briefly missing instead, see below). Windows refuses to replace a loaded
            // library; a destination that another build already made identical is placed all the same.
            const std::string suffix = random_hex_suffix();
            const fs::path staged = destination.string() + ".natpy-deploy-" + suffix;
            std::error_code ec;
            fs::path retired;
            if (fs::is_directory(extended_path(fs::path(file.source)), ec)) {
                // A directory cannot be renamed over a non-empty one: the old copy is renamed aside first and
                // deleted once the new one is in place, so the destination is missing only between two renames.
                fs::copy(extended_path(fs::path(file.source)), extended_path(staged), fs::copy_options::recursive, ec);
                std::error_code exists_ec;
                if (!ec && fs::exists(extended_path(destination), exists_ec)) {
                    retired = destination.string() + ".natpy-retired-" + suffix;
                    fs::rename(extended_path(destination), extended_path(retired), ec);
                }
            } else {
                fs::copy_file(extended_path(fs::path(file.source)), extended_path(staged),
                              fs::copy_options::overwrite_existing, ec);
            }
            if (!ec) fs::rename(extended_path(staged), extended_path(destination), ec);
            if (!retired.empty()) {
                std::error_code removed;
                fs::remove_all(extended_path(retired), removed);
            }
            if (ec) {
                std::error_code ignored;
                fs::remove_all(extended_path(staged), ignored);
                if (content_hash(destination) != source_hash) {
                    diagnostics.emplace_back(Severity::Error, Stage::Backend,
                                              "failed to deploy '" + file.source + "' to '" + destination.string() +
                                                  "': " + ec.message());
                    return false;
                }
            } else {
                placed = true;
                verbose_log(config, "S7: deployed " + destination.string());
            }
        }
        if (placed) written_files.push_back(destination.string());
    }
    return true;
}

// Adds the files a shared library's link writes beside the library itself -- its import library, MSVC's program
// database and export file -- to `written_files`, so --clean removes them too.
void record_shared_library_files(const fs::path& dir, const SharedLibraryNames& names,
                                 std::vector<std::string>& written_files) {
    std::vector<fs::path> files = {dir / names.link};
    if (!names.debug.empty()) {
        files.push_back(dir / names.debug);
        files.push_back(dir / (fs::path(names.dso).stem().string() + ".exp"));
    }
    for (const fs::path& file : files) {
        std::error_code ec;
        if (file.filename() != fs::path(names.dso).filename() && fs::exists(extended_path(file), ec)) {
            written_files.push_back(file.string());
        }
    }
}

// The JSON spellings the bundle manifest is written in; every string goes through json_quote.
std::string json_quoted(const std::string& text) { return natpy::frontend::json::json_quote(text); }

std::string json_string_list(const std::vector<std::string>& items) {
    std::string json;
    for (std::size_t i = 0; i < items.size(); ++i) json += std::string(i ? ", " : "") + json_quoted(items[i]);
    return json;
}

// What one slot exports to its consumers, as stored: raw, with `${NAME}` references unexpanded.
struct SlotExports {
    std::vector<std::string> ldflags;       // targets[].ldflags: the link line
    std::vector<std::string> ccflags;       // targets[].ccflags: every compile
    std::vector<std::string> defines;       // targets[].defines: "NAME" / "NAME=V"
    std::vector<std::string> include_dirs;  // targets[].include_dirs

    bool has_compile_exports() const { return !ccflags.empty() || !defines.empty() || !include_dirs.empty(); }
};

// One `targets[]` entry; each export key and a shared slot's `runtime`/`debug` lists are left out when empty, so a
// static slot without compile exports is written exactly as before they existed.
std::string manifest_target_json(const std::string& platform, const std::string& backend,
                                 const std::vector<std::string>& link, const SlotExports& exports,
                                 const std::vector<std::string>& runtime = {},
                                 const std::vector<std::string>& debug = {}) {
    std::string json = "{\"platform\": " + json_quoted(platform) + ", \"backend\": " + json_quoted(backend) +
                       ", \"link\": [" + json_string_list(link) + "]";
    if (!runtime.empty()) json += ", \"runtime\": [" + json_string_list(runtime) + "]";
    if (!debug.empty()) json += ", \"debug\": [" + json_string_list(debug) + "]";
    if (!exports.ldflags.empty()) json += ", \"ldflags\": [" + json_string_list(exports.ldflags) + "]";
    if (!exports.ccflags.empty()) json += ", \"ccflags\": [" + json_string_list(exports.ccflags) + "]";
    if (!exports.defines.empty()) json += ", \"defines\": [" + json_string_list(exports.defines) + "]";
    if (!exports.include_dirs.empty()) json += ", \"include_dirs\": [" + json_string_list(exports.include_dirs) + "]";
    return json + "}";
}

// The `distribution` and `dependencies` lines of a manifest, each with its trailing ",\n"; both are left out when empty.
std::string manifest_distribution_json(const std::string& distribution) {
    return distribution.empty() ? std::string() : "  \"distribution\": " + json_quoted(distribution) + ",\n";
}

std::string manifest_dependencies_json(const std::vector<BundleDependency>& dependencies) {
    if (dependencies.empty()) return {};
    std::string json = "  \"dependencies\": [";
    for (std::size_t i = 0; i < dependencies.size(); ++i) {
        json += std::string(i ? "," : "") + "\n    {\"name\": " + json_quoted(dependencies[i].name) +
                ", \"version\": " + json_quoted(dependencies[i].version) +
                (dependencies[i].headers.empty() ? "" : ", \"headers\": " + json_quoted(dependencies[i].headers)) + "}";
    }
    return json + "\n  ],\n";
}

// The non-stdlib bundles whose modules `emitted_modules` import, by name and version, sorted by name
// (library-bundles.md §4 `dependencies`). A module name is mapped to the first loaded bundle that provides it, which
// is the bundle the build resolved it from; a project module shadows a bundle module of the same name. The stdlib is
// every build's implicit dependency and is listed only by a `shared` library, which pins each dependency to the
// `headers_fingerprint` it was compiled against (shared-libraries.md §3b). `outlines` hold the imports after the
// submodule-reference rewrite and the conditional-import selection, so they name every module the emitted code
// includes.
std::vector<BundleDependency> collect_bundle_dependencies(
    const std::vector<std::string>& emitted_modules, const std::map<std::string, ModuleOutline>& outlines,
    const std::vector<LoadedLibraryBundle>& bundles, std::optional<std::size_t> stdlib_index, bool shared) {
    std::map<std::string, BundleDependency> found;
    for (const std::string& dotted_name : emitted_modules) {
        const auto outline_it = outlines.find(dotted_name);
        if (outline_it == outlines.end()) continue;
        for (const natpy::frontend::ImportDecl& decl : outline_it->second.imports) {
            if (decl.module.empty() || outlines.count(decl.module) != 0) continue;
            for (std::size_t i = 0; i < bundles.size(); ++i) {
                if (bundles[i].interfaces.count(decl.module) == 0) continue;
                const bool stdlib = (stdlib_index.has_value() && *stdlib_index == i) || bundles[i].name == "natpy_stdlib";
                if (!stdlib && !bundles[i].name.empty()) {
                    found.emplace(bundles[i].name, BundleDependency{bundles[i].name, bundles[i].version,
                                                                    shared ? bundles[i].headers_fingerprint : ""});
                }
                break;
            }
        }
    }
    // A shared library is linked against the stdlib's shared library too, which it then needs at run time: the
    // implicit one, or one given by name with --no-stdlib.
    if (shared) {
        std::optional<std::size_t> stdlib = stdlib_index;
        for (std::size_t i = 0; !stdlib.has_value() && i < bundles.size(); ++i) {
            if (bundles[i].name == "natpy_stdlib") stdlib = i;
        }
        if (stdlib.has_value()) {
            const LoadedLibraryBundle& bundle = bundles[*stdlib];
            found.emplace(bundle.name, BundleDependency{bundle.name, bundle.version, bundle.headers_fingerprint});
        }
    }
    std::vector<BundleDependency> dependencies;
    for (const auto& [name, dependency] : found) dependencies.push_back(dependency);
    return dependencies;
}

// The base name of the shared library a build links for `--lib-name` (shared-libraries.md): the library's identifier,
// with `_no_gc` for the refcounting backend, whose library is not interchangeable with the collector's and may be
// deployed into the same directory.
std::string shared_library_base_name(const natpy::cli::Config& config) {
    return natpy::codegen::library_identifier(config.lib_name) + (config.no_gc ? "_no_gc" : "");
}

// The shared library a `--emit library --linkage shared` build linked (shared-libraries.md), by full path: the DSO,
// what consumers link against (the DSO itself, or its import library), and MSVC's program database (empty elsewhere).
struct SharedLibraryOutput {
    std::string dso;
    std::string link;
    std::string debug;
};

// Produces the `.natpylib` bundle for `--emit library` (library-bundles.md §5.1): archives the objects of the
// project's own modules (`obj_files` filtered to `emitted_modules`), of every extra source (`extra_objects`) and the
// `.o`/`.obj` link inputs for real via create_static_archive (see cxx_invoke.h's comment on why this is separate from
// EmitKind::Static's own link-style call) -- in several parts when lib.exe would pass 4 GiB --, copies each
// `.a`/`.lib` link input next to that archive, then writes one
// `.ntpi` per project module (never stdlib, never a bundle dependency -- `emitted_modules` already excludes both, see
// its own definition in run()), a copy of each module's generated header, and natpylib-manifest.json. One invocation
// writes a single (target = `--target` or the host triple, backend) slot as an uncompressed on-disk directory tree;
// `--bundle-merge` assembles several. `dependencies` is what collect_bundle_dependencies found. With `shared`, the
// slot holds that linked library instead of archives, exports the defines its consumers import it with, and the
// bundle's `include/` also holds the library's C entry header (natpy_<lib>.h).
bool write_library_bundle(const natpy::cli::Config& config, const std::vector<std::string>& obj_files,
                           const std::vector<std::string>& extra_objects,
                           const std::vector<std::string>& emitted_modules_in, const std::string& out_dir,
                           const std::map<std::string, ResolvedInterface>& resolved_interfaces,
                           const std::vector<BundleDependency>& dependencies,
                           natpy::diagnostics::DiagnosticSink& diagnostics, const natpy::backend::ResolvedToolchain& rt,
                           const std::string& msvc_pch_obj_path = {}, const SharedLibraryOutput* shared = nullptr) {
    const bool msvc_abi = natpy::backend::uses_msvc_abi(rt);
    const std::vector<std::string>& emitted_modules = emitted_modules_in;
    const std::string lib_name = config.lib_name;
    const std::string flavor = flavor_id(config);
    const fs::path bundle_dir = library_bundle_dir(config);
    // A bundle under a deep workspace can pass 260 characters, which the legacy path APIs reject, so every
    // file operation below goes through extended_path (which also normalizes separators); only the archive,
    // written by an external tool, needs a short path (below).
    auto X = [](const fs::path& p) { return extended_path(p); };

    const std::string target = !config.target.empty() ? config.target : host_triple(parse_windows_toolchain(config));
    const std::string backend = config.no_gc ? "no_gc" : "gc";
    fs::path link_dir = bundle_dir / "lib" / target / backend;
    fs::path interfaces_dir = bundle_dir / "interfaces";
    fs::path include_dir = bundle_dir / "include";
    fs::path src_dir = bundle_dir / "src";

    std::error_code ec;
    // Rewritten whole: a module the library no longer has leaves no header or interface behind (nor in the headers
    // fingerprint).
    fs::remove_all(X(interfaces_dir), ec);
    fs::remove_all(X(include_dir), ec);
    fs::create_directories(X(link_dir), ec);
    fs::create_directories(X(interfaces_dir), ec);
    fs::create_directories(X(include_dir), ec);
    if (config.embed_source) {
        fs::create_directories(X(src_dir), ec);
    }

    std::vector<std::string> link_files;
    std::vector<std::string> runtime_files;
    std::vector<std::string> debug_files;
    if (shared != nullptr) {
        // A shared slot ships the linked library (shared-libraries.md): what consumers link against, and what a program
        // loads and debugs. Its objects and prebuilt link inputs are inside the DSO already.
        auto place = [&](const std::string& path, std::vector<std::string>& list) {
            const fs::path source(path);
            std::error_code copy_ec;
            if (fs::is_directory(X(source), copy_ec)) {
                // A framework (shared-libraries.md §3e): replaced whole, so no file of an earlier build stays inside.
                fs::remove_all(X(link_dir / source.filename()), copy_ec);
                fs::copy(X(source), X(link_dir / source.filename()), fs::copy_options::recursive, copy_ec);
            } else {
                fs::copy_file(X(source), X(link_dir / source.filename()), fs::copy_options::overwrite_existing,
                              copy_ec);
            }
            if (copy_ec) {
                diagnostics.emplace_back(Severity::Error, Stage::Backend,
                                          "failed to place '" + path + "' into the bundle: " + copy_ec.message());
                return false;
            }
            list.push_back(source.filename().string());
            return true;
        };
        if (!place(shared->link, link_files)) return false;
        if (shared->dso != shared->link && !place(shared->dso, runtime_files)) return false;
        if (shared->dso == shared->link) runtime_files.push_back(fs::path(shared->dso).filename().string());
        // The files the library loads in turn (--runtime-file), deployed with it.
        for (const std::string& file : config.runtime_files) {
            const std::string name = fs::path(file).filename().string();
            for (const std::string& own : {shared->link, shared->dso, shared->debug}) {
                if (own.empty() || !same_file_name(name, fs::path(own).filename().string())) continue;
                diagnostics.emplace_back(Severity::Error, Stage::Backend,
                                          "--runtime-file '" + file + "' has the name of the library's own " +
                                              fs::path(own).filename().string());
                return false;
            }
            if (!place(file, runtime_files)) return false;
        }
        std::error_code debug_ec;
        if (!shared->debug.empty() && fs::exists(X(fs::path(shared->debug)), debug_ec) &&
            !place(shared->debug, debug_files)) {
            return false;
        }
        const std::string entry_header = natpy::codegen::library_entry_prefix(lib_name) + ".h";
        std::error_code header_ec;
        fs::copy_file(X(fs::path(out_dir) / entry_header), X(include_dir / entry_header),
                      fs::copy_options::overwrite_existing, header_ec);
        if (header_ec) {
            diagnostics.emplace_back(Severity::Error, Stage::Backend,
                                      "failed to place '" + entry_header + "' into the bundle: " + header_ec.message());
            return false;
        }
    } else {
        // Archive only this project's own modules' objects -- `obj_files` may
        // also contain objects compiled from a source-fallback `--lib`
        // dependency's `src/` tree (library-bundles.md §5.6), which must NOT be
        // folded into this bundle's own archive (a bundle only ever ships the
        // code its own producer source declares; a downstream consumer that
        // needs that dependency's code registers the dependency bundle itself).
        std::set<std::string> own_object_paths;
        for (const std::string& dotted_name : emitted_modules) {
            std::string source_rel = natpy::codegen::module_source_relpath(dotted_name);
            std::string obj_rel = source_rel.substr(0, source_rel.size() - std::string(".cpp").size()) + ".o";
            own_object_paths.insert(out_dir + "/" + obj_rel);
        }
        std::vector<std::string> own_obj_files;
        for (const std::string& obj : obj_files) {
            if (own_object_paths.count(obj) != 0) own_obj_files.push_back(obj);
        }
        // The objects of the extra sources and the prebuilt `.o`/`.obj` link inputs share the modules' archive; a
        // prebuilt `.a`/`.lib` is copied into the slot instead (below). `--native-archive`, the original spelling of
        // `--link-input`, comes first.
        own_obj_files.insert(own_obj_files.end(), extra_objects.begin(), extra_objects.end());
        std::vector<std::string> prebuilt_archives;
        for (const std::vector<std::string>* inputs : {&config.native_archives, &config.link_inputs}) {
            for (const std::string& input : *inputs) {
                const LinkInputKind kind = classify_link_input(input);
                if (kind == LinkInputKind::Archive) {
                    prebuilt_archives.push_back(input);
                } else if (kind == LinkInputKind::Object) {
                    own_obj_files.push_back(input);
                } else {
                    diagnostics.emplace_back(Severity::Error, Stage::Backend,
                                              rejected_library_link_input_message(input, kind));
                    return false;
                }
            }
        }
        // MSVC only: the archived module objects were compiled with /Yu against
        // this build's own PCH -- MSVC's linker requires the /Yc-owning wrapper
        // TU's object (msvc_pch_obj_path, driver.cpp's own run()) in *every*
        // final link that includes them, not just this producer invocation's
        // own (LNK2011 "precompiled object not linked in" otherwise, confirmed
        // on real hardware: a downstream consumer's own link has no way to
        // reach an object that only ever existed in the producer's own out_dir,
        // long gone by the time `--lib` loads this archive). Clang/GCC's PCH
        // model has no equivalent per-TU linker requirement, so this is MSVC-
        // only. Folding it directly into the archive means a consumer's link
        // picks it up automatically, the same way it already does for every
        // other object in the archive.
        if (natpy::backend::uses_cl_syntax(rt) && !msvc_pch_obj_path.empty()) {
            std::error_code pch_obj_ec;
            if (fs::exists(msvc_pch_obj_path, pch_obj_ec)) {
                own_obj_files.push_back(msvc_pch_obj_path);
            }
        }

        // MSVC-ABI archives (cl.exe's lib.exe, clang-cl's llvm-ar) have no `lib` prefix (the GNU convention), and
        // create_static_archive() picks lib.exe over ar/llvm-ar based on
        // compiler_type -- see that function's own MSVC branch.
        fs::path archive_path = msvc_abi ? link_dir / (lib_name + ".lib") : link_dir / ("lib" + lib_name + ".a");
        // lib.exe cannot write an archive past 4 GiB, which the objects of an LTCG build reach, so its objects are cut
        // into several archives, `<name>.lib`, `<name>_2.lib`, ..., each under kMsvcArchiveMaxObjectBytes of objects
        // (native_build.h); the slot lists them in order and the linker resolves symbols across all of them. Objects that
        // fit in one archive still give one archive, named as before. NATPY_ARCHIVE_SPLIT_BYTES (test-only) sets the
        // limit for every archiver.
        std::vector<std::uintmax_t> object_sizes;
        object_sizes.reserve(own_obj_files.size());
        for (const std::string& obj : own_obj_files) {
            std::error_code size_ec;
            const std::uintmax_t size = fs::file_size(X(fs::path(obj)), size_ec);
            object_sizes.push_back(size_ec ? 0 : size);
        }
        const std::uintmax_t split_limit = archive_split_limit(msvc_abi, std::getenv("NATPY_ARCHIVE_SPLIT_BYTES"));
        std::vector<std::vector<std::string>> archive_groups =
            partition_archive_members(own_obj_files, object_sizes, split_limit);
        if (archive_groups.empty()) archive_groups.emplace_back();  // create_static_archive reports the empty list
        // The slot lists the bundle's own archives, then each prebuilt archive, which is copied in under its file name: a
        // slot holds one file per name.
        std::map<std::string, std::string> placed;
        for (std::size_t part = 0; part < archive_groups.size(); ++part) {
            const std::string part_name = archive_part_name(archive_path.filename().string(), part);
            // lib.exe fails on an output path of 260+ characters ("LNK1104: cannot open file ''"), and the slot path
            // is the longest in the bundle, so each archive is built next to the objects and moved into the slot.
            const fs::path built_archive = fs::path(out_dir) / ("natpy_bundle_" + part_name);
            natpy::backend::ArchiveResult ar_result = natpy::backend::create_static_archive(
                archive_groups[part], built_archive.string(), config.verbose, rt.compiler_type,
                !config.ar.empty() ? config.ar : rt.ar_path);
            if (!ar_result.error_message.empty()) {
                diagnostics.emplace_back(Severity::Error, Stage::Backend, "archiver error: " + ar_result.error_message);
                return false;
            }
            if (!ar_result.ok) {
                diagnostics.emplace_back(Severity::Error, Stage::Backend,
                                          "archiver failed with exit code " + std::to_string(ar_result.exit_code) +
                                              ":\n" + ar_result.combined_output);
                return false;
            }
            std::error_code move_ec;
            fs::copy_file(X(built_archive), X(link_dir / part_name), fs::copy_options::overwrite_existing, move_ec);
            if (move_ec) {
                diagnostics.emplace_back(Severity::Error, Stage::Backend,
                                          "failed to place the archive into the bundle: " + move_ec.message());
                return false;
            }
            fs::remove(X(built_archive), move_ec);
            link_files.push_back(part_name);
            placed.emplace(part_name, "the bundle's own archive");
        }
        // A slot written again over an earlier build that needed more parts loses the parts it no longer has, which
        // nothing lists but a wheel would still pack.
        for (std::size_t part = archive_groups.size();; ++part) {
            const fs::path stale = link_dir / archive_part_name(archive_path.filename().string(), part);
            std::error_code stale_ec;
            if (!fs::exists(X(stale), stale_ec)) break;
            fs::remove(X(stale), stale_ec);
        }
        for (const std::string& input : prebuilt_archives) {
            const fs::path source(input);
            const std::string filename = source.filename().string();
            const auto [slot_entry, inserted] = placed.emplace(filename, input);
            if (!inserted) {
                if (slot_entry->second == input) continue;  // the same file named twice
                diagnostics.emplace_back(Severity::Error, Stage::Backend,
                                          "link input '" + input + "': the slot already holds a file named '" + filename +
                                              "' (" + slot_entry->second + ")");
                return false;
            }
            std::error_code copy_ec;
            fs::copy_file(X(source), X(link_dir / filename), fs::copy_options::overwrite_existing, copy_ec);
            if (copy_ec) {
                diagnostics.emplace_back(Severity::Error, Stage::Backend,
                                          "link input '" + input + "': " + copy_ec.message());
                return false;
            }
            link_files.push_back(filename);
        }
    }

    std::ostringstream modules_json;
    bool first_module = true;
    for (const std::string& dotted_name : emitted_modules) {
        auto iface_it = resolved_interfaces.find(dotted_name);
        if (iface_it == resolved_interfaces.end()) continue;  // should not happen (Step F precondition)

        std::string rel_path = dotted_name;
        for (char& c : rel_path) {
            if (c == '.') c = '/';
        }

        fs::path ntpi_path = interfaces_dir / (rel_path + ".ntpi");
        fs::create_directories(X(ntpi_path.parent_path()), ec);
        std::ofstream ntpi_file(X(ntpi_path), std::ios::binary);
        if (!ntpi_file) {
            diagnostics.emplace_back(Severity::Error, Stage::Backend,
                                      "failed to write '" + ntpi_path.string() + "'");
            return false;
        }
        ntpi_file << natpy::sema::serialize_interface(iface_it->second);
        ntpi_file.close();

        std::string header_rel = natpy::codegen::module_header_relpath(dotted_name);
        fs::path src_header = fs::path(out_dir) / header_rel;
        fs::path dst_header = include_dir / header_rel;
        fs::create_directories(X(dst_header.parent_path()), ec);
        fs::copy_file(X(src_header), X(dst_header), fs::copy_options::overwrite_existing, ec);
        if (ec) {
            diagnostics.emplace_back(Severity::Error, Stage::Backend,
                                      "failed to copy '" + src_header.string() + "' into the bundle: " +
                                          ec.message());
            return false;
        }

        if (config.embed_source) {
            // library-bundles.md §5.5: target-agnostic (the emitted C++
            // itself never varies by --target), so one copy covers every
            // target this bundle doesn't otherwise carry a precompiled
            // archive for.
            std::string source_rel = natpy::codegen::module_source_relpath(dotted_name);
            fs::path src_cpp = fs::path(out_dir) / source_rel;
            fs::path dst_cpp = src_dir / source_rel;
            fs::create_directories(X(dst_cpp.parent_path()), ec);
            fs::copy_file(X(src_cpp), X(dst_cpp), fs::copy_options::overwrite_existing, ec);
            if (ec) {
                diagnostics.emplace_back(Severity::Error, Stage::Backend,
                                          "failed to copy '" + src_cpp.string() + "' into the bundle: " +
                                              ec.message());
                return false;
            }
        }

        if (!first_module) modules_json << ",";
        first_module = false;
        modules_json << "\n    {\"dotted_name\": " << json_quoted(dotted_name) << ", \"fp_iface\": "
                     << json_quoted(std::to_string(iface_it->second.fp_iface)) << "}";
    }

    std::ofstream manifest_file(X(bundle_dir / "natpylib-manifest.json"), std::ios::binary);
    if (!manifest_file) {
        diagnostics.emplace_back(Severity::Error, Stage::Backend,
                                  "failed to write '" + (bundle_dir / "natpylib-manifest.json").string() + "'");
        return false;
    }
    const BundleCompat compat =
        compat_from_config(config, detect_toolchain_identity(rt), msvc_abi);
    // The compiler's PEP 440 version, which is what a consumer compares (bundle_search.h); the raw string when it
    // is no `git describe` shape.
    const std::string compiler_version = natpy::package::version_from_git_describe(config.version).value_or(config.version);
    SlotExports slot_exports;
    slot_exports.ldflags = config.export_ldflags;
    slot_exports.ccflags = config.export_ccflags;
    slot_exports.defines = config.export_defines;
    slot_exports.include_dirs = config.export_include_dirs;
    if (shared != nullptr) {
        const bool owns_runtime =
            std::find(emitted_modules.begin(), emitted_modules.end(), "builtins") != emitted_modules.end();
        const std::string suffix = natpy::codegen::library_identifier(lib_name);
        const ObjectFormat format = object_format_for(target, msvc_abi);
        for (const std::string& definition : shared_slot_defines(format, suffix, owns_runtime)) {
            slot_exports.defines.push_back(definition);
        }
    }
    // What a shared library's consumers compile against, which the libraries linked against it pin.
    std::string headers_json;
    if (shared != nullptr) {
        const std::optional<std::string> headers = natpy::driver::incremental::hash_tree(include_dir);
        if (!headers.has_value()) {
            diagnostics.emplace_back(Severity::Error, Stage::Backend,
                                      "failed to read '" + include_dir.string() + "' back to fingerprint it");
            return false;
        }
        headers_json = "  \"headers_fingerprint\": " + json_quoted(*headers) + ",\n";
    }
    manifest_file << "{\n"
                  << "  \"schema_version\": " << manifest_schema_version(slot_exports.has_compile_exports(), shared != nullptr)
                  << ",\n"
                  << "  \"name\": " << json_quoted(lib_name) << ",\n"
                  << "  \"version\": " << json_quoted(config.lib_version) << ",\n"
                  << "  \"flavor\": " << json_quoted(flavor) << ",\n"
                  << headers_json
                  << manifest_distribution_json(config.lib_distribution)
                  << manifest_dependencies_json(dependencies)
                  << "  \"natpy_compiler_version\": " << json_quoted(compiler_version) << ",\n"
                  << "  \"abi_epoch\": " << kNatpyAbiEpoch << ",\n"
                  << "  \"embeds_source\": " << (config.embed_source ? "true" : "false") << ",\n"
                  << "  \"compat\": " << compat_to_json(compat) << ",\n"
                  << "  \"traits\": " << traits_to_json(traits_from_config(config)) << ",\n"
                  << "  \"modules\": [" << modules_json.str() << "\n  ],\n"
                  << "  \"targets\": [\n"
                  << "    " << manifest_target_json(target, backend, link_files, slot_exports, runtime_files, debug_files)
                  << "\n"
                  << "  ]\n"
                  << "}\n";
    return true;
}

// ==========================================================================
// natpy --bundle-merge (library-bundles.md §5.4a)
// ==========================================================================

struct BundleManifestSummary {
    std::string name;
    std::string version;
    std::string natpy_compiler_version;
    int64_t abi_epoch = -1;
    bool embeds_source = false;
    // Reconstructed (not the original raw text -- json::parse doesn't keep
    // source spans), but byte-for-byte the same shape write_library_bundle
    // itself would emit, so re-emitting it verbatim in the merged manifest
    // is safe.
    std::string modules_json;
    std::string flavor;
    std::string distribution;                     // empty when the manifest has none
    std::string headers_fingerprint;              // a shared bundle's; empty otherwise
    std::vector<BundleDependency> dependencies;   // manifest order
    BundleCompat compat;
    BundleTraits traits;
    struct Target {
        std::string platform;
        std::string backend;
        std::vector<std::string> link;
        SlotExports exports;  // the slot's raw, unexpanded export flags and compile exports
        std::vector<std::string> runtime;  // a shared slot's run-time files
        std::vector<std::string> debug;    // a shared slot's debug files
    };
    std::vector<Target> targets;
};

// The dependencies of a manifest as a set: the same bundles listed in another order are the same dependencies.
std::vector<std::pair<std::string, std::string>> sorted_dependency_pairs(const std::vector<BundleDependency>& list) {
    std::vector<std::pair<std::string, std::string>> pairs;
    for (const BundleDependency& dependency : list) {
        pairs.emplace_back(dependency.name,
                           dependency.version + (dependency.headers.empty() ? "" : "#" + dependency.headers));
    }
    std::sort(pairs.begin(), pairs.end());
    return pairs;
}

std::string describe_dependencies(const std::vector<BundleDependency>& list) {
    if (list.empty()) return "none";
    std::string text;
    for (const BundleDependency& dependency : list) {
        text += (text.empty() ? "" : ", ") + dependency.name + " " + dependency.version;
    }
    return text;
}

std::optional<BundleManifestSummary> load_bundle_manifest_summary(const fs::path& bundle_dir,
                                                                    natpy::diagnostics::DiagnosticSink& diagnostics) {
    fs::path manifest_path = bundle_dir / "natpylib-manifest.json";
    std::ifstream manifest_file(manifest_path, std::ios::binary);
    if (!manifest_file) {
        diagnostics.emplace_back(Severity::Error, Stage::Internal,
                                  "--bundle-merge: '" + bundle_dir.string() + "' has no natpylib-manifest.json");
        return std::nullopt;
    }
    std::ostringstream manifest_stream;
    manifest_stream << manifest_file.rdbuf();

    natpy::frontend::json::JsonValue manifest;
    try {
        manifest = natpy::frontend::json::parse(manifest_stream.str());
    } catch (const natpy::frontend::json::JsonParseError& e) {
        diagnostics.emplace_back(Severity::Error, Stage::Internal,
                                  "--bundle-merge: '" + bundle_dir.string() +
                                      "': malformed natpylib-manifest.json: " + e.what());
        return std::nullopt;
    }

    if (const auto* schema_value = manifest.find("schema_version")) {
        if (schema_value->as_int() > kManifestSchemaMax) {
            diagnostics.emplace_back(
                Severity::Error, Stage::Internal,
                "--bundle-merge: '" + bundle_dir.string() + "' has manifest schema_version " +
                    std::to_string(schema_value->as_int()) + ", written by a newer natpy (this compiler reads up to " +
                    std::to_string(kManifestSchemaMax) + ")");
            return std::nullopt;
        }
    }

    BundleManifestSummary summary;
    if (const auto* v = manifest.find("name")) summary.name = v->as_string();
    if (const auto* v = manifest.find("version")) summary.version = v->as_string();
    if (const auto* v = manifest.find("natpy_compiler_version")) summary.natpy_compiler_version = v->as_string();
    if (const auto* v = manifest.find("abi_epoch")) summary.abi_epoch = v->as_int();
    if (const auto* v = manifest.find("embeds_source")) summary.embeds_source = v->as_bool();
    if (const auto* v = manifest.find("flavor")) summary.flavor = v->as_string();
    if (const auto* v = manifest.find("distribution")) summary.distribution = v->as_string();
    if (const auto* dependencies_value = manifest.find("dependencies")) {
        for (const auto& entry : dependencies_value->as_array()) {
            const auto* name_value = entry.find("name");
            if (name_value == nullptr) continue;
            const auto* version_value = entry.find("version");
            const auto* headers_value = entry.find("headers");
            summary.dependencies.push_back(
                {name_value->as_string(), version_value != nullptr ? version_value->as_string() : std::string(),
                 headers_value != nullptr ? headers_value->as_string() : std::string()});
        }
    }
    if (const auto* v = manifest.find("headers_fingerprint")) summary.headers_fingerprint = v->as_string();
    summary.compat = compat_from_json(manifest.find("compat"));
    summary.traits = traits_from_json(manifest.find("traits"));

    std::ostringstream modules_json;
    bool first = true;
    if (const auto* modules_value = manifest.find("modules")) {
        for (const auto& entry : modules_value->as_array()) {
            const auto* dotted_name_value = entry.find("dotted_name");
            const auto* fp_iface_value = entry.find("fp_iface");
            if (dotted_name_value == nullptr || fp_iface_value == nullptr) continue;
            if (!first) modules_json << ",";
            first = false;
            modules_json << "\n    {\"dotted_name\": " << json_quoted(dotted_name_value->as_string())
                         << ", \"fp_iface\": " << json_quoted(fp_iface_value->as_string()) << "}";
        }
    }
    summary.modules_json = modules_json.str();

    if (const auto* targets_value = manifest.find("targets")) {
        for (const auto& entry : targets_value->as_array()) {
            const auto* platform = entry.find("platform");
            const auto* backend = entry.find("backend");
            if (platform == nullptr || backend == nullptr) continue;
            BundleManifestSummary::Target target{platform->as_string(), backend->as_string(), {}, {}, {}, {}};
            if (const auto* link = entry.find("link")) {
                for (const auto& file : link->as_array()) target.link.push_back(file.as_string());
            }
            if (const auto* runtime = entry.find("runtime")) {
                for (const auto& file : runtime->as_array()) target.runtime.push_back(file.as_string());
            }
            if (const auto* debug = entry.find("debug")) {
                for (const auto& file : debug->as_array()) target.debug.push_back(file.as_string());
            }
            if (const auto* ldflags = entry.find("ldflags")) {
                for (const auto& flag : ldflags->as_array()) target.exports.ldflags.push_back(flag.as_string());
            }
            if (const auto* ccflags = entry.find("ccflags")) {
                for (const auto& flag : ccflags->as_array()) target.exports.ccflags.push_back(flag.as_string());
            }
            if (const auto* defines = entry.find("defines")) {
                for (const auto& definition : defines->as_array()) target.exports.defines.push_back(definition.as_string());
            }
            if (const auto* include_dirs = entry.find("include_dirs")) {
                for (const auto& dir : include_dirs->as_array()) target.exports.include_dirs.push_back(dir.as_string());
            }
            summary.targets.push_back(std::move(target));
        }
    }
    return summary;
}

// True iff every regular file under `a` exists under `b` with identical
// bytes, and vice versa (a symmetric check, so an extra file on either side
// is also a mismatch). Used to verify `interfaces/`/`include/` -- and,
// where both sides have it, `src/` -- are the same producer build across
// every input to a merge (library-bundles.md §5.4a): they must be, since
// the same source at the same compiler version differing only in --target
// always resolves to the same ResolvedInterface/header/source content.
bool trees_byte_identical(const fs::path& a, const fs::path& b) {
    std::error_code ec;
    std::map<std::string, fs::path> a_files, b_files;
    for (auto it = fs::recursive_directory_iterator(a, ec); it != fs::recursive_directory_iterator(); it.increment(ec)) {
        if (ec || !it->is_regular_file(ec)) continue;
        a_files[fs::relative(it->path(), a, ec).generic_string()] = it->path();
    }
    for (auto it = fs::recursive_directory_iterator(b, ec); it != fs::recursive_directory_iterator(); it.increment(ec)) {
        if (ec || !it->is_regular_file(ec)) continue;
        b_files[fs::relative(it->path(), b, ec).generic_string()] = it->path();
    }
    if (a_files.size() != b_files.size()) return false;
    for (const auto& [rel, a_path] : a_files) {
        auto b_it = b_files.find(rel);
        if (b_it == b_files.end()) return false;
        std::ifstream fa(a_path, std::ios::binary), fb(b_it->second, std::ios::binary);
        std::string ca((std::istreambuf_iterator<char>(fa)), std::istreambuf_iterator<char>());
        std::string cb((std::istreambuf_iterator<char>(fb)), std::istreambuf_iterator<char>());
        if (ca != cb) return false;
    }
    return true;
}

// Copies every regular file under `src` into `dst` (mirroring the relative
// path), refusing to silently overwrite a file that already exists there
// with *different* content -- a same-content file is left as-is (the
// idempotent case: a slot two inputs happen to already agree on).
bool copy_tree_union(const fs::path& src, const fs::path& dst, natpy::diagnostics::DiagnosticSink& diagnostics) {
    std::error_code ec;
    if (!fs::exists(src, ec)) return true;  // nothing to merge from this input
    for (auto it = fs::recursive_directory_iterator(src, ec); it != fs::recursive_directory_iterator(); it.increment(ec)) {
        if (ec || !it->is_regular_file(ec)) continue;
        fs::path rel = fs::relative(it->path(), src, ec);
        fs::path dst_path = dst / rel;
        if (fs::exists(dst_path, ec)) {
            std::ifstream f_existing(dst_path, std::ios::binary), f_new(it->path(), std::ios::binary);
            std::string existing((std::istreambuf_iterator<char>(f_existing)), std::istreambuf_iterator<char>());
            std::string incoming((std::istreambuf_iterator<char>(f_new)), std::istreambuf_iterator<char>());
            if (existing != incoming) {
                diagnostics.emplace_back(Severity::Error, Stage::Internal,
                                          "--bundle-merge: conflicting content for '" + rel.string() +
                                              "' across inputs");
                return false;
            }
            continue;
        }
        fs::create_directories(dst_path.parent_path(), ec);
        fs::copy_file(it->path(), dst_path, ec);
        if (ec) {
            diagnostics.emplace_back(Severity::Error, Stage::Internal,
                                      "--bundle-merge: failed to copy '" + it->path().string() + "': " +
                                          ec.message());
            return false;
        }
    }
    return true;
}

// `natpy --bundle-merge --output <fat.natpylib> <bundle1> <bundle2> ...`
// (library-bundles.md §5.4a): merges N single-target bundle directories
// into one fat bundle. A distinct driver mode -- no discovery, no S1-S7
// pipeline runs at all.
RunResult run_bundle_merge(const natpy::cli::Config& config) {
    RunResult result;

    if (config.output.empty()) {
        result.diagnostics.emplace_back(Severity::Error, Stage::Internal,
                                         "--bundle-merge requires -o <directory> for the merged bundle");
        result.exit_code = 2;
        return result;
    }
    if (config.inputs.empty()) {
        result.diagnostics.emplace_back(Severity::Error, Stage::Internal,
                                         "--bundle-merge requires at least one input bundle directory");
        result.exit_code = 2;
        return result;
    }

    std::vector<fs::path> bundle_dirs;
    std::vector<BundleManifestSummary> summaries;
    for (const std::string& input : config.inputs) {
        fs::path dir = extended_path(fs::path(input));
        std::error_code ec;
        if (!fs::is_directory(dir, ec)) {
            result.diagnostics.emplace_back(Severity::Error, Stage::Internal,
                                             "--bundle-merge: '" + input + "' is not a directory");
            result.exit_code = 1;
            return result;
        }
        std::optional<BundleManifestSummary> summary = load_bundle_manifest_summary(dir, result.diagnostics);
        if (!summary.has_value()) {
            result.exit_code = 1;
            return result;
        }
        bundle_dirs.push_back(dir);
        summaries.push_back(std::move(*summary));
    }

    const BundleManifestSummary& first = summaries.front();
    for (std::size_t i = 1; i < summaries.size(); ++i) {
        const BundleManifestSummary& s = summaries[i];
        if (s.name != first.name || s.version != first.version) {
            result.diagnostics.emplace_back(
                Severity::Error, Stage::Internal,
                "--bundle-merge: '" + bundle_dirs[i].string() + "' is " + s.name + "/" + s.version +
                    ", expected " + first.name + "/" + first.version + " (matching '" + bundle_dirs[0].string() +
                    "')");
            result.exit_code = 1;
            return result;
        }
        if (s.flavor != first.flavor) {
            result.diagnostics.emplace_back(
                Severity::Error, Stage::Internal,
                "--bundle-merge: '" + bundle_dirs[i].string() + "' has flavor '" + s.flavor + "' but '" +
                    bundle_dirs[0].string() + "' has '" + first.flavor +
                    "' -- bundles of different flavors are separate bundles, only platforms and backends merge");
            result.exit_code = 1;
            return result;
        }
        if (compat_to_json(s.compat) != compat_to_json(first.compat)) {
            result.diagnostics.emplace_back(
                Severity::Error, Stage::Internal,
                "--bundle-merge: '" + bundle_dirs[i].string() + "' and '" + bundle_dirs[0].string() +
                    "' were built with different compat properties (toolchain/lto/sanitizers/std/crt)");
            result.exit_code = 1;
            return result;
        }
        if (s.abi_epoch != first.abi_epoch) {
            result.diagnostics.emplace_back(Severity::Error, Stage::Internal,
                                             "--bundle-merge: '" + bundle_dirs[i].string() +
                                                 "' has a different abi_epoch than '" + bundle_dirs[0].string() +
                                                 "'");
            result.exit_code = 1;
            return result;
        }
        if (s.distribution != first.distribution) {
            result.diagnostics.emplace_back(
                Severity::Error, Stage::Internal,
                "--bundle-merge: '" + bundle_dirs[i].string() + "' belongs to the distribution '" + s.distribution +
                    "' but '" + bundle_dirs[0].string() + "' to '" + first.distribution +
                    "' -- inputs must be the same producer build, differing only in --target and the backend");
            result.exit_code = 1;
            return result;
        }
        if (s.headers_fingerprint != first.headers_fingerprint) {
            // The include/ tree does not vary by target or backend (shared-libraries.md I7).
            result.diagnostics.emplace_back(Severity::Error, Stage::Internal,
                                             "--bundle-merge: '" + bundle_dirs[i].string() +
                                                 "' ships other headers than '" + bundle_dirs[0].string() +
                                                 "' -- inputs must be the same producer build, differing only in "
                                                 "--target and the backend");
            result.exit_code = 1;
            return result;
        }
        if (sorted_dependency_pairs(s.dependencies) != sorted_dependency_pairs(first.dependencies)) {
            result.diagnostics.emplace_back(
                Severity::Error, Stage::Internal,
                "--bundle-merge: '" + bundle_dirs[i].string() + "' depends on [" + describe_dependencies(s.dependencies) +
                    "] but '" + bundle_dirs[0].string() + "' on [" + describe_dependencies(first.dependencies) +
                    "] -- inputs must be the same producer build, differing only in --target and the backend");
            result.exit_code = 1;
            return result;
        }
        for (const char* sub : {"interfaces", "include"}) {
            if (!trees_byte_identical(bundle_dirs[0] / sub, bundle_dirs[i] / sub)) {
                result.diagnostics.emplace_back(
                    Severity::Error, Stage::Internal,
                    "--bundle-merge: '" + std::string(sub) + "/' differs between '" + bundle_dirs[0].string() +
                        "' and '" + bundle_dirs[i].string() +
                        "' -- inputs must be the same producer build, differing only in --target");
                result.exit_code = 1;
                return result;
            }
        }
    }

    // `-o` is the parent directory, as for `--emit library`: the merged bundle keeps the canonical name.
    fs::path out_dir =
        extended_path(fs::path(config.output) / (first.name + "-" + first.version + "+" + first.flavor + ".natpylib"));
    std::error_code ec;
    fs::create_directories(out_dir, ec);
    if (!copy_tree_union(bundle_dirs[0] / "interfaces", out_dir / "interfaces", result.diagnostics) ||
        !copy_tree_union(bundle_dirs[0] / "include", out_dir / "include", result.diagnostics)) {
        result.exit_code = 1;
        return result;
    }
    bool embeds_source = false;
    std::vector<BundleManifestSummary::Target> merged_targets;
    std::set<std::string> seen_targets;
    for (std::size_t i = 0; i < bundle_dirs.size(); ++i) {
        if (!copy_tree_union(bundle_dirs[i] / "lib", out_dir / "lib", result.diagnostics)) {
            result.exit_code = 1;
            return result;
        }
        if (summaries[i].embeds_source) {
            embeds_source = true;
            if (!copy_tree_union(bundle_dirs[i] / "src", out_dir / "src", result.diagnostics)) {
                result.exit_code = 1;
                return result;
            }
        }
        for (const auto& t : summaries[i].targets) {
            std::string key = t.platform + "/" + t.backend;
            if (seen_targets.insert(key).second) merged_targets.push_back(t);
        }
    }

    std::ofstream manifest_file(out_dir / "natpylib-manifest.json", std::ios::binary);
    if (!manifest_file) {
        result.diagnostics.emplace_back(Severity::Error, Stage::Internal,
                                         "--bundle-merge: failed to write '" +
                                             (out_dir / "natpylib-manifest.json").string() + "'");
        result.exit_code = 1;
        return result;
    }
    // Each slot keeps the link list and the export flags of the bundle it came from.
    std::ostringstream targets_json;
    bool any_compile_exports = false;
    for (std::size_t i = 0; i < merged_targets.size(); ++i) {
        if (i > 0) targets_json << ",";
        any_compile_exports = any_compile_exports || merged_targets[i].exports.has_compile_exports();
        targets_json << "\n    "
                     << manifest_target_json(merged_targets[i].platform, merged_targets[i].backend,
                                             merged_targets[i].link, merged_targets[i].exports,
                                             merged_targets[i].runtime, merged_targets[i].debug);
    }
    manifest_file << "{\n"
                  << "  \"schema_version\": " << manifest_schema_version(any_compile_exports, first.compat.shared)
                  << ",\n"
                  << "  \"name\": " << json_quoted(first.name) << ",\n"
                  << "  \"version\": " << json_quoted(first.version) << ",\n"
                  << "  \"flavor\": " << json_quoted(first.flavor) << ",\n"
                  << (first.headers_fingerprint.empty()
                          ? std::string()
                          : "  \"headers_fingerprint\": " + json_quoted(first.headers_fingerprint) + ",\n")
                  << manifest_distribution_json(first.distribution)
                  << manifest_dependencies_json(first.dependencies)
                  << "  \"natpy_compiler_version\": " << json_quoted(first.natpy_compiler_version) << ",\n"
                  << "  \"abi_epoch\": " << first.abi_epoch << ",\n"
                  << "  \"embeds_source\": " << (embeds_source ? "true" : "false") << ",\n"
                  << "  \"compat\": " << compat_to_json(first.compat) << ",\n"
                  << "  \"traits\": " << traits_to_json(first.traits) << ",\n"
                  << "  \"modules\": [" << first.modules_json << "\n  ],\n"
                  << "  \"targets\": [" << targets_json.str() << "\n  ]\n"
                  << "}\n";

    verbose_log(config, "--bundle-merge: merged " + std::to_string(bundle_dirs.size()) + " bundle(s) -> " +
                             out_dir.string() + " (" + std::to_string(merged_targets.size()) + " target(s))");
    return result;
}

// Usage errors in the native-build inputs (--extra-source, --link-input / --native-archive, --embed-source), found
// before any pipeline stage runs so that a mistake costs no compile. Returns false, with the reasons in `diagnostics`,
// when the run has to end with exit code 2. A run that stops before the backend (--check, -c) reads none
// of these files and builds with no toolchain, so only what the command line states is checked then.
bool validate_native_build_inputs(const natpy::cli::Config& config, natpy::diagnostics::DiagnosticSink& diagnostics) {
    bool ok = true;
    auto refuse = [&](const std::string& message) {
        diagnostics.emplace_back(Severity::Error, Stage::Internal, message);
        ok = false;
    };
    const bool builds = !config.check_only && !config.compile_only;
    const bool vcxproj = !config.emit_vcxproj.empty();
    const bool library = config.emit == "library";
    auto exists = [](const std::string& path) {
        std::error_code ec;
        return fs::exists(extended_path(fs::path(path)), ec);
    };

    std::vector<std::string> link_inputs = config.native_archives;
    link_inputs.insert(link_inputs.end(), config.link_inputs.begin(), config.link_inputs.end());

    for (const std::string& source : config.extra_sources) {
        if (!natpy::backend::source_language_for_path(source).has_value()) {
            refuse("--extra-source '" + source +
                   "' has an unsupported extension (expected .c, .cpp, .cc, .cxx, .c++, .m or .mm)");
        } else if (builds && !exists(source)) {
            refuse("--extra-source '" + source + "': no such file");
        }
    }

    // A shared library links every input into itself; a static bundle ships its archives in the slot and refuses a
    // shared library, which it has no way to deploy.
    const bool shared_library = config.linkage == "shared" && (library || config.emit == "shared");
    std::vector<std::string> archives;  // the link inputs a static library copies into its slot
    for (const std::string& input : link_inputs) {
        if (library && !shared_library) {
            const LinkInputKind kind = classify_link_input(input);
            if (kind != LinkInputKind::Archive && kind != LinkInputKind::Object) {
                refuse(rejected_library_link_input_message(input, kind));
                continue;
            }
            if (kind == LinkInputKind::Archive) archives.push_back(input);
        }
        if (builds && !exists(input)) refuse("link input '" + input + "': no such file");
    }
    if (const auto collision = find_file_name_collision(archives)) {
        refuse("link inputs '" + collision->first + "' and '" + collision->second +
               "' have the same file name, and a bundle's slot holds one file per name");
    }
    // Run-time files go beside a program or shared library, or into a shared bundle's slot: one file per name.
    if (!config.runtime_files.empty() && (config.emit == "static" || (library && !shared_library))) {
        refuse("--runtime-file needs an output that loads it: a program or a shared library (--linkage shared); a "
               "static library bundle cannot deploy it");
    }
    for (const std::string& file : config.runtime_files) {
        if (builds && !exists(file)) refuse("--runtime-file '" + file + "': no such file");
    }
    if (const auto collision = find_file_name_collision(config.runtime_files)) {
        refuse("run-time files '" + collision->first + "' and '" + collision->second +
               "' have the same file name, and both would be placed in one directory");
    }

    // The embedded-source fallback recompiles only the emitted .cpp files of a bundle (library-bundles.md §5.5), so
    // it would silently drop everything else the bundle links.
    if (library && config.embed_source && (!config.extra_sources.empty() || !link_inputs.empty())) {
        refuse("--embed-source cannot be combined with --extra-source, --link-input or --native-archive: the "
               "embedded-source fallback recompiles only the emitted C++ of the bundle's modules");
    }

    // The compile settings a library exports (library-bundles.md §5.2): checked wherever a library is configured, so
    // `--check` finds a mistake as well. A non-library emit ignores them, as it ignores --export-ldflags.
    if (library && !config.compile_only) {
        const std::string subject = config.lib_name.empty() ? std::string("the library") : "library '" + config.lib_name + "'";
        for (const std::string& definition : config.export_defines) {
            if (!cli::is_macro_name(cli::define_name(definition))) {
                refuse("exported define '" + definition + "': the name must match [A-Za-z_][A-Za-z0-9_]*");
            }
        }
        for (const std::string& dir : config.export_include_dirs) {
            if (is_relative_literal_include_dir(dir)) {
                refuse("exported include directory '" + dir + "' of " + subject + " is a relative path: a consumer would "
                       "resolve it against its own working directory; write ${NAME}/include, so the consumer's environment "
                       "supplies the location");
            }
        }
        const std::pair<const char*, const std::vector<std::string>*> settings[] = {
            {"ccflag", &config.export_ccflags}, {"define", &config.export_defines},
            {"include directory", &config.export_include_dirs}};
        for (const auto& [kind, values] : settings) {
            for (const std::string& value : *values) {
                if (!looks_like_literal_absolute_path(value)) continue;
                const std::string message = "exported " + std::string(kind) + " '" + value + "' of " + subject +
                                            " holds an absolute path of this machine, which a consumer's machine does not "
                                            "share; write it as ${NAME}/..., so the consumer's environment supplies it";
                if (config.strict_exports) {
                    refuse(message + " (--strict-exports)");
                } else {
                    diagnostics.emplace_back(Severity::Warning, Stage::Internal, message);
                }
            }
        }
    }

    // cl.exe has no Objective-C front end. The toolchain decides, not the flag alone: --windows-toolchain means
    // nothing off Windows, and an explicit --cxx / --cc is classified by its own name (resolve_toolchain).
    if (builds && !vcxproj) {
        std::map<std::string, bool> msvc_by_compiler;
        for (const std::string& source : config.extra_sources) {
            const std::optional<natpy::backend::SourceLanguage> language = natpy::backend::source_language_for_path(source);
            if (!language.has_value() || (*language != natpy::backend::SourceLanguage::ObjC &&
                                          *language != natpy::backend::SourceLanguage::ObjCxx)) {
                continue;
            }
            const std::string& compiler = extra_source_compiler(config, *language);
            auto known = msvc_by_compiler.find(compiler);
            if (known == msvc_by_compiler.end()) {
                natpy::backend::CxxInvokeRequest probe;
                probe.cxx = compiler;
                probe.verbose = config.verbose;
                probe.windows_toolchain = parse_windows_toolchain(config);
                known = msvc_by_compiler
                            .emplace(compiler, natpy::backend::resolve_toolchain(probe).compiler_type ==
                                                   natpy::backend::CompilerType::MSVC)
                            .first;
            }
            if (known->second) {
                refuse("--extra-source '" + source +
                       "': Objective-C sources need a Clang or GCC toolchain, and this build uses MSVC (cl.exe)");
            }
        }
    }
    return ok;
}

// The `#line` directives that return to the generated file after a function body name it relative to out_dir
// (resolve_line_directive_resets); a Visual Studio build needs the absolute path its debugger can open.
std::string absolute_line_resets(const std::string& text, const std::string& relative, const std::string& absolute) {
    const std::string from = " \"" + natpy::codegen::escape_line_directive_path(relative) + "\"";
    const std::string to =
        " \"" + natpy::codegen::escape_line_directive_path(fs::absolute(absolute).lexically_normal().string()) + "\"";
    std::string out;
    out.reserve(text.size());
    std::size_t pos = 0;
    while (pos < text.size()) {
        std::size_t end = text.find('\n', pos);
        if (end == std::string::npos) end = text.size();
        std::string line = text.substr(pos, end - pos);
        if (line.rfind("#line ", 0) == 0 && line.size() >= from.size() &&
            line.compare(line.size() - from.size(), from.size(), from) == 0) {
            line.replace(line.size() - from.size(), from.size(), to);
        }
        out += line;
        if (end < text.size()) out += '\n';
        pos = end + 1;
    }
    return out;
}

// What S7 hands to the Visual Studio project writer: the requests it would have spawned cl.exe with.
struct VsProjectInputs {
    const natpy::cli::Config& config;
    const std::string& executable_path;
    const std::string& out_dir;
    natpy::backend::EmitKind emit_kind;
    const natpy::backend::CxxInvokeRequest& req;                     // the build's C++ compile settings
    const std::vector<natpy::backend::CxxInvokeRequest>& compiles;   // one per translation unit
    const std::vector<std::string>& compiled;                        // their objects, as natpy names them
    const natpy::backend::CxxInvokeRequest& link;
    const std::string& pch_header_path;
    const std::vector<std::string>& emitted_modules;
    const std::map<std::string, natpy::discovery::ModuleEntry>& modules;
};

std::string absolute_string(const std::string& path) {
    if (path.empty()) return path;
    std::error_code ec;
    const fs::path absolute = fs::absolute(fs::path(path), ec);
    return ec ? path : absolute.lexically_normal().string();
}

// MSBuild resolves a relative path against the project's directory, not natpy's working directory.
std::vector<std::string> absolute_files(const std::vector<std::string>& paths) {
    std::vector<std::string> out;
    for (const std::string& path : paths) out.push_back(absolute_string(path));
    return out;
}

// The object of a translation unit inside the project's IntDir: its path below out_dir, as natpy names it, with
// cl.exe's extension; two modules named `__init__` in different packages never share one.
std::string object_in_int_dir(const std::string& object, const std::string& out_dir) {
    fs::path rel = fs::path(object).lexically_relative(fs::path(out_dir));
    if (rel.empty() || rel.string().rfind("..", 0) == 0) rel = fs::path(object).filename();
    rel.replace_extension(".obj");
    return rel.string();
}

std::string vs_project_name(const natpy::cli::Config& config) {
    if (!config.vs_project_name.empty()) return config.vs_project_name;
    if (!config.lib_name.empty()) return config.lib_name;
    if (!config.main_module.empty()) {
        const std::size_t dot = config.main_module.rfind('.');
        return dot == std::string::npos ? config.main_module : config.main_module.substr(dot + 1);
    }
    return "natpy";
}

// Records this build as one configuration of the project in --emit-vcxproj's directory and renders the project
// files from every configuration recorded there (visual-studio.md §4). Returns an error message, or empty.
std::string write_visual_studio_project(const VsProjectInputs& in, natpy::diagnostics::DiagnosticSink& diagnostics,
                                        std::string& project_path) {
    namespace vs = natpy::backend::vs;
    const natpy::cli::Config& config = in.config;
    const std::string dir = absolute_string(config.emit_vcxproj);
    const std::string name = vs_project_name(config);
    const std::string out_dir = absolute_string(in.out_dir);

    vs::Configuration c;
    c.name = config.vs_config_name.empty() ? "natpy" : config.vs_config_name;
    c.platform = config.vs_platform.empty() ? vs::platform_for_target(config.target) : config.vs_platform;
    // clang-cl projects build with the ClangCL toolset of whichever Visual Studio opens them; --vs-version still
    // picks the solution's format.
    const bool clang_cl = config.windows_toolchain == "clang-cl";
    std::string toolset_note;
    c.toolset = clang_cl ? vs::kClangClToolset : vs::toolset_for_version(config.vs_version, &toolset_note);
    if (!toolset_note.empty()) diagnostics.emplace_back(Severity::Note, Stage::Backend, toolset_note);
    c.int_dir = (fs::path(out_dir) / "__msbuild__" / c.name).string() + "/";
    c.generated_root = out_dir;
    if (in.emit_kind == natpy::backend::EmitKind::Shared) {
        c.configuration_type = "DynamicLibrary";
        c.output = absolute_string(in.link.output);
    } else if (in.emit_kind == natpy::backend::EmitKind::Static) {
        // A library variant compiles and archives its modules; the bundle itself is natpy's own build's to make.
        c.configuration_type = "StaticLibrary";
        const std::string lib_dir = config.output.empty() || config.emit == "library"
                                        ? (config.output.empty() ? c.int_dir : absolute_string(config.output))
                                        : fs::path(absolute_string(config.output)).parent_path().string();
        c.output = config.emit != "library" && !config.output.empty()
                       ? absolute_string(config.output)
                       : (fs::path(lib_dir) / (name + ".lib")).lexically_normal().string();
    } else {
        c.configuration_type = "Application";
        c.output = absolute_string(in.link.output);
    }
    // cl.exe's /Fe adds the extension a name lacks (an `-o` for a console target has none); MSBuild needs it spelled.
    if (fs::path(c.output).extension().empty() && c.configuration_type != "StaticLibrary") {
        c.output += c.configuration_type == "DynamicLibrary" ? ".dll" : ".exe";
    }

    natpy::backend::CxxInvokeRequest base_req = in.req;
    base_req.emit_kind = natpy::backend::EmitKind::Object;
    base_req.include_dirs = absolute_files(base_req.include_dirs);
    c.base = vs::classify_compile(base_req, clang_cl);
    c.pch_header = in.req.msvc_pch_header;
    if (!c.pch_header.empty()) {
        vs::Unit pch;
        pch.source = absolute_string(in.pch_header_path + ".cpp");
        pch.object = "natpy_pch.obj";
        pch.cl = c.base;
        pch.pch_create = true;
        c.units.push_back(std::move(pch));
    }
    for (std::size_t i = 0; i < in.compiles.size(); ++i) {
        natpy::backend::CxxInvokeRequest compile = in.compiles[i];
        compile.include_dirs = absolute_files(compile.include_dirs);
        vs::Unit unit;
        unit.source = absolute_string(compile.source_files.empty() ? std::string() : compile.source_files.front());
        unit.object = object_in_int_dir(absolute_string(compile.output), out_dir);
        unit.cl = vs::classify_compile(compile, clang_cl);
        c.units.push_back(std::move(unit));
    }
    c.link = vs::classify_link(in.link, in.compiled, clang_cl);
    // A bare library name (`kernel32.lib`) is searched for on the library path, a path names a file.
    for (std::string& dependency : c.link.dependencies) {
        if (dependency.find_first_of("/\\") != std::string::npos) dependency = absolute_string(dependency);
    }
    c.link.library_dirs = absolute_files(c.link.library_dirs);

    for (const std::string& dotted_name : in.emitted_modules) {
        c.headers.push_back((fs::path(out_dir) / natpy::codegen::module_header_relpath(dotted_name)).string());
        const auto module = in.modules.find(dotted_name);
        if (module == in.modules.end()) continue;
        std::string rel = dotted_name;
        std::replace(rel.begin(), rel.end(), '.', '/');
        if (fs::path(module->second.file_path).filename() == "__init__.py") rel += "/__init__";
        c.python_sources.emplace_back(absolute_string(module->second.file_path), rel + ".py");
    }

    c.debug_dir = absolute_string(config.vs_debug_dir.empty() ? fs::current_path().string() : config.vs_debug_dir);
    c.debug_args = config.vs_debug_args;
    for (const std::string& entry : config.vs_debug_env) {
        const std::size_t eq = entry.find('=');
        std::string var = entry.substr(0, eq);
        std::transform(var.begin(), var.end(), var.begin(), [](unsigned char ch) { return std::toupper(ch); });
        const std::string text = eq == std::string::npos ? std::string() : entry.substr(eq + 1);
        std::vector<std::string> parts;
        for (std::size_t pos = 0; pos <= text.size();) {
            const std::size_t end = std::min(text.find(';', pos), text.size());
            if (end > pos) parts.push_back(text.substr(pos, end - pos));
            pos = end + 1;
        }
        // The compiler and linker search paths of the environment become MSBuild's own; PATH serves both the tools
        // and the program being debugged.
        if (var == "INCLUDE") {
            c.include_path.insert(c.include_path.end(), parts.begin(), parts.end());
        } else if (var == "LIB") {
            c.library_path.insert(c.library_path.end(), parts.begin(), parts.end());
        } else {
            if (var == "PATH") c.executable_path.insert(c.executable_path.end(), parts.begin(), parts.end());
            c.debug_env.push_back(entry);
        }
    }
    c.game_config = absolute_string(config.vs_game_config);
    if (!config.vs_game_config.empty() && c.platform.rfind("Gaming.", 0) != 0) {
        diagnostics.emplace_back(Severity::Warning, Stage::Backend,
                                 "--vs-game-config applies to the GDK's Gaming.* platforms, not '" + c.platform + "'");
    }
    if (c.game_config.empty() && c.platform.rfind("Gaming.Xbox.", 0) == 0 &&
        in.emit_kind == natpy::backend::EmitKind::Binary) {
        diagnostics.emplace_back(Severity::Warning, Stage::Backend,
                                 "configuration '" + c.name + "' (" + c.platform +
                                     ") has no MicrosoftGame.config (--vs-game-config): it builds, but cannot deploy "
                                     "to a console");
    }
    c.gdk_edition = config.vs_gdk_edition;

    // Regeneration (visual-studio.md §6): project mode names its own command; a classic run reruns itself.
    const std::string exe = absolute_string(in.executable_path);
    if (!config.vs_regen.empty()) {
        c.regen_argv = {exe, "@" + absolute_string(config.vs_regen)};
    } else {
        const fs::path rsp = fs::path(dir) / "natpy" / (c.name + ".rsp");
        std::vector<std::string> tokens;
        for (std::size_t i = 0; i < config.invocation.size(); ++i) {
            if ((config.invocation[i] == "--error-format" || config.invocation[i] == "--color") &&
                i + 1 < config.invocation.size()) {
                ++i;
                continue;
            }
            tokens.push_back(config.invocation[i]);
        }
        // MSBuild lists diagnostics in its canonical form only, and its output window shows plain text.
        tokens.insert(tokens.begin(), {"--error-format", "msvc"});
        try {
            natpy::codegen::write_if_changed(rsp.string(), natpy::cli::format_response_file(tokens));
        } catch (const std::exception& e) {
            return std::string("cannot write the regeneration command: ") + e.what();
        }
        c.regen_argv = {exe, "@" + rsp.string()};
    }
    c.regen_dir = fs::current_path().string();

    project_path = (fs::path(dir) / (name + ".vcxproj")).string();
    return vs::write_project(dir, name, c);
}

// What `--emit-vcxproj` needs (visual-studio.md §1): a Visual Studio project carries the classic MSVC build, so the
// run must reach S7 with cl.exe -- or, for the ClangCL toolset, clang-cl.exe, which reads the same command line -- as
// the toolchain, on any host: writing the project spawns no compiler.
bool validate_vcxproj_request(const natpy::cli::Config& config, natpy::diagnostics::DiagnosticSink& diagnostics) {
    if (config.emit_vcxproj.empty()) return true;
    std::vector<std::string> reasons;
    if (config.check_only) reasons.push_back("--emit-vcxproj cannot be combined with --check");
    if (config.compile_only) reasons.push_back("--emit-vcxproj cannot be combined with -c / --emit cpp");
    if (config.emit != "binary" && config.emit != "shared" && config.emit != "static" && config.emit != "library") {
        reasons.push_back("--emit-vcxproj cannot be combined with --emit " + config.emit);
    }
    const bool clang_cl = config.windows_toolchain == "clang-cl";
    if (config.windows_toolchain != "msvc" && !clang_cl) {
        reasons.push_back("--emit-vcxproj writes an MSVC project: it needs --windows-toolchain msvc or clang-cl");
    }
    if (clang_cl && !config.cxx.empty()) {
        reasons.push_back("--emit-vcxproj writes a ClangCL project, which builds with Visual Studio's clang-cl: --cxx '" +
                          config.cxx + "' cannot be used");
    } else if (!config.cxx.empty() && fs::path(config.cxx).stem().string() != "cl") {
        reasons.push_back("--emit-vcxproj writes an MSVC project: --cxx '" + config.cxx + "' is not cl.exe");
    }
    for (const std::string& source : config.extra_sources) {
        const std::optional<natpy::backend::SourceLanguage> language = natpy::backend::source_language_for_path(source);
        if (language == natpy::backend::SourceLanguage::ObjC || language == natpy::backend::SourceLanguage::ObjCxx) {
            reasons.push_back("--extra-source '" + source +
                              "': Objective-C sources need a Clang or GCC toolchain, and a Visual Studio project uses "
                              "MSVC (cl.exe)");
        }
    }
    for (const std::string& sanitizer : config.sanitizers) {
        if (sanitizer != "address" && !(clang_cl && sanitizer == "undefined")) {
            reasons.push_back((clang_cl ? "clang-cl" : "MSVC") + std::string(" supports only -fsanitize=address") +
                              (clang_cl ? " and undefined" : "") + ", not '" + sanitizer + "'");
        }
    }
    for (const std::string& reason : reasons) diagnostics.emplace_back(Severity::Error, Stage::Internal, reason);
    return reasons.empty();
}

// A shared library was linked against its dependencies' shared libraries, so it runs only with those exact ones
// (shared-libraries.md I4): for each one the build links (`linked_names`, null = all), every recorded dependency must
// be loaded, at the recorded version and with the headers it was compiled against. False, with the error, otherwise.
bool check_shared_dependency_pins(const std::vector<LoadedLibraryBundle>& loaded_bundles,
                                  const std::set<std::string>* linked_names, RunResult& result) {
    for (const LoadedLibraryBundle& bundle : loaded_bundles) {
        if (!bundle.shared || bundle.interface_only) continue;
        if (linked_names != nullptr && !bundle.name.empty() && linked_names->count(bundle.name) == 0) continue;
        for (std::size_t i = 0; i < bundle.dependency_names.size(); ++i) {
            const std::string& name = bundle.dependency_names[i];
            const std::string& version = bundle.dependency_versions[i];
            const std::string& headers = bundle.dependency_headers[i];
            const auto dependency = std::find_if(loaded_bundles.begin(), loaded_bundles.end(),
                                                 [&](const LoadedLibraryBundle& b) { return b.name == name; });
            std::string refusal;
            if (dependency == loaded_bundles.end()) {
                refusal = "shared library '" + bundle.name + "' " + bundle.version + " was linked against '" + name +
                          "' " + version + ", which this build does not link";
            } else if ((!version.empty() && dependency->version != version) ||
                       (!headers.empty() && dependency->headers_fingerprint != headers)) {
                refusal = "shared library '" + bundle.name + "' " + bundle.version + " was linked against '" + name +
                          "' " + version + ", but this build links " +
                          (dependency->version != version ? dependency->version : "a rebuild with other headers") +
                          " (" + dependency->bundle_dir + "): a shared library runs only with the dependencies it was "
                          "built against";
            }
            if (!refusal.empty()) {
                result.diagnostics.emplace_back(Severity::Error, Stage::Internal, refusal);
                result.exit_code = 1;
                return false;
            }
        }
    }
    return true;
}

// The bundles a build uses, in link order (library-bundles.md §5.2): every explicit --lib, then the bundles found by
// --lib-search and --venv, then the implicit stdlib, each loaded and checked. An `interface_only` build accepts any
// flavor of a searched bundle; a static
// `library_emit` checks no explicit bundle either. `stdlib_index` is the stdlib's position, the last one, when the
// build registers it. False, with the errors and exit code in `result`, when one fails.
bool load_build_bundles(const natpy::cli::Config& config, const std::string& executable_path,
                        const std::string& install_prefix, bool interface_only, bool static_library_emit,
                        std::vector<LoadedLibraryBundle>& loaded_bundles, std::optional<std::size_t>& stdlib_index,
                        RunResult& result) {
    // The slot of every bundle the build links, and the `<target>` directory of a virtual environment's bundles.
    const std::string slot_target =
        !config.target.empty() ? config.target : host_triple(parse_windows_toolchain(config));
    SearchRequest search;
    search.search_dirs = config.lib_search;
    if (!config.venv.empty()) {
        search.search_dirs.push_back((fs::path(config.venv) / "lib" / "natpy" / "bundles" / slot_target).string());
    }
    search.explicit_libs = config.lib_paths;
    search.target = slot_target;
    search.build_flavor = flavor_id(config);
    search.lib_flavors = config.lib_flavors;
    search.interface_only = interface_only;
    search.use_stdlib = !config.no_stdlib;
    search.stdlib_flavor = config.stdlib_flavor;
    search.compiler_version = natpy::package::version_from_git_describe(config.version).value_or(config.version);
    if (!config.no_stdlib) {
        std::vector<std::string> tried;
        search.fixed_stdlib_dir =
            resolve_stdlib_bundle_root(executable_path, install_prefix, slot_target, search.venv_stdlib_dir, tried);
        if (search.fixed_stdlib_dir.empty() && search.venv_stdlib_dir.empty() && search.search_dirs.empty()) {
            std::string where;
            for (const std::string& t : tried) where += (where.empty() ? "" : ", ") + t;
            result.diagnostics.emplace_back(Severity::Error, Stage::Internal,
                                             "no stdlib bundles found (looked in: " + where +
                                                 "); build the stdlib bundle or pass --no-stdlib --lib <bundle>");
            result.exit_code = 1;
            return false;
        }
    }
    SearchResult found = select_bundles(search);
    const bool search_ok = found.ok();
    for (Diagnostic& diagnostic : found.diagnostics) result.diagnostics.push_back(std::move(diagnostic));
    if (!search_ok) {
        result.exit_code = 1;
        return false;
    }
    for (size_t lib_index = 0; lib_index < found.lib_dirs.size(); ++lib_index) {
        const std::string& lib_path = found.lib_dirs[lib_index];
        verbose_log(config, "S0: loading library bundle " + lib_path);
        // An explicit --lib is checked for its slot and compatibility whenever the build can link it -- also by
        // --check and -c; a library build links none of its bundles. Every other bundle is checked only when the
        // build links.
        const bool explicit_lib = lib_index < config.lib_paths.size();
        const bool enforce_link = explicit_lib ? !static_library_emit : !interface_only;
        std::optional<LoadedLibraryBundle> bundle =
            load_library_bundle(lib_path, config, result.diagnostics, enforce_link);
        if (!bundle.has_value()) {
            result.exit_code = 1;
            return false;
        }
        loaded_bundles.push_back(std::move(*bundle));
    }
    if (found.stdlib.has_value() && !loaded_bundles.empty()) stdlib_index = loaded_bundles.size() - 1;

    return true;
}

}  // namespace

// `cold_front_end` forces S4-S5.5 over every module even when a build state could be reused: an incremental front
// end that meets anything it cannot reuse exactly -- a diagnostic, a changed address-taken set -- runs the build again
// this way, so its diagnostics and output are the ones a cold build gives.
static RunResult run_with(const natpy::cli::Config& config, const std::string& executable_path, bool cold_front_end) {
    // --bundle-merge (library-bundles.md §5.4a) is a wholly distinct mode:
    // no module discovery, no S1-S7 pipeline, no toolchain resolution.
    if (config.bundle_merge) {
        return run_bundle_merge(config);
    }

    RunResult result;
    if (config.emit == "library" && config.lib_name.empty()) {
        result.diagnostics.emplace_back(Severity::Error, Stage::Internal,
                                         "--emit library requires --lib-name <name> (and optionally --lib-version)");
        result.exit_code = 2;
        return result;
    }
    if (config.linkage == "shared") {
        // shared-libraries.md: a shared library's headers name it (NATPY_API_<lib>) and so do its entry points.
        std::string refusal;
        if (config.emit == "shared" && config.lib_name.empty()) {
            refusal = "--emit shared requires --lib-name <name>: it names the library's export macro and entry points";
        } else if (!config.lib_name.empty() && !cli::is_macro_name(config.lib_name)) {
            // Its symbols, macros and files are named after it, so `a-b` and `a_b` would collide.
            refusal = "--lib-name '" + config.lib_name + "' of a shared library must be an identifier "
                      "([A-Za-z_][A-Za-z0-9_]*): its export macro, entry points and file names are named after it";
        } else if (config.emit == "library" && config.embed_source) {
            refusal = "--embed-source cannot be combined with --linkage shared: a consumer compiling the embedded "
                      "sources would hold a second copy of the library's state (shared-libraries.md I4)";
        } else if (const auto why = shared_linkage_unsupported(
                       !config.target.empty() ? config.target : host_triple(parse_windows_toolchain(config)))) {
            refusal = *why;
        } else if (config.emit == "shared" && !config.output.empty()) {
            // A framework exactly where an app can embed only frameworks (shared-libraries.md §3e).
            const std::string target =
                !config.target.empty() ? config.target : host_triple(parse_windows_toolchain(config));
            const bool embedded = apple_embedded_target(target);
            const std::string name = fs::path(config.output).lexically_normal().filename().string();
            if (embedded && !is_framework_name(name)) {
                refusal = "-o '" + config.output + "': a shared library for '" + target + "' is a framework, so -o "
                          "names its directory, <name>.framework (shared-libraries.md §3e)";
            } else if (!embedded && is_framework_name(name)) {
                refusal = "-o '" + config.output + "' names a framework, which only an iOS, tvOS, watchOS or "
                          "visionOS shared library is (shared-libraries.md §3e)";
            }
        }
        if (!refusal.empty()) {
            result.diagnostics.emplace_back(Severity::Error, Stage::Internal, refusal);
            result.exit_code = 2;
            return result;
        }
    }
    if (!validate_native_build_inputs(config, result.diagnostics) || !validate_vcxproj_request(config, result.diagnostics)) {
        result.exit_code = 2;
        return result;
    }
#if defined(_WIN32)
    if (parse_windows_toolchain(config) == natpy::backend::WindowsToolchain::Msvc) {
        for (const std::string& sanitizer : config.sanitizers) {
            if (sanitizer != "address") {
                result.diagnostics.emplace_back(
                    Severity::Error, Stage::Internal,
                    "MSVC supports only -fsanitize=address, not '" + sanitizer + "'");
                result.exit_code = 2;
                return result;
            }
        }
    }
    if (parse_windows_toolchain(config) == natpy::backend::WindowsToolchain::ClangCl) {
        // LLVM has no ThreadSanitizer for the MSVC target; address and undefined work as on LLVM-mingw.
        for (const std::string& sanitizer : config.sanitizers) {
            if (sanitizer == "thread") {
                result.diagnostics.emplace_back(Severity::Error, Stage::Internal,
                                                 "clang-cl has no -fsanitize=thread (no ThreadSanitizer for the "
                                                 "MSVC target); use address or undefined");
                result.exit_code = 2;
                return result;
            }
        }
        // clang-cl is driven through clang++ (the same compiler, GNU-style command lines), and a clang-cl.exe
        // given as --cxx would be handed options it does not take.
        std::string name = fs::path(config.cxx).filename().string();
        std::transform(name.begin(), name.end(), name.begin(),
                       [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
        if (name == "clang-cl" || name == "clang-cl.exe") {
            const fs::path sibling = fs::path(config.cxx).parent_path() / "clang++.exe";
            result.diagnostics.emplace_back(Severity::Error, Stage::Internal,
                                             "--windows-toolchain clang-cl drives clang++ (the same compiler with "
                                             "GNU-style options), not clang-cl.exe: pass --cxx " +
                                                 sibling.string() + " or leave --cxx out to autodetect it");
            result.exit_code = 2;
            return result;
        }
    }
#endif
    const std::size_t jobs = resolve_job_count(config.jobs);

    verbose_log(config, "S0: module discovery started");

    // Resolved once up front (used by S0's stdlib-source lookup below and by
    // the prebuilt-artifact lookups further down) so a packaged/relocated
    // install only pays the filesystem-probe cost once. bootstrap_home_prefix
    // redirects a packaged/installed prefix to a per-user, always-writable
    // cache_root_dir()-based cache the first time it's seen (see its comment
    // above) -- every install_prefix-based lookup below transparently
    // benefits since it's reassigned in place.
    std::string install_prefix = resolve_install_prefix(executable_path);
    install_prefix = bootstrap_home_prefix(install_prefix, config.version);

    // S0 -- Discovery over the explicit -I roots and inputs. The stdlib is not discovered from source: it is an
    // ordinary `.natpylib` bundle (library-bundles.md §4a) registered below, after every explicit --lib so a
    // project or another bundle can shadow a stdlib module by name.
    const std::vector<std::string>& effective_source_paths = config.source_paths;
    const std::vector<std::string>& effective_inputs = config.inputs;
    if (config.no_stdlib && !config.stdlib_flavor.empty()) {
        result.diagnostics.emplace_back(Severity::Error, Stage::Internal,
                                         "--stdlib-flavor has no meaning with --no-stdlib (no implicit stdlib)");
        result.exit_code = 2;
        return result;
    }
    // Which bundles the build uses (library-bundles.md §5.2): every explicit --lib, then the bundles found by
    // --lib-search and --venv, then the implicit stdlib. --check and -c need only interfaces and headers, which
    // every flavor carries identically, and --emit library archives its own modules without linking its
    // dependencies: those three read no archive, so they accept any flavor of a searched bundle or of the stdlib and
    // an --emit library loads even its explicit bundles interface-only. Everything that links needs each bundle's
    // flavor, slot and compatibility.
    const bool library_emit = config.emit == "library";
    // A shared library links its dependencies like a program does; a static library archives only its own modules.
    const bool static_library_emit = library_emit && config.linkage != "shared";
    const bool interface_only = config.check_only || config.compile_only || static_library_emit;
    std::vector<LoadedLibraryBundle> loaded_bundles;
    // The stdlib is the last library of a build that registers it (bundle_search.h).
    std::optional<std::size_t> stdlib_index;
    if (!load_build_bundles(config, executable_path, install_prefix, interface_only, static_library_emit,
                            loaded_bundles, stdlib_index, result)) {
        return result;
    }
    std::map<std::string, natpy::discovery::ModuleEntry> modules =
        natpy::discovery::discover_modules(effective_source_paths, effective_inputs);
    // A Visual Studio project compiles from its own directory, and its debugger resolves a `#line` path against
    // nothing else, so the `.py` files (and the diagnostics about them) are named by absolute path there.
    if (!config.emit_vcxproj.empty()) {
        for (auto& [dotted_name, entry] : modules) entry.display_path = entry.file_path;
    }

    verbose_log(config, "S0: discovered " + std::to_string(modules.size()) + " module(s)");
    for (const auto& [dotted_name, entry] : modules) {
        verbose_log(config, "  module: " + dotted_name + " -> " + entry.file_path);
    }

    // Library bundles (library-bundles.md §5.2, --lib). A bundle module never
    // goes through discovery/S1/S2 at all -- its ResolvedInterface is loaded
    // directly from a `.ntpi` file, standing in for the whole S1->S4 chain.
    // `library_resolved_interfaces` is merged into `resolved_interfaces`
    // right before the S4 wave loop starts (below), and
    // `library_module_names` is passed to build_import_graph so a project
    // module's `import <bundle module>` is accepted without an `outlines`
    // entry.
    std::map<std::string, ResolvedInterface> library_resolved_interfaces;
    std::set<std::string> library_module_names;
    for (std::size_t bi = 0; bi < loaded_bundles.size(); ++bi) {
        const LoadedLibraryBundle& bundle = loaded_bundles[bi];
        const bool stdlib_bundle =
            (stdlib_index.has_value() && *stdlib_index == bi) || bundle.name == "natpy_stdlib";
        for (const auto& [dotted_name, iface] : bundle.interfaces) {
            library_module_names.insert(dotted_name);
            auto [it, inserted] = library_resolved_interfaces.emplace(dotted_name, iface);
            if (inserted) it->second.from_stdlib = stdlib_bundle;
        }
    }

    if (modules.empty()) {
        result.diagnostics.emplace_back(
            Severity::Error, Stage::Internal,
            "no input modules found (check -I source paths and the given inputs)");
        result.exit_code = 1;
        return result;
    }

    // File groups (project-config.md, "File groups"): the files each group selects, checked before any work is done so a
    // pattern that selects nothing, or a group the build cannot honor, fails fast. A group's file is one of the
    // modules this build emits or an extra native source.
    FileGroupMembers file_group_members;
    if (!config.file_groups.empty()) {
        std::set<std::string> source_keys;
        for (const auto& [dotted_name, entry] : modules) source_keys.insert(file_group_key(entry.file_path));
        for (const std::string& source : config.extra_sources) source_keys.insert(file_group_key(source));
        std::error_code cwd_ec;
        file_group_members =
            expand_file_groups(config.file_groups, fs::current_path(cwd_ec), source_keys, config.flto);
        if (!file_group_members.error.empty()) {
            result.diagnostics.emplace_back(Severity::Error, Stage::Config, file_group_members.error);
            result.exit_code = 2;
            return result;
        }
    }

    // S1 -- Parse every discovered module, then S2 -- Outline extraction,
    // chained directly after S1 for each module while its AST is still hot
    // (pipeline.md §6: "S2 chains directly after S1 on the same worker").
    // Fanned out across the -j worker pool: each module's parse+outline+
    // desugar job touches only its own locals (module_diagnostics/
    // outline_diagnostics/ModuleOutline) below, so no synchronization is
    // needed inside the job body -- including the native-bridge parse call,
    // which runs against that worker thread's own CPython subinterpreter
    // (parser_native.cpp's per-thread Py_NewInterpreterFromConfig, PEP 684)
    // rather than one shared, lock-needing interpreter. A failure in one
    // module does not stop the others from being attempted, so a single
    // invocation surfaces every diagnostic at once. extract_outline() takes
    // ownership of the AstNode (moved into the returned ModuleOutline),
    // which is what keeps every TypeExpr the outline holds from dangling --
    // the ModuleOutline itself, not a separately-owned AST, is what stays
    // alive in `outlines` for S3 (and, later, S4) to read.
    //
    // Results are merged back after the join in `module_order`'s fixed,
    // already-deterministic (map-iteration) order -- not completion order --
    // so diagnostics/output stay byte-identical between a `-j1` and a `-jN`
    // run of the same input (pipeline.md §9 invariant 4).
    struct ModuleParseResult {
        bool parse_failed = false;
        bool outline_failed = false;
        std::vector<Diagnostic> module_diagnostics;
        std::vector<Diagnostic> outline_diagnostics;
        std::optional<ModuleOutline> outline;
    };

    std::vector<std::string> module_order;
    module_order.reserve(modules.size());
    for (const auto& [dotted_name, entry] : modules) {
        module_order.push_back(dotted_name);
    }

    std::vector<std::size_t> module_indices(module_order.size());
    for (std::size_t i = 0; i < module_indices.size(); ++i) module_indices[i] = i;

    std::vector<ModuleParseResult> parse_results(module_order.size());

    bool any_parse_failure = false;
    bool any_outline_failure = false;
    std::map<std::string, ModuleOutline> outlines;
    verbose_log(config, "S1/S2: parsing and outlining " + std::to_string(modules.size()) + " module(s)");
    auto parse_total_start = std::chrono::steady_clock::now();

    parallel_for(module_indices, jobs, [&](std::size_t i) {
        const std::string& dotted_name = module_order[i];
        const natpy::discovery::ModuleEntry& entry = modules.at(dotted_name);
        ModuleParseResult& r = parse_results[i];

        verbose_log(config, "  S1: parsing " + dotted_name);
        std::optional<natpy::frontend::AstNode> ast =
            natpy::frontend::parse_module(entry.file_path, r.module_diagnostics,
                                          config.ast_bridge == "python" ? natpy::frontend::AstBridge::Python
                                                                        : natpy::frontend::AstBridge::Native,
                                          config.verbose, resolve_ast_dump_script(executable_path), natpy::frontend::kHostPython,
                                          entry.display_path);
        if (!ast.has_value()) {
            r.parse_failed = true;
            verbose_log(config, "  S1: parse FAILED for " + dotted_name);
            return;
        }
        // Before any desugaring: `async with` would otherwise become a plain `with`.
        if (natpy::frontend::reject_unsupported_syntax(*ast, r.module_diagnostics)) {
            r.parse_failed = true;
            verbose_log(config, "  S1: unsupported syntax in " + dotted_name);
            return;
        }
        // t-strings lower to plain `Template(...)` calls before the outline, so the
        // synthesized `import string.templatelib` joins the import graph (strings.md §9).
        natpy::frontend::desugar_template_strings(*ast);
        natpy::frontend::desugar_method_aliases(*ast);
        verbose_log(config, "  S2: extracting outline for " + dotted_name);

        ModuleOutline outline = natpy::frontend::extract_outline(std::move(*ast), dotted_name,
                                                                 r.outline_diagnostics);
        if (!r.outline_diagnostics.empty()) {
            r.outline_failed = true;
            verbose_log(config, "  S2: outline FAILED for " + dotted_name);
        } else {
            verbose_log(config, "  S2: outline ok for " + dotted_name + " (" +
                           std::to_string(outline.classes.size()) + " classes, " +
                           std::to_string(outline.functions.size()) + " functions, " +
                           std::to_string(outline.variables.size()) + " variables)");
        }
        // `with` desugaring (Phase 7, dunder-methods.md §9): rewrites every
        // With/AsyncWith statement anywhere in the module's AST into an
        // equivalent try/except/if shape, in place, before S4/S5 ever see
        // the tree -- see desugar_with.h's header comment for why this has
        // to run at the AST level (so checker.cpp's existing Try-kind
        // dispatch and emit_try() codegen both apply completely unchanged)
        // and why it mutates `outline.ast` directly rather than owning a
        // separate synthesized-node arena (the synthesized nodes are
        // spliced into the same tree ModuleOutline::ast already keeps alive
        // through codegen, so no extra lifetime management is needed).
        natpy::frontend::desugar_with_statements(outline.ast);
        // Statement-form `yield from E` -> `for x in E: yield x` (control-flow.md §3).
        natpy::frontend::desugar_yield_from_statements(outline.ast);
        r.outline = std::move(outline);
    });

    for (std::size_t i = 0; i < module_order.size(); ++i) {
        ModuleParseResult& r = parse_results[i];
        if (r.parse_failed) {
            any_parse_failure = true;
        }
        if (r.outline_failed) {
            any_outline_failure = true;
        }
        for (auto& diagnostic : r.outline_diagnostics) {
            result.diagnostics.push_back(std::move(diagnostic));
        }
        for (auto& diagnostic : r.module_diagnostics) {
            result.diagnostics.push_back(std::move(diagnostic));
        }
        if (r.outline.has_value()) {
            outlines.emplace(module_order[i], std::move(*r.outline));
        }
    }

    {
        using namespace std::chrono;
        auto parse_total_end = steady_clock::now();
        result.timing.parse_ms = duration<double, std::milli>(parse_total_end - parse_total_start).count();
    }

    if (any_parse_failure) {
        result.exit_code = 1;
        return result;
    }

    if (any_outline_failure) {
        result.exit_code = 1;
        return result;
    }

    // S2.6 -- Conditional-import selection (modules.md §9): splice each module-level
    // conditional-import block's selected arm into its module before S2.5 computes which names a
    // module already binds and before S3 turns imports into graph edges.
    verbose_log(config, "S2.6: selecting conditional imports");
    {
        std::map<std::string, natpy::graph::ExternalConstants> external_constants;
        for (const auto& [dotted_name, iface] : library_resolved_interfaces) {
            natpy::graph::ExternalConstants& ext = external_constants[dotted_name];
            ext.values = iface.literal_final_values;
            for (const auto& [local, ro] : iface.reexports) ext.reexports[local] = {ro.module, ro.name};
        }
        std::vector<Diagnostic> selection_diagnostics;
        natpy::graph::select_conditional_imports(outlines, external_constants, selection_diagnostics);
        bool any_selection_failure = !selection_diagnostics.empty();
        for (auto& diagnostic : selection_diagnostics) result.diagnostics.push_back(std::move(diagnostic));
        if (any_selection_failure) {
            result.exit_code = 1;
            return result;
        }
    }

    verbose_log(config, "S2.4: resolving submodule references");

    // S2.4 -- `import os` + `os.path.join(...)`, `import a.b.c` + `a.b.c.f()` and `from os import path`
    // name a nested module; rewrite them to ordinary module bindings before the import graph is built
    // (modules.md §2a). A symbol the parent module declares itself wins over a same-named submodule.
    {
        auto module_exists = [&](const std::string& name) {
            return outlines.count(name) != 0 || library_module_names.count(name) != 0;
        };
        auto defines_symbol = [&](const std::string& module, const std::string& name) {
            if (const auto it = outlines.find(module); it != outlines.end()) {
                const ModuleOutline& o = it->second;
                for (const auto& c : o.classes) if (c.name == name) return true;
                for (const auto& f : o.functions) if (f.name == name) return true;
                for (const auto& v : o.variables) if (v.name == name) return true;
                for (const auto& imp : o.imports) {
                    // What a package imports from itself (`from . import b`) are its submodules, not symbols.
                    if (imp.kind != natpy::frontend::ImportKind::FromImport || imp.module == module) continue;
                    for (const auto& sym : imp.symbols) {
                        if (sym.alias.value_or(sym.name) == name) return true;
                    }
                }
                return false;
            }
            if (const auto it = library_resolved_interfaces.find(module); it != library_resolved_interfaces.end()) {
                const ResolvedInterface& i = it->second;
                return i.classes.count(name) != 0 || i.functions.count(name) != 0 || i.variables.count(name) != 0 ||
                       i.reexports.count(name) != 0;
            }
            return false;
        };
        natpy::graph::resolve_submodule_references(outlines, module_exists, defines_symbol);
    }

    verbose_log(config, "S2.5: synthesizing implicit builtins imports");

    // S2.5 -- Implicit `builtins` import (05-stdlib/overview.md: every
    // builtins symbol is in scope by default, same as CPython). For every
    // discovered module other than `builtins` itself, synthesize a
    // `from builtins import <name>` edge for each of builtins' own
    // top-level classes/functions/variables -- but only for a name the
    // module doesn't already bind itself (an own top-level class/function/
    // variable of the same name) or already import explicitly under a
    // different alias-free binding, so ordinary shadowing (a local
    // redefinition wins) is preserved. Synthesized *before* S3 so the
    // implicit dependency becomes a real import-graph edge (guarantees
    // `builtins` resolves in an earlier wave than anything that uses it),
    // and appended after the module's own declared imports so an explicit
    // `from builtins import X` the user already wrote is never duplicated.
    // The builtins module may be keyed as "builtins" or
    // "natpy_stdlib.builtins" depending on the include-path setup; try both.
    // `builtins` is either a source module in this build or, when the stdlib comes from a
    // .natpylib bundle, a library interface whose top-level names carry the same list.
    std::string builtins_module_key;
    std::vector<std::string> builtins_top_level_names;
    for (const char* candidate : {"builtins", "natpy_stdlib.builtins"}) {
        if (const auto outline_it = outlines.find(candidate); outline_it != outlines.end()) {
            builtins_module_key = candidate;
            for (const auto& c : outline_it->second.classes) builtins_top_level_names.push_back(c.name);
            for (const auto& f : outline_it->second.functions) builtins_top_level_names.push_back(f.name);
            for (const auto& v : outline_it->second.variables) builtins_top_level_names.push_back(v.name);
            break;
        }
        if (const auto iface_it = library_resolved_interfaces.find(candidate);
            iface_it != library_resolved_interfaces.end()) {
            builtins_module_key = candidate;
            for (const auto& [name, unused] : iface_it->second.classes) builtins_top_level_names.push_back(name);
            for (const auto& [name, unused] : iface_it->second.functions) builtins_top_level_names.push_back(name);
            for (const auto& [name, unused] : iface_it->second.variables) builtins_top_level_names.push_back(name);
            break;
        }
    }
    if (!builtins_module_key.empty()) {
        for (auto& [dotted_name, outline] : outlines) {
            if (dotted_name == builtins_module_key) continue;

            std::set<std::string> own_names;
            for (const auto& c : outline.classes) own_names.insert(c.name);
            for (const auto& f : outline.functions) own_names.insert(f.name);
            for (const auto& v : outline.variables) own_names.insert(v.name);
            for (const auto& imp : outline.imports) {
                if (imp.kind != natpy::frontend::ImportKind::FromImport) continue;
                for (const auto& sym : imp.symbols) own_names.insert(sym.alias.value_or(sym.name));
            }

            natpy::frontend::ImportDecl implicit_import;
            implicit_import.kind = natpy::frontend::ImportKind::FromImport;
            implicit_import.module = builtins_module_key;
            implicit_import.implicit = true;
            for (const std::string& name : builtins_top_level_names) {
                if (own_names.count(name) != 0) continue;  // already shadowed -- leave it alone
                natpy::frontend::ImportedSymbol sym;
                sym.name = name;
                implicit_import.symbols.push_back(std::move(sym));
            }
            if (!implicit_import.symbols.empty()) {
                outline.imports.push_back(std::move(implicit_import));
            }
        }
    }

    verbose_log(config, "S3: building import graph over " + std::to_string(outlines.size()) + " module(s)");

    // S3 -- Import-graph assembly: a single global barrier task over every
    // module's outline import list (unknown-module errors, cycle detection,
    // topological waves for S4).
    std::vector<Diagnostic> graph_diagnostics;
    natpy::graph::ImportGraph import_graph =
        natpy::graph::build_import_graph(outlines, library_module_names, graph_diagnostics);
    bool any_graph_failure = !graph_diagnostics.empty();
    for (auto& diagnostic : graph_diagnostics) {
        result.diagnostics.push_back(std::move(diagnostic));
    }
    if (any_graph_failure) {
        result.exit_code = 1;
        return result;
    }

    // S4 -- Interface resolution: process every module in `import_graph`'s
    // topological wave order (wave 0 first), threading previously-resolved
    // imports' interfaces forward -- a module in wave N only imports modules
    // in waves < N (S3's own guarantee), so by the time a module is resolved
    // every one of its imports is already in `resolved_interfaces`
    // (pipeline.md "S4 -- Interface resolution"). `outlines` (declared
    // above, still in scope) owns every ModuleOutline's AST, which every
    // TypeExpr resolved here points into -- it must stay alive across this
    // loop, which it does simply by being a local variable of this function.
    verbose_log(config, "S3: computed " + std::to_string(import_graph.waves.size()) + " wave(s)");
    for (std::size_t wi = 0; wi < import_graph.waves.size(); ++wi) {
        std::string wave_modules;
        for (std::size_t mi = 0; mi < import_graph.waves[wi].size(); ++mi) {
            if (mi > 0) wave_modules += ", ";
            wave_modules += import_graph.waves[wi][mi];
        }
        verbose_log(config, "  wave " + std::to_string(wi) + ": " + wave_modules);
    }

    std::string out_dir = !config.out_dir.empty() ? config.out_dir : "natpy-out";

    // Incremental build state (pipeline.md §7): what the last successful build of `out_dir` produced, keyed by the
    // content of its inputs -- never by a file time (AGENTS.md rule 11). A Visual Studio project leaves rebuild
    // decisions to MSBuild.
    namespace incremental = natpy::driver::incremental;
    if (config.clean) clean_recorded_outputs(out_dir);
    const bool incremental_build = !config.no_incremental && config.emit_vcxproj.empty();
    const incremental::BuildState previous_state =
        incremental_build ? incremental::load_state(out_dir, build_config_key(config, executable_path))
                          : incremental::BuildState{};
    incremental::BuildState next_state;
    next_state.config_key = previous_state.config_key;
    std::set<std::string> redefined;  // sema/redefinitions.h, of the whole program
    std::vector<std::string> written_files;  // every output of this build, for the next --clean
    auto save_build_state = [&]() {
        if (!incremental_build) return;
        std::vector<std::string> files;
        std::error_code abs_ec;
        for (const std::string& file : written_files) {
            const fs::path absolute = fs::absolute(fs::path(file), abs_ec);
            if (!abs_ec) files.push_back(absolute.lexically_normal().string());
        }
        std::sort(files.begin(), files.end());
        files.erase(std::unique(files.begin(), files.end()), files.end());
        next_state.files = std::move(files);
        next_state.redefined_methods.assign(redefined.begin(), redefined.end());
        if (!incremental::save_state(out_dir, next_state)) {
            verbose_log(config, "S7: could not record the build state in " + incremental::state_dir(out_dir).string());
        }
    };

    std::map<std::string, ResolvedInterface> resolved_interfaces = library_resolved_interfaces;
    std::map<std::string, natpy::ir::TypedModule> typed_modules;
    std::map<std::string, natpy::analysis::AddressTaken> module_address_taken;  // collected before S5.5 rewrites it
    // S4 of one module (pipeline.md "S4 -- Interface resolution"): every import is already in `resolved_interfaces`.
    auto resolve_module = [&](ModuleOutline& outline, std::vector<Diagnostic>& diagnostics) -> ResolvedInterface {
        // Module-qualified references that need more than the bare name: a re-exported `m.X`
        // (`os.PathLike`), `m.Cls.make`, `m.Color.RED`, `f = m.helper` (modules.md §2b). Every import
        // is in an earlier wave, so its interface, and the origin's, are already in `resolved_interfaces`.
        natpy::graph::resolve_module_qualified_references(
            outline,
            [&](const std::string& module, const std::string& name) -> std::optional<natpy::graph::ModuleSymbolRef> {
                using Kind = natpy::graph::ModuleSymbolRef::Kind;
                const auto iface_it = resolved_interfaces.find(module);
                if (iface_it == resolved_interfaces.end()) return std::nullopt;
                std::string origin_module = module;
                std::string origin_name = name;
                std::optional<Kind> kind;
                if (const auto rx = iface_it->second.reexports.find(name); rx != iface_it->second.reexports.end()) {
                    const auto& origin = rx->second;
                    if (origin.kind == natpy::sema::ReexportOrigin::Kind::Decorator) return std::nullopt;
                    origin_module = origin.module;
                    origin_name = origin.name;
                    using RKind = natpy::sema::ReexportOrigin::Kind;
                    kind = origin.kind == RKind::Class      ? Kind::Class
                           : origin.kind == RKind::Function ? Kind::Function
                           : origin.kind == RKind::Variable ? Kind::Variable
                                                            : Kind::Other;
                } else {
                    const ResolvedInterface& i = iface_it->second;
                    if (i.decorators.count(name) != 0) return std::nullopt;
                    kind = i.classes.count(name) != 0     ? Kind::Class
                           : i.functions.count(name) != 0 ? Kind::Function
                           : i.variables.count(name) != 0 ? Kind::Variable
                                                          : Kind::Other;
                }
                if (resolved_interfaces.count(origin_module) == 0 ||
                    natpy::sema::is_external_intrinsic_module(origin_module) ||
                    natpy::sema::is_stdlib_intrinsic_symbol(origin_module, origin_name)) {
                    return std::nullopt;
                }
                return natpy::graph::ModuleSymbolRef{origin_module, origin_name, *kind};
            });
        ResolvedInterface iface = natpy::sema::resolve_interface(outline, resolved_interfaces, diagnostics);
        // The stdlib's own build: its modules are the stdlib's (ResolvedInterface::from_stdlib).
        iface.from_stdlib = config.lib_name == "natpy_stdlib";
        return iface;
    };
    // S5.6 of one module: its Final-constant constexpr text, which an importer's omitted argument renders (below).
    auto precompute_final_text = [&](const std::string& dotted_name, const natpy::ir::TypedModule& /*typed*/) {
        ResolvedInterface& iface = resolved_interfaces.at(dotted_name);
        for (const natpy::codegen::ConstexprFinalDecl& decl : natpy::codegen::constexpr_final_module_decls(
                 outlines.at(dotted_name), iface, &resolved_interfaces)) {
            iface.constexpr_final_var_text[decl.name] = decl.text;
        }
    };
    // S5 of one module (pipeline.md "S5 -- Body type-check and lowering").
    auto check_module = [&](const std::string& dotted_name, std::vector<Diagnostic>& diagnostics) {
        return natpy::sema::check_module_bodies(outlines.at(dotted_name), resolved_interfaces.at(dotted_name),
                                                resolved_interfaces, diagnostics);
    };

    // What subclasses redefine, program-wide, on every class (redefinitions.h): S5 and S6 of every module read it.
    auto record_module_redefinitions = [&](const std::string& dotted_name) {
        natpy::sema::record_redefinitions(resolved_interfaces.at(dotted_name), redefined,
                                          /*own=*/outlines.count(dotted_name) != 0, /*open=*/config.emit == "library");
    };
    auto record_program_redefinitions = [&](std::set<std::string> methods) {
        redefined = std::move(methods);
        for (const auto& [dotted_name, iface] : resolved_interfaces) record_module_redefinitions(dotted_name);
    };

    // S4-S5.5 over every module, stage by stage: a cold build, and the fallback of an incremental one. False when a
    // module failed (its diagnostics are in `result`).
    auto cold_front_end_pass = [&]() -> bool {
        verbose_log(config, "S4: resolving interfaces");

        bool any_resolve_failure = false;
        // Seeded with every registered library bundle's already-resolved
        // interfaces (library-bundles.md §5.2) before the wave loop below adds
        // the project's own -- a project module importing a bundle module finds
        // it already present, with no S4 work of its own to do.
        // The outer wave loop stays sequential (a cheap barrier -- waves are few
        // even at hundreds of modules); each wave's modules have no ordering
        // constraints among themselves (S3's own guarantee: a module in wave N
        // only imports modules in waves < N, all already merged into
        // `resolved_interfaces` by the time this wave's parallel_for reads it
        // below), so the *inner* per-module resolution fans out across the -j
        // worker pool. Results merge back into `resolved_interfaces` in the
        // wave's own fixed element order after each wave's join -- not
        // completion order -- keeping output/diagnostics byte-identical to a
        // serial run (pipeline.md §9 invariant 4).
        struct ResolveResult {
            bool failed = false;
            std::vector<Diagnostic> diagnostics;
            std::optional<ResolvedInterface> iface;
        };
        for (const std::vector<std::string>& wave : import_graph.waves) {
            std::vector<ResolveResult> wave_results(wave.size());
            std::vector<std::size_t> wave_indices(wave.size());
            for (std::size_t i = 0; i < wave.size(); ++i) wave_indices[i] = i;

            parallel_for(wave_indices, jobs, [&](std::size_t i) {
                const std::string& dotted_name = wave[i];
                verbose_log(config, "  S4: resolving " + dotted_name);
                auto outline_it = outlines.find(dotted_name);
                if (outline_it == outlines.end()) {
                    return;  // should not happen: waves are computed from `outlines`' own key set
                }
                ResolveResult& r = wave_results[i];
                ResolvedInterface iface = resolve_module(outline_it->second, r.diagnostics);
                if (!r.diagnostics.empty()) {
                    r.failed = true;
                    verbose_log(config, "  S4: resolve FAILED for " + dotted_name);
                } else {
                    verbose_log(config, "  S4: resolve ok for " + dotted_name);
                }
                r.iface = std::move(iface);
            });

            for (std::size_t i = 0; i < wave.size(); ++i) {
                ResolveResult& r = wave_results[i];
                if (r.failed) any_resolve_failure = true;
                for (auto& diagnostic : r.diagnostics) {
                    result.diagnostics.push_back(std::move(diagnostic));
                }
                if (r.iface.has_value()) {
                    // A project module shadows a same-named bundle module (modules.md, module-resolution.md §2).
                    resolved_interfaces.insert_or_assign(wave[i], std::move(*r.iface));
                }
            }
        }

        if (any_resolve_failure) {
            result.exit_code = 1;
            return false;
        }

        record_program_redefinitions(natpy::sema::redefined_methods(resolved_interfaces));

        verbose_log(config, "S5: type-checking " + std::to_string(outlines.size()) + " module(s)");

        // S5 -- Body type-check and lowering: per module (any order -- bodies
        // don't cross-depend the way interfaces do, pipeline.md "S5 -- Body
        // type-check and lowering"), walk the module's full AST (still owned by
        // `outlines`, reused rather than reparsed) using its own
        // ResolvedInterface plus its imports' -- both already available now
        // that every module's S4 has completed. The Typed Module IR each call
        // produces isn't consumed by anything yet (Phase 6 / S6 codegen); only
        // its diagnostics matter here.
        // Every module's S4 is done, so this is a single parallel_for over the
        // whole module set (no waves needed -- unlike S4, no module's S5 depends
        // on another module's S5, only on the now-fully-populated
        // `resolved_interfaces`, read-only for the rest of this stage). Results
        // merge back in `outlines`' fixed map-iteration order after the join.
        bool any_check_failure = false;
        struct CheckResult {
            bool failed = false;
            std::vector<Diagnostic> diagnostics;
            std::optional<natpy::ir::TypedModule> typed;
        };
        std::vector<std::string> check_order;
        check_order.reserve(outlines.size());
        for (const auto& [dotted_name, outline] : outlines) check_order.push_back(dotted_name);
        std::vector<CheckResult> check_results(check_order.size());
        std::vector<std::size_t> check_indices(check_order.size());
        for (std::size_t i = 0; i < check_indices.size(); ++i) check_indices[i] = i;

        parallel_for(check_indices, jobs, [&](std::size_t i) {
            const std::string& dotted_name = check_order[i];
            verbose_log(config, "  S5: checking " + dotted_name);
            auto outline_it = outlines.find(dotted_name);
            auto iface_it = resolved_interfaces.find(dotted_name);
            if (outline_it == outlines.end() || iface_it == resolved_interfaces.end()) {
                return;  // should not happen: every outline was resolved above
            }
            CheckResult& r = check_results[i];
            natpy::ir::TypedModule typed = check_module(dotted_name, r.diagnostics);
            if (!r.diagnostics.empty()) {
                r.failed = true;
            }
            r.typed = std::move(typed);
        });

        for (std::size_t i = 0; i < check_order.size(); ++i) {
            CheckResult& r = check_results[i];
            if (r.failed) any_check_failure = true;
            for (auto& diagnostic : r.diagnostics) {
                result.diagnostics.push_back(std::move(diagnostic));
            }
            if (r.typed.has_value()) {
                typed_modules.emplace(check_order[i], std::move(*r.typed));
            }
        }

        if (any_check_failure) {
            verbose_log(config, "S5: type-checking FAILED");
            result.exit_code = 1;
            return false;
        }
        verbose_log(config, "S5: type-checking ok");

        // S5.4: definite field initialization over every `__init__`
        // (docs/01-type-system/classes-inheritance.md §4a). Runs before
        // --check returns, so `--check` catches it, and before S5.5, which
        // mutates the typed IR.
        {
            bool definite_init_ok = true;
            for (auto& [dotted, typed] : typed_modules) {
                (void)dotted;
                natpy::diagnostics::DiagnosticSink sink;
                if (!natpy::analysis::check_definite_field_init(typed, resolved_interfaces, sink)) {
                    definite_init_ok = false;
                }
                for (auto& d : sink) {
                    result.diagnostics.push_back(std::move(d));
                }
            }
            if (!definite_init_ok) {
                verbose_log(config, "S5.4: definite field initialization FAILED");
                result.exit_code = 1;
                return false;
            }
            verbose_log(config, "S5.4: definite field initialization ok");
        }

        // S5.4b: definite assignment of every function-local name
        // (docs/03-semantics/control-flow.md §5), stdlib modules included.
        {
            std::vector<natpy::ir::TypedModule*> modules;
            for (auto& [dotted, typed] : typed_modules) {
                (void)dotted;
                modules.push_back(&typed);
            }
            std::vector<natpy::diagnostics::DiagnosticSink> sinks(modules.size());
            std::vector<char> module_ok(modules.size(), 1);
            std::vector<std::size_t> indices(modules.size());
            for (std::size_t i = 0; i < indices.size(); ++i) indices[i] = i;
            parallel_for(indices, resolve_job_count(config.jobs), [&](std::size_t i) {
                module_ok[i] = natpy::analysis::check_definite_assignment(*modules[i], resolved_interfaces, sinks[i])
                                   ? 1
                                   : 0;
            });
            bool definite_assign_ok = true;
            for (std::size_t i = 0; i < modules.size(); ++i) {
                if (module_ok[i] == 0) definite_assign_ok = false;
                for (auto& d : sinks[i]) {
                    result.diagnostics.push_back(std::move(d));
                }
            }
            if (!definite_assign_ok) {
                verbose_log(config, "S5.4b: definite assignment FAILED");
                result.exit_code = 1;
                return false;
            }
            verbose_log(config, "S5.4b: definite assignment ok");
        }

        for (const auto& [dotted, typed] : typed_modules) resolved_interfaces.at(dotted).protocol_tests = typed.protocol_tests;
        if (!natpy::sema::check_protocol_tests(resolved_interfaces, result.diagnostics)) {
            verbose_log(config, "S5: isinstance() against a Protocol FAILED");
            result.exit_code = 1;
            return false;
        }

        // Every value reaches its slot as its slot's type (docs/04-compiler-internals/conversion-ir.md §4).
        if (natpy::ir::verify_requested()) {
            bool verified = true;
            for (const auto& [dotted, typed] : typed_modules) {
                if (!natpy::analysis::verify_conversions(typed, resolved_interfaces, result.diagnostics)) verified = false;
            }
            if (!verified) {
                verbose_log(config, "S5.4c: conversion check FAILED");
                result.exit_code = 1;
                return false;
            }
        }

        // S5.7: noexcept inference (docs/04-compiler-internals/noexcept-inference.md). Before --check returns:
        // the getter contract it enforces is language semantics. Before S5.5, whose exception edges read its
        // per-node facts.
        {
            natpy::diagnostics::DiagnosticSink sink;
            bool noexcept_ok = natpy::analysis::run_noexcept_inference(typed_modules, resolved_interfaces,
                                                                       import_graph.waves, config, sink);
            for (auto& d : sink) result.diagnostics.push_back(std::move(d));
            if (!noexcept_ok) {
                verbose_log(config, "S5.7: noexcept inference FAILED");
                result.exit_code = 1;
                return false;
            }
            verbose_log(config, "S5.7: noexcept inference ok");
        }

        if (config.check_only) return true;

        // Precompute each module's Final-constant constexpr text
        // (ResolvedInterface::constexpr_final_var_text) once here, while every
        // module's resolved interface AND typed IR are both available -- this is
        // what lets S6 codegen resolve a bare `Name` default referencing ANOTHER
        // module's `Final[int|float|bool]` constant (emit_source.cpp's
        // render_bound_args, filling an omitted argument at a sparse-keyword
        // call site) without needing that module's raw AST, which
        // AnnotationContext never carries cross-module (only its own outline).
        // Mirrors emit_header.cpp's own-module rendering of the same constants
        // (constexpr_eligible_final_module_vars / render_constexpr_initializer,
        // type_mapping.cpp) -- kept in sync by construction, since both call the
        // same two functions. Persisted into `.ntpi` (interface_io.cpp), so a
        // library bundle's or a reused module's constants render the same way.
        // -fnative-numbers (primitives.md §5) changes how this build's own modules compute, before any of their
        // text is rendered (the Final constants below included).
        for (auto& [dotted_name, typed] : typed_modules) typed.native_numbers = config.native_numbers;
        verbose_log(config, "S5.6: precomputing cross-module Final-constant text");
        for (auto& [dotted_name, typed] : typed_modules) precompute_final_text(dotted_name, typed);

        // S5.5 -- refcount elision (docs/04-compiler-internals/refcount-elision.md).
        // Ownership/borrow analysis over every module's Typed IR + the whole
        // build's ResolvedInterfaces, annotating move/borrow lowering decisions
        // S6 consumes. Runs after every module type-checked cleanly and before
        // any emission; a no-op under -fno-refcount-opt. Skipped for --check
        // (returns above -- it emits nothing).
        verbose_log(config, "S5.5: refcount elision");
        for (const auto& [dotted_name, typed] : typed_modules) {
            module_address_taken[dotted_name] = natpy::analysis::collect_address_taken(typed);
        }
        natpy::analysis::run_refcount_elision(typed_modules, resolved_interfaces, config);

        // S5.8 -- store effects (docs/04-compiler-internals/store-effects.md): per-function store summaries on
        // the interfaces, and the field / module-variable reads that must hold their own reference. After S5.5,
        // whose borrowed parameters release nothing.
        verbose_log(config, "S5.8: store effects");
        natpy::analysis::run_store_effects(typed_modules, resolved_interfaces, import_graph.waves, config);

        // S5.9 -- operand uses (docs/04-compiler-internals/ownership-ir.md): what each expression does with its operands'
        // values, which decides the form of the temporaries S6b writes. After S5.5's borrowed parameters.
        for (auto& [dotted_name, typed] : typed_modules) natpy::analysis::run_operand_use(typed, resolved_interfaces);
        if (natpy::ir::verify_requested()) {
            bool verified = true;
            for (const auto& [dotted_name, typed] : typed_modules) {
                if (!natpy::analysis::verify_ownership(typed, result.diagnostics)) verified = false;
            }
            if (!verified) {
                verbose_log(config, "S5.9: ownership check FAILED");
                result.exit_code = 1;
                return false;
            }
        }

        // S5.7 stamped the noexcept facts and S5.5 ResolvedParam::ownership on the in-memory interfaces --
        // recompute every module's FP_iface (in wave order, so an importer picks up its imports' updated
        // fingerprint) so the serialized `.ntpi` and the fingerprint reflect them.
        {
            for (const std::vector<std::string>& wave : import_graph.waves) {
                for (const std::string& dotted_name : wave) {
                    auto oit = outlines.find(dotted_name);
                    auto rit = resolved_interfaces.find(dotted_name);
                    if (oit != outlines.end() && rit != resolved_interfaces.end()) {
                        natpy::sema::recompute_fp_iface(rit->second, oit->second, resolved_interfaces);
                    }
                }
            }
        }
        return true;
    };
    // The interface content each module currently has, as its importers' keys hash it: a project module's fp_own
    // (interface_content_text), a bundle module's fp_iface.
    std::map<std::string, std::string> module_fingerprints;
    auto fingerprint_of = [&](const std::string& dotted_name) -> std::string {
        auto it = module_fingerprints.find(dotted_name);
        if (it != module_fingerprints.end()) return it->second;
        auto iface_it = resolved_interfaces.find(dotted_name);
        if (iface_it == resolved_interfaces.end()) return "external";  // an intrinsic module (`typing`, `copy`, ...)
        return outlines.count(dotted_name) != 0 ? std::string("unresolved")
                                                : "bundle:" + std::to_string(iface_it->second.fp_iface);
    };
    // A module's front-end key: its source's content and the interface content of every module it reaches through
    // imports -- transitively, since S5 reads any class reachable from an imported signature.
    auto module_key = [&](const std::string& dotted_name) -> std::optional<std::string> {
        const std::optional<std::string> source = incremental::hash_file(modules.at(dotted_name).file_path);
        if (!source.has_value()) return std::nullopt;
        std::set<std::string> closure;
        std::vector<std::string> pending = {dotted_name};
        while (!pending.empty()) {
            const std::string current = pending.back();
            pending.pop_back();
            auto outline_it = outlines.find(current);
            if (outline_it == outlines.end()) continue;  // a bundle's own imports are part of its content
            for (const auto& imp : outline_it->second.imports) {
                if (imp.module != dotted_name && closure.insert(imp.module).second) pending.push_back(imp.module);
            }
        }
        ContentHash hash;
        hash.field("module");
        hash.field(modules.at(dotted_name).file_path);
        hash.field(modules.at(dotted_name).display_path);  // the emitted `#line` directives name it
        hash.field(*source);
        for (const std::string& dep : closure) {
            hash.field(dep);
            hash.field(fingerprint_of(dep));
        }
        return hash.hex();
    };
    auto own_fingerprint = [&](const std::string& dotted_name) {
        ContentHash hash;
        hash.field(natpy::sema::interface_content_text(resolved_interfaces.at(dotted_name)));
        return hash.hex();
    };

    // Project modules this build reused rather than ran S4-S6 on (their `.h`/`.cpp` stay as the last build wrote
    // them), and the address-taken set every module of the last build contributed.
    std::set<std::string> reused_modules;
    natpy::analysis::AddressTaken recorded_address_taken;
    for (const auto& [name, record] : previous_state.modules) {
        recorded_address_taken.methods.insert(record.address_taken_methods.begin(), record.address_taken_methods.end());
        recorded_address_taken.free_functions.insert(record.address_taken_functions.begin(),
                                                     record.address_taken_functions.end());
    }

    // An incremental front end (pipeline.md §7): in import-wave order, a module whose key and emitted files are what
    // the last build recorded reloads its saved interface; every other one runs S4-S5.5, with every earlier wave's
    // interfaces final. False when it met something only a cold front end reproduces exactly.
    auto warm_front_end_pass = [&]() -> bool {
        verbose_log(config, "S4-S5.5: incremental front end over " + std::to_string(import_graph.waves.size()) +
                                " wave(s)");
        // The last build's redefinitions stand in until every module is resolved.
        record_program_redefinitions({previous_state.redefined_methods.begin(), previous_state.redefined_methods.end()});
        for (const std::vector<std::string>& wave : import_graph.waves) {
            std::vector<std::string> dirty;
            for (const std::string& dotted_name : wave) {
                if (outlines.count(dotted_name) == 0) continue;
                const std::optional<std::string> key = module_key(dotted_name);
                auto record = previous_state.modules.find(dotted_name);
                std::optional<ResolvedInterface> reloaded;
                if (key.has_value() && record != previous_state.modules.end() && *key == record->second.key &&
                    incremental::hash_file(out_dir + "/" + natpy::codegen::module_header_relpath(dotted_name)) ==
                        record->second.header_hash &&
                    incremental::hash_file(out_dir + "/" + natpy::codegen::module_source_relpath(dotted_name)) ==
                        record->second.source_hash) {
                    const fs::path ntpi = incremental::interface_path(out_dir, dotted_name);
                    std::ifstream in(extended_path(ntpi), std::ios::binary);
                    std::ostringstream bytes;
                    bytes << in.rdbuf();
                    natpy::diagnostics::DiagnosticSink ignored;
                    if (in && incremental::hash_file(ntpi) == record->second.ntpi_hash) {
                        reloaded = natpy::sema::deserialize_interface(bytes.str(), ignored);
                    }
                }
                if (reloaded.has_value()) {
                    reloaded->from_stdlib = config.lib_name == "natpy_stdlib";
                    resolved_interfaces.insert_or_assign(dotted_name, std::move(*reloaded));
                    record_module_redefinitions(dotted_name);
                    module_fingerprints[dotted_name] = record->second.fp_own;
                    reused_modules.insert(dotted_name);
                } else {
                    dirty.push_back(dotted_name);
                }
            }
            if (dirty.empty()) continue;

            std::vector<std::vector<Diagnostic>> sinks(dirty.size());
            std::vector<std::optional<ResolvedInterface>> ifaces(dirty.size());
            std::vector<std::size_t> indices(dirty.size());
            for (std::size_t i = 0; i < indices.size(); ++i) indices[i] = i;
            parallel_for(indices, jobs, [&](std::size_t i) {
                verbose_log(config, "  S4: resolving " + dirty[i]);
                ifaces[i] = resolve_module(outlines.at(dirty[i]), sinks[i]);
            });
            for (std::size_t i = 0; i < dirty.size(); ++i) {
                if (!sinks[i].empty()) return false;
                resolved_interfaces.insert_or_assign(dirty[i], std::move(*ifaces[i]));
                record_module_redefinitions(dirty[i]);
            }

            std::vector<std::optional<natpy::ir::TypedModule>> checked(dirty.size());
            parallel_for(indices, jobs, [&](std::size_t i) {
                verbose_log(config, "  S5: checking " + dirty[i]);
                checked[i] = check_module(dirty[i], sinks[i]);
            });
            std::map<std::string, natpy::ir::TypedModule> wave_typed;
            for (std::size_t i = 0; i < dirty.size(); ++i) {
                if (!sinks[i].empty()) return false;
                wave_typed.emplace(dirty[i], std::move(*checked[i]));
            }
            for (auto& [dotted_name, typed] : wave_typed) {
                resolved_interfaces.at(dotted_name).protocol_tests = typed.protocol_tests;
                natpy::diagnostics::DiagnosticSink sink;
                if (!natpy::analysis::check_definite_field_init(typed, resolved_interfaces, sink) || !sink.empty() ||
                    !natpy::analysis::check_definite_assignment(typed, resolved_interfaces, sink) || !sink.empty()) {
                    return false;
                }
                if (natpy::ir::verify_requested() && !natpy::analysis::verify_conversions(typed, resolved_interfaces, sink)) {
                    return false;
                }
            }
            {
                natpy::diagnostics::DiagnosticSink sink;
                if (!natpy::analysis::run_noexcept_inference(wave_typed, resolved_interfaces, import_graph.waves,
                                                             config, sink) ||
                    !sink.empty()) {
                    return false;
                }
            }
            if (config.check_only) {
                for (auto& [dotted_name, typed] : wave_typed) typed_modules.emplace(dotted_name, std::move(typed));
                continue;
            }
            for (auto& [dotted_name, typed] : wave_typed) {
                typed.native_numbers = config.native_numbers;  // as the cold pass does (primitives.md §5)
                precompute_final_text(dotted_name, typed);
                module_address_taken[dotted_name] = natpy::analysis::collect_address_taken(typed);
            }
            std::set<std::string> settled;
            for (const auto& [dotted_name, outline] : outlines) {
                if (wave_typed.count(dotted_name) == 0) settled.insert(dotted_name);
            }
            natpy::analysis::run_refcount_elision(wave_typed, resolved_interfaces, config, &recorded_address_taken,
                                                  &settled);
            natpy::analysis::run_store_effects(wave_typed, resolved_interfaces, import_graph.waves, config);
            for (auto& [dotted_name, typed] : wave_typed) {
                natpy::analysis::run_operand_use(typed, resolved_interfaces);
                natpy::diagnostics::DiagnosticSink sink;
                if (natpy::ir::verify_requested() && !natpy::analysis::verify_ownership(typed, sink)) return false;
            }
            for (auto& [dotted_name, typed] : wave_typed) {
                natpy::sema::recompute_fp_iface(resolved_interfaces.at(dotted_name), outlines.at(dotted_name),
                                                resolved_interfaces);
                module_fingerprints[dotted_name] = own_fingerprint(dotted_name);
                typed_modules.emplace(dotted_name, std::move(typed));
            }
        }
        natpy::diagnostics::DiagnosticSink missed;
        if (!natpy::sema::check_protocol_tests(resolved_interfaces, missed)) return false;
        if (natpy::sema::redefined_methods(resolved_interfaces) != redefined) {
            verbose_log(config, "S4: what subclasses redefine changed; running the front end cold");
            return false;
        }
        // Refcount elision took the last build's address-taken set; a different one now may change any module's
        // parameter ownership.
        natpy::analysis::AddressTaken now;
        for (const std::string& dotted_name : reused_modules) {
            const incremental::ModuleRecord& record = previous_state.modules.at(dotted_name);
            now.methods.insert(record.address_taken_methods.begin(), record.address_taken_methods.end());
            now.free_functions.insert(record.address_taken_functions.begin(), record.address_taken_functions.end());
        }
        for (const auto& [dotted_name, one] : module_address_taken) {
            now.methods.insert(one.methods.begin(), one.methods.end());
            now.free_functions.insert(one.free_functions.begin(), one.free_functions.end());
        }
        if (!config.check_only && config.refcount_opt && !(now == recorded_address_taken)) {
            verbose_log(config, "S5.5: the address-taken set changed; running the front end cold");
            return false;
        }
        verbose_log(config, "S4-S5.5: reused " + std::to_string(reused_modules.size()) + "/" +
                                std::to_string(outlines.size()) + " modules");
        return true;
    };

    const bool warm_front_end = incremental_build && !cold_front_end && !previous_state.modules.empty();
    if (warm_front_end) {
        if (!warm_front_end_pass()) return run_with(config, executable_path, true);
    } else if (!cold_front_end_pass()) {
        return result;
    }
    if (config.check_only) {
        // --check's whole contract is "does this type-check", and it just
        // did, cleanly, for every module -- report success (cli.md §2).
        verbose_log(config, "--check: all modules passed");
        return result;
    }

    // Resolve the ThinLTO / incremental-LTO cache dir once (used by every S7
    // request when -flto is on); created up front so the linker cache writes
    // into an existing directory. Harmless when -flto is off.
    const std::string lto_cache_dir = resolve_lto_cache_dir(config);
    if (config.flto && !lto_cache_dir.empty()) {
        std::error_code ec;
        fs::create_directories(lto_cache_dir, ec);
    }

    std::vector<std::string> emitted_modules;
    verbose_log(config, "S6: emitting C++");

    // S6a/S6b -- header + source emission (pipeline.md "S6a -- Header
    // emission" / "S6b -- Source emission"): every module type-checked
    // cleanly, so emit its <module>.h (from the ResolvedInterface + import
    // list only) and <module>.cpp (from the Typed Module IR), writing both
    // via writer.h's compare-and-swap so an unchanged render leaves the
    // file's bytes/mtime untouched. Output directory resolution mirrors
    // cli.md §2's stated `-c` default ("./natpy-out") closely enough for
    // this phase -- config.out_dir if the caller passed --out-dir, else
    // "natpy-out" relative to the current working directory; the fuller
    // <cache-dir>/cpp default is Phase 8's cache-dir concern, not this one's.
    //
    // Fanned out across the -j worker pool: every module's header/source
    // path is unique (module_header_relpath/module_source_relpath), so no
    // two jobs ever write the same file. write_if_changed() itself calls
    // fs::create_directories() on each file's parent directory, which is
    // unspecified under concurrent calls when two modules share a parent
    // (e.g. a package's sibling submodules) -- so every distinct parent
    // directory is created up front, sequentially, before the parallel
    // section runs, removing that race entirely.
    std::vector<std::string> emit_order;
    emit_order.reserve(outlines.size());
    for (const auto& [dotted_name, outline] : outlines) emit_order.push_back(dotted_name);

    {
        std::set<std::string> parent_dirs;
        for (const std::string& dotted_name : emit_order) {
            parent_dirs.insert(fs::path(out_dir + "/" + natpy::codegen::module_header_relpath(dotted_name))
                                    .parent_path()
                                    .string());
            parent_dirs.insert(fs::path(out_dir + "/" + natpy::codegen::module_source_relpath(dotted_name))
                                    .parent_path()
                                    .string());
        }
        std::error_code ec;
        for (const std::string& dir : parent_dirs) {
            if (!dir.empty()) fs::create_directories(dir, ec);
        }
    }

    struct EmitResult {
        bool emitted = false;
        std::optional<std::string> error;
        bool internal_error = false;
        std::string header_path;
        std::string source_path;
    };
    std::vector<EmitResult> emit_results(emit_order.size());
    std::vector<std::size_t> emit_indices(emit_order.size());
    for (std::size_t i = 0; i < emit_indices.size(); ++i) emit_indices[i] = i;

    parallel_for(emit_indices, jobs, [&](std::size_t i) {
        const std::string& dotted_name = emit_order[i];
        auto outline_it = outlines.find(dotted_name);
        if (outline_it == outlines.end()) {
            return;  // should not happen: emit_order is built from outlines' own keys
        }
        const ModuleOutline& outline = outline_it->second;

        std::string header_path = out_dir + "/" + natpy::codegen::module_header_relpath(dotted_name);
        std::string source_path = out_dir + "/" + natpy::codegen::module_source_relpath(dotted_name);
        EmitResult& r = emit_results[i];
        if (reused_modules.count(dotted_name) != 0) {  // its files are the ones the last build emitted
            r.emitted = true;
            r.header_path = header_path;
            r.source_path = source_path;
            return;
        }
        verbose_log(config, "  S6: emitting " + dotted_name);
        auto iface_it = resolved_interfaces.find(dotted_name);
        auto typed_it = typed_modules.find(dotted_name);
        if (iface_it == resolved_interfaces.end() || typed_it == typed_modules.end()) {
            return;  // should not happen: every outline was resolved and checked above
        }

        try {
            bool emit_line_directives = !config.no_line_directives;
            // The per-class `type` descriptor definitions travel from S6a to
            // S6b: emit_header declares them, emit_source defines them, so
            // including this header costs a consumer TU no instantiation.
            std::string type_descriptor_defs;
            std::string header_text = natpy::codegen::emit_header(iface_it->second, outline, resolved_interfaces,
                                                                    typed_it->second, emit_line_directives,
                                                                    &type_descriptor_defs, config.lib_name,
                                                                    config.forward_decl_imports);
            std::string source_text = natpy::codegen::emit_source(typed_it->second, iface_it->second, outline,
                                                                    resolved_interfaces, emit_line_directives,
                                                                    type_descriptor_defs, config.forward_decl_imports);
            if (!config.emit_vcxproj.empty() && emit_line_directives) {
                header_text = absolute_line_resets(header_text, natpy::codegen::module_header_relpath(dotted_name),
                                                   header_path);
                source_text = absolute_line_resets(source_text, natpy::codegen::module_source_relpath(dotted_name),
                                                   source_path);
            }
            natpy::codegen::write_if_changed(header_path, header_text);
            natpy::codegen::write_if_changed(source_path, source_text);
            r.emitted = true;
            r.header_path = header_path;
            r.source_path = source_path;
        } catch (const natpy::codegen::NoexceptViolation& e) {
            r.error = std::string("natpy: failed to emit '") + dotted_name + "': " + e.what();
            r.internal_error = true;
        } catch (const std::exception& e) {
            r.error = std::string("natpy: failed to emit '") + dotted_name + "': " + e.what();
        }
    });

    // Merge in `emit_order`'s fixed order -- not completion order -- so the
    // first-reported emit failure matches what a serial (-j1) run would have
    // reported first, and `emitted_modules`' element order stays
    // byte-identical to a serial run (pipeline.md §9 invariant 4).
    for (std::size_t i = 0; i < emit_order.size(); ++i) {
        if (emit_results[i].error.has_value()) {
            result.diagnostics.emplace_back(Severity::Error, Stage::Internal, *emit_results[i].error);
            result.exit_code = emit_results[i].internal_error ? 4 : 1;  // cli.md §4: 4 = internal compiler error
            return result;
        }
        if (emit_results[i].emitted) {
            emitted_modules.push_back(emit_order[i]);
            written_files.push_back(emit_results[i].header_path);
            written_files.push_back(emit_results[i].source_path);
        }
    }
    verbose_log(config, "S6: emitting C++ for " + std::to_string(emitted_modules.size()) + " module(s)");

    // What the next build needs to skip each module's front end: its key, its interface (saved beside the state) and
    // the content of everything it emitted.
    if (incremental_build) {
        for (const auto& [dotted_name, typed] : typed_modules) {
            if (module_fingerprints.count(dotted_name) == 0) module_fingerprints[dotted_name] = own_fingerprint(dotted_name);
        }
        for (const auto& [dotted_name, outline] : outlines) {
            const fs::path ntpi = incremental::interface_path(out_dir, dotted_name);
            if (reused_modules.count(dotted_name) != 0) {
                next_state.modules[dotted_name] = previous_state.modules.at(dotted_name);
                written_files.push_back(ntpi.string());
                continue;
            }
            if (typed_modules.count(dotted_name) == 0) continue;
            const std::optional<std::string> key = module_key(dotted_name);
            const std::optional<std::string> header_hash =
                incremental::hash_file(out_dir + "/" + natpy::codegen::module_header_relpath(dotted_name));
            const std::optional<std::string> source_hash =
                incremental::hash_file(out_dir + "/" + natpy::codegen::module_source_relpath(dotted_name));
            try {
                natpy::codegen::write_if_changed(ntpi.string(),
                                                 natpy::sema::serialize_interface(resolved_interfaces.at(dotted_name)));
            } catch (const std::exception&) {
                continue;  // not recorded: the next build runs this module's front end
            }
            written_files.push_back(ntpi.string());
            const std::optional<std::string> ntpi_hash = incremental::hash_file(ntpi);
            if (!key.has_value() || !header_hash.has_value() || !source_hash.has_value() || !ntpi_hash.has_value()) {
                continue;
            }
            incremental::ModuleRecord record{*key, module_fingerprints.at(dotted_name), *header_hash, *source_hash,
                                             *ntpi_hash, {}, {}};
            auto taken = module_address_taken.find(dotted_name);
            if (taken != module_address_taken.end()) {
                record.address_taken_methods.assign(taken->second.methods.begin(), taken->second.methods.end());
                record.address_taken_functions.assign(taken->second.free_functions.begin(),
                                                      taken->second.free_functions.end());
            }
            next_state.modules[dotted_name] = std::move(record);
        }
    }

    if (config.compile_only) {
        // -c's whole contract is "emit C++ only" -- every module's .h/.cpp
        // is now on disk under `out_dir`; report success (cli.md §2).
        verbose_log(config, "S6: emission complete (-c mode)");
        save_build_state();
        return result;
    }

    verbose_log(config, "S7: invoking C++ backend");

    // S7 -- Backend / linking (pipeline.md "S7 -- Backend / linking").
    // Every module has been parsed, outlined, graph-assembled, interface-
    // resolved, type-checked, and emitted as <module>.h/.cpp under `out_dir`.
    // This stage decides the entry module,
    // generates the bootstrap TU (binary target only), resolves the runtime
    // header directory, assembles a CxxInvokeRequest, and hands it to the
    // backend module's one entry point (natpy::backend::invoke_backend). See
    // cli.md §4 for the exit-code contract this stage honors (1 = internal, 2
    // = usage, 3 = backend, 4 = internal-consistency).

    // Step A -- Validate --main: required for a full build with more than one
    // input module, but inferable when exactly one module was discovered.
    // Skipped entirely for a library target (static/shared/library) --
    // modules.md §6.6: a library's bootstrap TU omits `int main()`
    // altogether, so there is no entry module to validate at all, matching
    // this same "no bootstrap" condition Step C computes independently as
    // `is_library` further down.
    const bool emit_is_library = (config.emit == "static" || config.emit == "shared" || config.emit == "library");
    // A shared library carries C entry points (shared-libraries.md §3b), and with --main an entry function running
    // that module as a program (modules.md §6.6).
    const bool shared_library_output =
        config.linkage == "shared" && (config.emit == "library" || config.emit == "shared");
    const bool library_entry_function = shared_library_output && !config.main_module.empty();
    std::string main_module = config.main_module;
    if (emit_is_library && !library_entry_function) {
        // No bootstrap TU and no entry function to rename.
        if (!config.entry_name.empty()) {
            result.diagnostics.emplace_back(
                Severity::Warning, Stage::Backend,
                "--entry-name '" + config.entry_name + "' is ignored: --emit " + config.emit +
                    (shared_library_output ? " generates an entry function only with --main"
                                           : " generates no entry function"));
        }
    } else if (library_entry_function) {
        std::string refusal;
        const std::string prefix = natpy::codegen::library_entry_prefix(config.lib_name);
        if (config.entry_name == "main") {
            refusal = "--entry-name main cannot name a shared library's entry function: the host's own main would "
                      "collide with it (modules.md §6.6)";
        } else if (config.entry_name == prefix + "_init" || config.entry_name == prefix + "_shutdown") {
            refusal = "--entry-name " + config.entry_name + " is already one of the library's C entry points "
                      "(shared-libraries.md §3b)";
        } else if (modules.count(main_module) == 0) {
            refusal = "--main '" + main_module + "' is not one of the input modules";
        }
        if (!refusal.empty()) {
            result.diagnostics.emplace_back(Severity::Error, Stage::Backend, refusal);
            result.exit_code = 2;
            return result;
        }
    } else if (main_module.empty()) {
        if (modules.size() == 1) {
            // Single-module project: the only discovered module is necessarily
            // the entry. Use its dotted name verbatim; the bootstrap will call
            // its __main__().
            main_module = modules.begin()->first;
        } else {
            result.diagnostics.emplace_back(
                Severity::Error, Stage::Backend,
                "--main <module> is required for a full build with more than one input module");
            result.exit_code = 2;  // cli.md §4: 2 = usage error
            return result;
        }
    } else if (modules.count(main_module) == 0) {
        result.diagnostics.emplace_back(
            Severity::Error, Stage::Backend,
            "--main '" + main_module + "' is not one of the input modules");
        result.exit_code = 2;
        return result;
    }

    // Step A.1 -- Validate the entry module declares `__main__() -> int`
    // (modules.md §6.3): module top level is declarations-only now, so
    // there is no other program-body concept left to fall back to. Late
    // enough (S7) to mirror --main's own existing validation timing above
    // -- both are only meaningful for a build with an entry function: a full binary build or a shared library given
    // --main, not `--emit cpp` or another library target (Step A above already skipped for those).
    if (!emit_is_library || library_entry_function) {
        auto main_iface_it = resolved_interfaces.find(main_module);
        const natpy::sema::ResolvedFunction* main_fn = nullptr;
        if (main_iface_it != resolved_interfaces.end()) {
            auto fn_it = main_iface_it->second.functions.find("__main__");
            if (fn_it != main_iface_it->second.functions.end()) {
                main_fn = &fn_it->second;
            }
        }
        if (main_fn == nullptr) {
            result.diagnostics.emplace_back(
                Severity::Error, Stage::Backend,
                "entry module '" + main_module +
                    "' has no `__main__() -> int` function -- module top level is "
                    "declarations-only; the program body belongs in `__main__`, whose "
                    "return value becomes the process exit code");
            result.exit_code = 2;
            return result;
        }
        bool returns_int = !main_fn->returns_none && main_fn->return_type.category == natpy::sema::TypeCategory::Value &&
                            !main_fn->return_type.nullable && main_fn->return_type.id.module.empty() &&
                            main_fn->return_type.id.name == "int";
        if (!main_fn->params.empty() || !returns_int) {
            result.diagnostics.emplace_back(
                Severity::Error, Stage::Backend,
                "entry module '" + main_module +
                    "'s `__main__` must have exactly the signature `__main__() -> int`");
            result.exit_code = 2;
            return result;
        }
    }

    // Step B -- Map --emit string to EmitKind. "cpp" is unreachable here: the
    // CLI sets compile_only for it, and that short-circuited above. If some
    // other value slipped through, treat it as a backend usage/internal-cons.
    natpy::backend::EmitKind emit_kind = natpy::backend::EmitKind::Binary;
    if (config.emit == "binary") {
        emit_kind = natpy::backend::EmitKind::Binary;
    } else if (config.emit == "static") {
        emit_kind = natpy::backend::EmitKind::Static;
    } else if (config.emit == "shared") {
        emit_kind = natpy::backend::EmitKind::Shared;
    } else if (config.emit == "library") {
        // library-bundles.md §5.1: same "no bootstrap TU" shape as an
        // ordinary static library (is_library below, Step C) -- the
        // difference is entirely in the post-build bundle assembly (Step F)
        // and in how the final archive is produced (a real `ar` invocation,
        // not EmitKind::Static's own undifferentiated link-style call --
        // see the compile/link phase below).
        emit_kind = natpy::backend::EmitKind::Static;
    } else if (config.emit == "cpp") {
        // --emit cpp sets compile_only, handled above; reaching here is a
        // dispatch bug, not a user error.
        result.diagnostics.emplace_back(
            Severity::Error, Stage::Internal,
            "--emit cpp reached S7 (should have short-circuited at -c)");
        result.exit_code = 4;  // cli.md §4: 4 = internal-consistency
        return result;
    } else {
        result.diagnostics.emplace_back(
            Severity::Error, Stage::Backend,
            "unknown --emit value '" + config.emit + "'");
        result.exit_code = 2;
        return result;
    }

    // Step C -- Determine whether a bootstrap TU is needed and (for binary
    // targets) emit it into `out_dir`. Library targets (Static/Shared) omit
    // the bootstrap entirely per modules.md §6.6 -- library consumers call the
    // module inits themselves, so no int main() is emitted.
    std::string bootstrap_path = out_dir + "/__natpy_bootstrap.cpp";
    bool is_library = (emit_kind == natpy::backend::EmitKind::Static ||
                       emit_kind == natpy::backend::EmitKind::Shared);
    if (!is_library) {
        // Build the all_modules list from import_graph.waves flattened in
        // order, so #include ordering is deterministic w.r.t. the build
        // schedule (functionally any order works, since link order is
        // governed by the wave loop the bootstrap itself emits).
        std::vector<std::string> all_modules;
        for (const std::vector<std::string>& wave : import_graph.waves) {
            for (const std::string& m : wave) {
                all_modules.push_back(m);
            }
        }
        // Defensive: if waves were somehow empty, fall back to `outlines`'s
        // key set (sorted by std::map). Either is correct per the header.
        if (all_modules.empty()) {
            for (const auto& [dotted_name, outline] : outlines) {
                (void)outline;
                all_modules.push_back(dotted_name);
            }
        }

        natpy::codegen::BootstrapRequest breq;
        breq.import_graph = &import_graph;
        breq.main_module = main_module;
        breq.all_modules = all_modules;
        breq.entry_name = config.entry_name;
        std::string bootstrap_text;
        try {
            bootstrap_text = natpy::codegen::emit_bootstrap(breq);
        } catch (const std::invalid_argument& e) {
            // Bootstrap contract violation -- should not happen here since
            // Step A already validated main_module against `modules`, which
            // is the same set `outlines`/`waves` were built from.
            result.diagnostics.emplace_back(
                Severity::Error, Stage::Internal,
                std::string("bootstrap emission failed: ") + e.what());
            result.exit_code = 1;
            return result;
        }
        try {
            natpy::codegen::write_if_changed(bootstrap_path, bootstrap_text);
            written_files.push_back(bootstrap_path);
        } catch (const std::exception& e) {
            result.diagnostics.emplace_back(
                Severity::Error, Stage::Backend,
                std::string("failed to write bootstrap TU: ") + e.what());
            result.exit_code = 3;
            return result;
        }
    }

    // A shared library's entry TU and its C header (shared-libraries.md I5, I6): the C entry points a host calls to
    // start and end the runtime and initialize the library's modules, and the pin that keeps it loaded.
    const std::string library_entry_path = out_dir + "/__natpy_library.cpp";
    const std::string library_header_name = shared_library_output
                                                ? natpy::codegen::library_entry_prefix(config.lib_name) + ".h"
                                                : std::string();
    std::string library_header_text;
    if (shared_library_output && !config.compile_only && !config.check_only) {
        natpy::codegen::LibraryEntryRequest entry;
        entry.library_name = config.lib_name;
        if (library_entry_function) {
            entry.main_module = main_module;
            entry.entry_name = config.entry_name;
        }
        const std::set<std::string> own(emitted_modules.begin(), emitted_modules.end());
        for (const std::vector<std::string>& wave : import_graph.waves) {
            for (const std::string& m : wave) {
                if (own.count(m) != 0) entry.modules.push_back(m);
            }
        }
        const std::string header_path = out_dir + "/" + library_header_name;
        try {
            natpy::codegen::write_if_changed(library_entry_path, natpy::codegen::emit_library_entry(entry));
            library_header_text = natpy::codegen::emit_library_c_header(entry);
            natpy::codegen::write_if_changed(header_path, library_header_text);
            written_files.push_back(library_entry_path);
            written_files.push_back(header_path);
        } catch (const std::exception& e) {
            result.diagnostics.emplace_back(Severity::Error, Stage::Backend,
                                             std::string("failed to write the library entry TU: ") + e.what());
            result.exit_code = 3;
            return result;
        }
    }

    // Resolve the runtime header directory. When NatPy is invoked from an
    // installed prefix we prefer <prefix>/include; otherwise we fall back to
    // the source-tree layout next to the repo checkout. The harness invokes
    // natpy from the repo root (it does not chdir), where
    // `runtime/include/natpy_rt/object.h` exists.
    std::string runtime_include_dir = resolve_runtime_include_dir(executable_path, install_prefix);
    std::error_code ec;
    if (runtime_include_dir.empty()) {
        result.diagnostics.emplace_back(
            Severity::Error, Stage::Backend,
            "NatPy runtime headers not found (looked for runtime/include/natpy_rt/object.h)");
        result.exit_code = 3;
        return result;
    }

    // Resolve the vendored SGCL include dir the same way as runtime_include_dir
    // above. Needed unconditionally (not just for the default GC mode) since
    // it is only ever a header search path -- unused, harmless #include
    // candidates in a --no-gc build.
    std::string sgcl_include_dir = resolve_sgcl_include_dir(executable_path, install_prefix);
    if (sgcl_include_dir.empty() && !config.no_gc) {
        result.diagnostics.emplace_back(
            Severity::Error, Stage::Backend,
            "SGCL headers not found (looked for third_party/sgcl/sgcl/sgcl.h); "
            "pass --no-gc to build without the default garbage collector");
        result.exit_code = 3;
        return result;
    }

    // Not fatal if missing: only the `zlib` stdlib module needs miniz.h.
    std::string miniz_include_dir = resolve_miniz_include_dir(executable_path, install_prefix);

    // Step D -- Assemble the CxxInvokeRequest. source_files is every emitted <module>.cpp (the
    // project's own; bundle modules link from their archives) plus the bootstrap TU (binary target
    // only); library targets omit the bootstrap.
    natpy::backend::CxxInvokeRequest req;
    req.emit_kind = emit_kind;
    req.cxx = config.cxx;
    req.optimize = config.optimize;
    req.debug = config.debug;
    req.flto = config.flto;
    req.section_gc = !config.no_section_gc;
    req.lto_cache = lto_cache_dir;
    req.verbose = config.verbose;
    req.windows_toolchain = parse_windows_toolchain(config);
    // The compile flags of each source language (project-config.md §7); `req` is the C++ one -- the emitted modules,
    // the bootstrap TU and the PCH -- and `compile_flags` keeps the others, and the C++ list as it is before the PCH
    // flags join `req.cxxflags`, for the extra sources, none of which uses the PCH.
    std::vector<std::string> memory_model_cxxflags;
    std::vector<std::string> memory_model_ldflags;
    apply_memory_model_backend_flags(config, memory_model_cxxflags, memory_model_ldflags);
    // What the linked bundles export to this build's compiles (library-bundles.md §5.2), expanded from this process's
    // environment before anything is compiled: a variable that is not defined is a usage error naming the bundle. The
    // flags join every language's list (so the emitted modules, the bootstrap TU, the PCH, the fallback bundles'
    // sources and the extra sources see them, and `req.cxxflags` is also what the link command carries).
    std::vector<BundleCompileExports> bundle_exports;
    for (const LoadedLibraryBundle& bundle : loaded_bundles) {
        const std::string label = bundle.name.empty() ? fs::path(bundle.bundle_dir).filename().string() : bundle.name;
        bundle_exports.push_back({label, bundle.export_ccflags, bundle.export_defines, bundle.export_include_dirs});
    }
    // Resolved early (only req.cxx/windows_toolchain are needed) so the
    // archive-link helpers and the object format below can already branch on compiler_type for
    // MSVC's positional-.lib linker convention, rather than the
    // GCC/Clang-style -l/-L flags they'd otherwise emit unconditionally.
    // Reused for the PCH step further down instead of a second resolve.
    natpy::backend::ResolvedToolchain rt = natpy::backend::resolve_toolchain(req);
    // A Visual Studio project is built by MSBuild's cl.exe (or clang-cl.exe, which reads the same command line),
    // which need not exist where the project is written.
    const bool vcxproj = !config.emit_vcxproj.empty();
    if (vcxproj) {
        rt.compiler_type = natpy::backend::CompilerType::MSVC;
        rt.msvc_target = false;
        rt.cxx_path = "cl.exe";
        rt.cache_wrapper.clear();
    }
    // Shared linkage adds its own settings to every compile (shared-libraries.md §3a): position-independent code on
    // ELF, and on COFF the defines that make this build's library -- and, in a build of `builtins`, the runtime --
    // export. The format follows the compiler natpy resolved, not merely the toolchain requested.
    const std::string slot_target_for_build =
        !config.target.empty() ? config.target : host_triple(parse_windows_toolchain(config));
    const ObjectFormat build_object_format =
        object_format_for(slot_target_for_build, natpy::backend::uses_msvc_abi(rt));
    if (config.linkage == "shared") {
        const bool owns_runtime = std::find(emitted_modules.begin(), emitted_modules.end(), "builtins") != emitted_modules.end();
        const std::string suffix = config.lib_name.empty()
                                       ? std::string()
                                       : natpy::codegen::library_identifier(config.lib_name);
        const ExportedCompileSettings linkage_settings =
            shared_build_compile_settings(build_object_format, suffix, owns_runtime);
        bundle_exports.push_back({"--linkage shared", linkage_settings.ccflags, linkage_settings.defines, {}});
    }
    std::string exports_error;
    const std::optional<ExportedCompileSettings> exported =
        collect_exported_compile_settings(bundle_exports, process_environment, &exports_error);
    if (!exported.has_value()) {
        result.diagnostics.emplace_back(Severity::Error, Stage::Backend, exports_error);
        result.exit_code = 2;
        return result;
    }
    const CompileFlags compile_flags = compose_compile_flags(config, memory_model_cxxflags, *exported);
    req.cxxflags = compile_flags.cxx;
    // An iOS-family shared library is a framework, whose Info.plist states the deployment target the compiles name.
    const bool apple_embedded = apple_embedded_target(slot_target_for_build);
    std::string framework_minimum_os;
    if (config.linkage == "shared" && apple_embedded) {
        const std::optional<std::string> minimum = apple_minimum_os_version(req.cxxflags);
        if (!minimum.has_value() && (config.emit == "library" || config.emit == "shared")) {
            result.diagnostics.emplace_back(
                Severity::Error, Stage::Backend,
                "a shared library for '" + slot_target_for_build + "' is a framework whose Info.plist needs the "
                "deployment target: pass it among the compile flags, as -target <arch>-apple-ios<version> or "
                "-mios-version-min=<version> (shared-libraries.md §3e)");
            result.exit_code = 2;
            return result;
        }
        framework_minimum_os = minimum.value_or("");
    }
    // The link line after the objects and the link inputs (library-bundles.md §5.2): each bundle's archives followed
    // by its export flags, in library order, then the user's --ldflags, then the memory model's.
    // A shared build links, and deploys, only the shared libraries it uses: those its modules import, the stdlib, and
    // what those were linked against in turn. Every other bundle the search found would become a load-time dependency
    // of the output for nothing.
    std::optional<std::set<std::string>> linked_bundle_names;
    if (config.linkage == "shared") {
        linked_bundle_names.emplace();
        std::vector<std::string> pending;
        for (const BundleDependency& dependency :
             collect_bundle_dependencies(emitted_modules, outlines, loaded_bundles, stdlib_index, true)) {
            pending.push_back(dependency.name);
        }
        while (!pending.empty()) {
            const std::string name = pending.back();
            pending.pop_back();
            if (!linked_bundle_names->insert(name).second) continue;
            for (const LoadedLibraryBundle& bundle : loaded_bundles) {
                if (bundle.name != name) continue;
                pending.insert(pending.end(), bundle.dependency_names.begin(), bundle.dependency_names.end());
            }
        }
    }
    if (!check_shared_dependency_pins(loaded_bundles, linked_bundle_names ? &*linked_bundle_names : nullptr, result)) {
        return result;
    }
    const auto bundle_linked = [&](const LoadedLibraryBundle& bundle) {
        return !linked_bundle_names.has_value() || bundle.name.empty() || linked_bundle_names->count(bundle.name) != 0;
    };
    if (emit_kind != natpy::backend::EmitKind::Pch && emit_kind != natpy::backend::EmitKind::Object) {
        for (const LoadedLibraryBundle& bundle : loaded_bundles) {
            if (!bundle_linked(bundle)) continue;
            // A source-fallback bundle (library-bundles.md §5.6) has no
            // archive to link -- its modules compile directly into this
            // build's own source_files instead, added below. An
            // interface-only bundle (a library build's dependency) has no
            // slot at all and links nothing.
            if (!bundle.source_fallback && !bundle.interface_only) {
                int link_exit_code = 3;
                if (!append_library_archive_link(bundle, req.ldflags, natpy::backend::uses_msvc_abi(rt),
                                                 result.diagnostics, link_exit_code)) {
                    result.exit_code = link_exit_code;
                    return result;
                }
            }
        }
    }
    req.ldflags.insert(req.ldflags.end(), config.ldflags.begin(), config.ldflags.end());
    // What linking the library's code needs, which it exports to its consumers' links, a shared library's own link
    // needs too: that link is where its code is linked (on a console, its system libraries and /NODEFAULTLIBs).
    if (shared_library_output) {
        for (const std::string& flag : config.export_ldflags) {
            ExportFlagExpansion expansion = expand_export_flag(flag, process_environment);
            if (!expansion.ok) {
                result.diagnostics.emplace_back(Severity::Error, Stage::Backend, "--export-ldflag: " + expansion.error);
                result.exit_code = 2;
                return result;
            }
            if (!expansion.value.empty()) req.ldflags.push_back(std::move(expansion.value));
        }
    }
    req.ldflags.insert(req.ldflags.end(), memory_model_ldflags.begin(), memory_model_ldflags.end());
    if (config.linkage == "shared" && emit_kind == natpy::backend::EmitKind::Binary) {
        const std::vector<std::string> program_flags = shared_program_link_flags(build_object_format, apple_embedded);
        req.ldflags.insert(req.ldflags.end(), program_flags.begin(), program_flags.end());
    }
    // No entry here needs to be quote-only anymore (req.quote_include_dirs
    // is left empty -- see cxx_invoke.cpp's build_cxx_argv/build_msvc_argv,
    // which both still honor it if a future case ever needs it again).
    // Every module name that could ever collide with a real C/C++ standard
    // header (`string.h`, `math.h`, `types.h`, ...) is root-level -- and a
    // root-level module is always emitted wrapped in its own
    // `<name>/__init__.h` directory (module_header_relpath(),
    // type_mapping.h), never as a bare `<name>.h` sitting directly in any
    // of these directories -- so plain `-I`/`/I` is safe everywhere:
    //   - out_dir: a module's own header is always same-directory, resolved
    //     via module_own_header_include() with no include-path dependency
    //     at all; this entry is only for a *cross*-module import (e.g.
    //     `#include "mypkg/shapes/__init__.h"` from an unrelated directory).
    //   - every loaded bundle's include/ dir (library-bundles.md §5.2): same
    //     cross-module-import need, for an imported bundle's module.
    // This is what lets a cross-module import resolve on MSVC at all, whose
    // `/I` has no quote-only mode the way Clang/GCC's `-iquote` does
    // (build_msvc_argv()).
    req.quote_include_dirs = {};
    req.include_dirs = {runtime_include_dir};
    if (!sgcl_include_dir.empty()) {
        req.include_dirs.push_back(sgcl_include_dir);
    }
    if (!miniz_include_dir.empty()) {
        req.include_dirs.push_back(miniz_include_dir);
    }
    // The directories the runtime prelude is read from: all a precompiled header shared through the compile cache is
    // compiled with.
    const std::vector<std::string> runtime_include_dirs = req.include_dirs;
    req.include_dirs.push_back(out_dir);
    for (const LoadedLibraryBundle& bundle : loaded_bundles) {
        req.include_dirs.push_back(bundle.include_dir);
    }
    // The include directories the bundles export follow every bundle's own include/ directory, and precede the
    // program's.
    for (const std::string& dir : exported->include_dirs) {
        if (std::find(req.include_dirs.begin(), req.include_dirs.end(), dir) == req.include_dirs.end()) {
            req.include_dirs.push_back(dir);
        }
    }
    // The program's own --include-dir directories come last, so no user header can shadow a runtime, emitted or
    // bundle header.
    req.include_dirs.insert(req.include_dirs.end(), config.include_dirs.begin(), config.include_dirs.end());
    if (!report_generated_header_collisions(emitted_modules, out_dir, exported->include_dirs, config.include_dirs,
                                            result.diagnostics)) {
        result.exit_code = 1;
        return result;
    }
    req.source_files.clear();
    // A unity build compiles the emitted modules a few to a translation unit (pipeline.md §7c): the unit's file only
    // includes their sources, by paths relative to itself, so the same modules give the same file in any out_dir. A
    // file group compiles its modules with flags of their own, and a Visual Studio project lists every module, so
    // either keeps one translation unit per module.
    if (config.unity_build > 1 && !vcxproj && config.file_groups.empty() && emitted_modules.size() > 1) {
        const fs::path unity_dir = fs::path(out_dir) / "__natpy_unity__";
        std::error_code unity_ec;
        fs::create_directories(extended_path(unity_dir), unity_ec);
        for (const std::vector<std::string>& unit : unity_units(emitted_modules, config.unity_build)) {
            std::string text = "// natpy unity translation unit (--unity-build): the modules below, compiled as one\n";
            for (const std::string& dotted_name : unit) {
                text += "#include \"../" + natpy::codegen::module_source_relpath(dotted_name) + "\"\n";
            }
            const std::string unit_path = (unity_dir / (unit.front() + ".cpp")).generic_string();
            try {
                natpy::codegen::write_if_changed(unit_path, text);
            } catch (const std::exception& e) {
                result.diagnostics.emplace_back(Severity::Error, Stage::Backend,
                                                 "failed to write '" + unit_path + "': " + e.what());
                result.exit_code = 3;
                return result;
            }
            written_files.push_back(unit_path);
            req.source_files.push_back(unit_path);
        }
    } else {
        for (const std::string& dotted_name : emitted_modules) {
            req.source_files.push_back(out_dir + "/" + natpy::codegen::module_source_relpath(dotted_name));
        }
    }
    // Source-fallback library bundles (library-bundles.md §5.6): every
    // module of a bundle with no precompiled slot for this build's
    // (target, backend) compiles from the bundle's own `src/` tree
    // directly into this build, exactly like an ordinary project module
    // above -- no separate archive-link step for that bundle (see the
    // append_library_archive_link guard above). The `.cpp` is staged into
    // this build's own `out_dir` first (rather than compiled in place
    // under the bundle) so the compiled `.o` never lands inside the bundle
    // directory -- a bundle is shared, read-only content, not a per-
    // consumer scratch/build area, and may not even be writable by the
    // consumer in a real deployment. `__lib_src__/<n>/` namespaces by
    // bundle index so two fallback bundles can never collide on a
    // same-named module's staged path.
    for (std::size_t bi = 0; bi < loaded_bundles.size(); ++bi) {
        const LoadedLibraryBundle& bundle = loaded_bundles[bi];
        if (!bundle.source_fallback) continue;
        for (const auto& [dotted_name, iface] : bundle.interfaces) {
            (void)iface;
            std::string source_rel = natpy::codegen::module_source_relpath(dotted_name);
            std::string header_rel = natpy::codegen::module_header_relpath(dotted_name);
            fs::path staged = fs::path(out_dir) / "__lib_src__" / std::to_string(bi) / source_rel;
            std::error_code stage_ec;
            fs::create_directories(extended_path(staged.parent_path()), stage_ec);
            fs::copy_file(extended_path(fs::path(bundle.src_dir + "/" + source_rel)), extended_path(staged),
                           fs::copy_options::overwrite_existing, stage_ec);
            if (stage_ec) {
                result.diagnostics.emplace_back(
                    Severity::Error, Stage::Backend,
                    "failed to stage '" + bundle.src_dir + "/" + source_rel + "': " + stage_ec.message());
                result.exit_code = 3;
                return result;
            }
            // The staged .cpp's own #include of its header
            // (module_own_header_include) is same-directory-relative, not
            // out_dir-rooted -- co-locate a copy of the header here too,
            // next to the staged .cpp. bundle.include_dir being on
            // include_dirs above resolves a *cross*-module include within
            // the bundle (out_dir-rooted text), but this module's *own*
            // header is a bare basename and needs the exact same directory
            // as the staged .cpp, which bundle.include_dir's own internal
            // layout (mirroring the dotted path) doesn't provide.
            fs::path staged_header = fs::path(out_dir) / "__lib_src__" / std::to_string(bi) / header_rel;
            fs::create_directories(extended_path(staged_header.parent_path()), stage_ec);
            fs::copy_file(extended_path(fs::path(bundle.include_dir + "/" + header_rel)), extended_path(staged_header),
                           fs::copy_options::overwrite_existing, stage_ec);
            if (stage_ec) {
                result.diagnostics.emplace_back(
                    Severity::Error, Stage::Backend,
                    "failed to stage '" + bundle.include_dir + "/" + header_rel + "': " + stage_ec.message());
                result.exit_code = 3;
                return result;
            }
            req.source_files.push_back(staged.string());
            written_files.push_back(staged.string());
            written_files.push_back(staged_header.string());
        }
    }
    if (!is_library) {
        req.source_files.push_back(bootstrap_path);
    }
    if (shared_library_output) {
        req.source_files.push_back(library_entry_path);
    }
    const ObjectFormat object_format = build_object_format;
    if (config.output.empty() && emit_kind == natpy::backend::EmitKind::Shared) {
        req.output = shared_library_names(object_format, natpy::backend::uses_msvc_abi(rt),
                                          shared_library_base_name(config), apple_embedded).dso;
    } else if (config.output.empty()) {
#ifdef _WIN32
        req.output = "a.exe";
#else
        req.output = "a.out";
#endif
    } else {
        req.output = config.output;
    }

    verbose_log(config, "S7: backend request: emit=" + config.emit +
                   " output=" + config.output +
                   " sources=" + std::to_string(req.source_files.size()));

    // Step Ea -- Precompiled header generation. Build a tiny wrapper header in out_dir that includes
    // the runtime prelude and compile it for this build (never fetched from an install: a PCH is only
    // valid for a TU built with matching flags). This keeps the artifact out of the runtime tree.
    //
    // The PCH extension depends on the compiler type:
    // - Clang: .pch (explicit -o <header>.pch)
    // - GCC: .gch (auto-named <header>.gch, no -o)
    // - MSVC: .pch (explicit /Fp<header>.pch -- same extension as Clang's,
    //   different underlying format/usage model: see the /Yc+/Yu handling
    //   below, MSVC's two-sided PCH model).
    //
    // The PCH is backend-specific (GC vs no-GC differ by -DNATPY_RT_NO_GC),
    // so we use a separate PCH file per backend.

    // `rt` was already resolved above (right after req.windows_toolchain
    // was set) so the archive-link helpers could branch on compiler_type;
    // reused here rather than resolved a second time.
    const bool is_msvc = rt.compiler_type == natpy::backend::CompilerType::MSVC;
    std::string pch_ext = (rt.compiler_type == natpy::backend::CompilerType::Clang || is_msvc) ? ".pch" : ".gch";

    const std::string pch_suffix = config.no_gc ? "no_gc" : "gc";
    const std::string pch_header_name = "natpy_pch_" + pch_suffix + ".h";
    std::string pch_header_path = out_dir + "/" + pch_header_name;
    std::string pch_path = pch_header_path + pch_ext;
    // MSVC only: the object file the PCH-owning wrapper TU compiles to (see
    // the /Yc branch of build_msvc_argv). MSVC's linker requires this exact
    // object in the final link whenever any other TU consumes the PCH via
    // /Yu -- populated below, and appended to obj_files near the compile
    // loop if it exists on disk.
    const std::string msvc_pch_obj_path = is_msvc ? pch_header_path + ".obj" : std::string{};

    // An MSVC `/GL` object compiled with `/Yu` keeps a reference to the .pch, and the consumer's `/LTCG` code
    // generation opens it again (C1083, then LNK1257, when it is gone). A library is linked on other machines
    // and after its build tree is cleaned, so an MSVC LTO library is built without the PCH, which is
    // library-bundles.md section 5.7's requirement that a bundle's archive is self-contained.
    const bool msvc_lto_library = is_msvc && config.flto && is_library;
    ContentCompilerIdentities content_compiler_ids;
    // The shared PCH of a compile cache (below): its portable key, which a translation unit's cache key holds instead
    // of the PCH's bytes (they record the absolute paths of the headers read), and the directory it is stored in.
    std::string shared_pch_key;
    std::string shared_pch_dir;
    if (!config.no_pch && !msvc_lto_library && !pch_header_path.empty() && emit_kind != backend::EmitKind::Pch) {
        // With a compile cache, every build with the same inputs shares one PCH, stored in the cache under the key of
        // those inputs (pipeline.md §7b). Clang only: it loads a PCH by path (`-include-pch`), where GCC finds its `.gch`
        // beside the header a TU includes and MSVC's PCH comes with an object the link needs. The shared PCH is compiled
        // with the runtime's own include directories alone -- the prelude reads nothing else, and a translation unit
        // may add directories to a PCH's -- so neither this build's out_dir nor a library bundle's versioned directory
        // is recorded in it.
        const bool shared_pch =
            !config.compile_cache.empty() && !vcxproj && rt.compiler_type == natpy::backend::CompilerType::Clang;
        const std::vector<std::string>& pch_include_dirs = shared_pch ? runtime_include_dirs : req.include_dirs;

        std::string pch_content = "// natpy precompiled-header wrapper\n";
        // Every backend precompiles only the runtime prelude: a PCH is deserialized in full by every TU
        // using it, so adding the stdlib module headers measured slower than no PCH at all (0.80s vs
        // 0.66s, against 0.32s for the prelude alone). The compile-flag fingerprint makes the wrapper
        // (a freshness input) change whenever a flag the PCH depends on changes.
        std::string flag_key = config.optimize + (config.debug ? "|g" : "") + (config.flto ? "|lto" : "") +
                               (config.no_gc ? "|no_gc" : "|gc") + "|" + config.windows_toolchain;
        // The composed C++ flags (--ccflags, the -D defines, --cxxflags, the memory model's) and the include path
        // are what every translation unit using the PCH is compiled with; a PCH built with other ones is invalid.
        for (const std::string& f : req.cxxflags) flag_key += "|" + f;
        for (const std::string& dir : pch_include_dirs) flag_key += "|-I" + dir;
        // Bumped whenever the way a PCH is built changes under unchanged inputs (2: the MSVC PCH takes the objects'
        // optimization flags; 3: the wrapper no longer names the natpy version, the PCH's command line is part of
        // its fingerprint instead), so a PCH from before the change is rebuilt instead of failing with C4653.
        pch_content += "// pch-abi: 3\n";
        pch_content += "// flags: " + std::to_string(std::hash<std::string>{}(flag_key)) + "\n";
        pch_content += "#include \"natpy_rt/natpy.h\"\n";

        // The PCH is always built here, never fetched from an install
        // prefix. A PCH is only valid for a translation unit compiled with a
        // matching target and flags, so one shipped by whoever built natpy
        // cannot be trusted on a consumer's machine ("PCH file was compiled
        // for the target ... but the current translation unit is being
        // compiled for target ..." is what a fresh install actually produced).
        // Precompiling just the runtime prelude is cheap enough that reusing
        // one would not pay for the coupling.
        natpy::backend::CxxInvokeRequest pch_req;
        pch_req.emit_kind = natpy::backend::EmitKind::Pch;
        pch_req.cxx = req.cxx;
        pch_req.std_version = req.std_version;
        pch_req.optimize = req.optimize;
        pch_req.debug = req.debug;
        pch_req.flto = req.flto;
        pch_req.section_gc = req.section_gc;
        pch_req.lto_cache = req.lto_cache;
        pch_req.verbose = req.verbose;
        pch_req.windows_toolchain = req.windows_toolchain;
        pch_req.cxxflags = req.cxxflags;
        pch_req.include_dirs = pch_include_dirs;
        if (!shared_pch) pch_req.quote_include_dirs = req.quote_include_dirs;
        pch_req.no_cache_wrapper = shared_pch;
        if (rt.compiler_type == natpy::backend::CompilerType::Clang && !is_msvc) {
            // A PCH records the mtime of every file it read and Clang rejects it when one differs, even
            // when the bytes are the same (a checkout rewrites unchanged headers). With this flag it
            // compares content instead, which is what pch_fingerprint below has already decided on.
            pch_req.cxxflags.push_back("-fpch-validate-input-files-content");
        }

        // The command the PCH is compiled with, its file names aside, is part of its fingerprint: it holds every flag
        // natpy itself adds, which another natpy may change under an unchanged wrapper. The natpy version is not: a
        // natpy that compiles the same PCH from the same inputs reuses it.
        std::string pch_command;
        std::string portable_pch_command;
        if (!vcxproj) {
            natpy::backend::CxxInvokeRequest probe = pch_req;
            probe.source_files = {"{wrapper}"};
            probe.output = "{pch}";
            if (is_msvc) {
                probe.msvc_pch_header = "{wrapper}";
                probe.msvc_pch_path = "{pch}";
            }
            const compile_cache::PathMap command_paths(
                {{"rt", runtime_include_dir}, {"sgcl", sgcl_include_dir}, {"miniz", miniz_include_dir}}, {}, true);
            for (const std::string& token : natpy::backend::build_cxx_argv(probe, rt)) {
                pch_command += token + "\n";
                portable_pch_command += command_paths.key(token) + "\n";
            }
        }

        if (shared_pch) {
            // Whoever builds the shared PCH first publishes it: the wrapper is written once (its content is part of
            // the key), the PCH compiled to a temporary name and renamed into place, so a PCH under its final name is
            // always whole. Two builds racing on it both compile it; one rename wins.
            // Its key is portable (the runtime's directories named, not spelled out), so that the objects compiled
            // with it are shared between checkouts; its bytes are not, so it is stored per spelling of those paths.
            shared_pch_key = pch_fingerprint(pch_content, content_compiler_ids.get(rt), runtime_include_dir,
                                             sgcl_include_dir, portable_pch_command);
            ContentHash stored_as;
            stored_as.field(shared_pch_key);
            stored_as.field(pch_command);
            const compile_cache::Store store(config.compile_cache);
            shared_pch_dir = store.pch_dir(stored_as.hex()).generic_string();
            const fs::path shared_header = fs::path(shared_pch_dir) / pch_header_name;
            fs::path shared_pch_path = shared_header;
            shared_pch_path += pch_ext;
            std::error_code shared_ec;
            if (fs::exists(extended_path(shared_pch_path), shared_ec)) {
                verbose_log(config, "S7: shared precompiled header " + shared_pch_path.generic_string());
            } else {
                if (!fs::exists(extended_path(shared_header), shared_ec)) {
                    compile_cache::write_atomically(shared_header, pch_content);
                }
                const fs::path building = compile_cache::temporary_beside(shared_pch_path);
                pch_req.source_files = {shared_header.generic_string()};
                pch_req.output = building.generic_string();
                verbose_log(config, "S7: generating shared precompiled header " + shared_pch_path.generic_string());
                const natpy::backend::CxxInvokeResult pch_cr = natpy::backend::invoke_backend(pch_req);
                if (pch_cr.ok) {
                    fs::rename(extended_path(building), extended_path(shared_pch_path), shared_ec);
                } else {
                    verbose_log(config, "S7: precompiled header generation failed, falling back to no PCH: " +
                                            pch_cr.combined_output);
                }
                std::error_code ignored;
                fs::remove(extended_path(building), ignored);
            }
            // Missing after all (a failed build): no -include-pch below, every TU compiles without a PCH.
            pch_path = shared_pch_path.generic_string();
        } else {
            try {
                natpy::codegen::write_if_changed(pch_header_path, pch_content);
                written_files.push_back(pch_header_path);
                written_files.push_back(pch_path);
                written_files.push_back(pch_stamp_path(pch_path).string());
                if (!msvc_pch_obj_path.empty()) written_files.push_back(msvc_pch_obj_path);
            } catch (const std::exception& e) {
                verbose_log(config, std::string("S7: failed to write pch wrapper: ") + e.what());
            }

            // Whether the PCH built earlier is still the PCH of these inputs is decided by content, never by mtime
            // (pch_freshness.h): the fingerprint covers the wrapper text, the compiler and its command line and every
            // runtime and SGCL header the prelude includes, and is recorded beside the PCH when it is built.
            const std::string pch_print =
                vcxproj ? std::string()
                        : pch_fingerprint(pch_content, rt.cxx_path, runtime_include_dir, sgcl_include_dir, pch_command);
            const bool pch_fresh = vcxproj || (!config.rebuild_pch && pch_is_fresh(pch_path, pch_print));
            if (vcxproj) {
                // MSBuild precompiles the header itself, from the same wrapper TU (visual-studio.md §2).
                try {
                    natpy::codegen::write_if_changed(pch_header_path + ".cpp",
                                                     "// natpy MSVC precompiled-header wrapper TU\n#include \"" +
                                                         pch_header_name + "\"\n");
                } catch (const std::exception& e) {
                    verbose_log(config, std::string("S7: failed to write MSVC pch wrapper .cpp: ") + e.what());
                }
            } else if (!pch_fresh) {
                discard_pch(pch_path);
                verbose_log(config, "S7: generating precompiled header " + pch_path);
                if (is_msvc) {
                    // MSVC's /Yc cannot precompile a bare header (unlike
                    // Clang/GCC's `-x c++-header`); it needs a .cpp
                    // translation unit that #includes the header. Write a
                    // trivial wrapper .cpp alongside the wrapper header
                    // already written above.
                    std::string pch_wrapper_cpp_path = pch_header_path + ".cpp";
                    std::string pch_wrapper_cpp_content =
                        "// natpy MSVC precompiled-header wrapper TU\n"
                        "#include \"" + pch_header_name + "\"\n";
                    try {
                        natpy::codegen::write_if_changed(pch_wrapper_cpp_path, pch_wrapper_cpp_content);
                        written_files.push_back(pch_wrapper_cpp_path);
                    } catch (const std::exception& e) {
                        verbose_log(config, std::string("S7: failed to write MSVC pch wrapper .cpp: ") + e.what());
                    }
                    pch_req.source_files = {pch_wrapper_cpp_path};
                    pch_req.msvc_pch_header = pch_header_name;
                    pch_req.msvc_pch_path = pch_path;
                    pch_req.output = msvc_pch_obj_path;
                } else {
                    if (rt.compiler_type == natpy::backend::CompilerType::Clang) pch_req.output = pch_path;
                    pch_req.source_files = {pch_header_path};
                }
                natpy::backend::CxxInvokeResult pch_cr =
                    natpy::backend::invoke_backend(pch_req);
                if (!pch_cr.ok) {
                    // No PCH, and no record of one: a stale file left behind must not reach the compiler.
                    discard_pch(pch_path);
                    verbose_log(
                        config,
                        "S7: precompiled header generation failed, "
                        "falling back to no PCH: " + pch_cr.combined_output);
                } else {
                    record_pch_fingerprint(pch_path, pch_print);
                    verbose_log(config, "S7: precompiled header ready");
                }
            } else {
                verbose_log(config, "S7: pch up-to-date, skipping");
            }
        }


        if (is_msvc) {
            // Structured fields, not cxxflags tokens: build_msvc_argv()
            // translates these into /Yu+/Fp+/FI on every subsequent
            // compiling TU (Object emit kind) that copies req's fields --
            // see the compile loop below. -include/-x are Clang/GCC-only
            // spellings cl.exe does not accept.
            //
            // Only set when the .pch file actually exists on disk: unlike
            // Clang/GCC's `-include <header>` (which degrades gracefully to
            // an ordinary header include when no .pch artifact exists),
            // MSVC's /Yu hard-errors (C1083 "Cannot open precompiled header
            // file") if /Fp doesn't point at a real .pch -- so a failed
            // generation attempt above must NOT leave these fields set, or
            // every subsequent compile in this build fails outright instead
            // of falling back to no-PCH.
            std::error_code pch_exists_ec;
            if (vcxproj || fs::exists(pch_path, pch_exists_ec)) {
                req.msvc_pch_header = pch_header_name;
                req.msvc_pch_path = pch_path;
            }
        } else if (rt.compiler_type == natpy::backend::CompilerType::Clang) {
            // Clang needs the PCH named explicitly. It does NOT auto-discover
            // a `<header>.pch`/`.gch` sibling from `-include <header>` the way
            // GCC does -- it silently parses the wrapper header as ordinary
            // text instead, so the generated PCH is never read and the whole
            // mechanism is inert. Guarded on the artifact existing because,
            // unlike `-include`, `-include-pch` hard-errors when the file is
            // missing, which would turn a failed generation above into a
            // failed build rather than a fallback to no-PCH.
            std::error_code clang_pch_ec;
            if (fs::exists(pch_path, clang_pch_ec)) {
                // Content validation applies to the compiles that load the PCH as well as to the one that built it.
                req.cxxflags.push_back("-fpch-validate-input-files-content");
                req.cxxflags.push_back("-include-pch");
                req.cxxflags.push_back(pch_path);
            }
        } else {
            // GCC: `-include <header>` genuinely finds the `<header>.gch`
            // sibling, and degrades to a plain textual include without one.
            req.cxxflags.push_back("-include");
            req.cxxflags.push_back(pch_header_name);
        }
    } else if (config.no_pch && emit_kind != backend::EmitKind::Pch) {
        verbose_log(config, "S7: --no-pch set, skipping precompiled header (each TU compiles standalone, "
                             "cacheable by content hash under ccache)");
    }

    // Extra native sources (project-config.md §7). Each is compiled as the language its extension names, with that
    // language's flags -- taken from `compile_flags`, so without the PCH flags `req.cxxflags` may have gained, because
    // no extra source uses the PCH -- into <out_dir>/__natpy_extra__/<index>_<stem>.o (never next to the user's
    // source), in the same parallel batch as the modules.
    struct ExtraSourceJob {
        std::string source;
        natpy::backend::SourceLanguage language;
        std::string object;
    };
    std::vector<ExtraSourceJob> extra_jobs;
    for (std::size_t i = 0; i < config.extra_sources.size(); ++i) {
        const std::optional<natpy::backend::SourceLanguage> language =
            natpy::backend::source_language_for_path(config.extra_sources[i]);
        if (!language.has_value()) {  // validate_native_build_inputs refused this at the start of the run
            result.diagnostics.emplace_back(Severity::Error, Stage::Backend,
                                             "--extra-source '" + config.extra_sources[i] +
                                                 "' has an unsupported extension");
            result.exit_code = 2;
            return result;
        }
        extra_jobs.push_back({config.extra_sources[i], *language, extra_object_path(out_dir, i, config.extra_sources[i])});
    }
    if (!extra_jobs.empty()) {
        std::error_code extra_dir_ec;
        fs::create_directories(out_dir + "/__natpy_extra__", extra_dir_ec);
    }
    const std::size_t module_source_count = req.source_files.size();

    // Step E -- Compile each .cpp to .o, then link into the final artifact.
    // Both sub-steps are timed separately so the user can distinguish C++
    // compilation cost from link cost.
    verbose_log(config, "S7: compiling " + std::to_string(module_source_count + extra_jobs.size()) +
                            " source file(s) (" + std::to_string(extra_jobs.size()) + " extra)");

    {   // ---- compile phase ----
        // Each source file is an independent compiler subprocess -- fanned
        // out across the -j worker pool (cxx_invoke.cpp's run_process() is
        // self-contained per call, no shared state between invocations).
        // This is usually the single largest wall-clock cost of a build at
        // the target project scale (200-900 files), so it matters the most
        // of any stage here. Merged back in the fixed order of the modules'
        // `req.source_files`, then the extra sources, afterward -- not
        // completion order -- so the first-reported compile failure and the
        // order of the object lists (which feed the link command's argv)
        // both stay byte-identical to a serial (`-j1`) run.
        auto compile_start = std::chrono::steady_clock::now();

        struct CompileResult {
            bool ok = false;
            bool reused = false;  // up to date: the recorded object is this TU's, nothing was spawned
            bool cached = false;  // the object came from the compile cache, nothing was spawned
            std::string obj;
            std::optional<std::string> pre_spawn_error;
            std::optional<std::string> failure_diagnostic;
            std::optional<incremental::TuRecord> record;
        };
        incremental::FileHashes file_hashes;
        CompilerIdentities compiler_ids;
        // The compile cache several builds share (pipeline.md §7b). Its paths are portable -- this out_dir and the
        // versions of the bundles searched abstracted away -- unless the objects record paths (debug information).
        std::optional<compile_cache::Store> cache_store;
        std::optional<compile_cache::PathMap> cache_paths;
        if (!config.compile_cache.empty() && !vcxproj) {
            bool records_paths = req.debug;
            for (const std::string& flag : req.cxxflags) {
                if ((flag.rfind("-g", 0) == 0 && flag != "-g0") || flag == "/Z7" || flag == "/Zi" || flag == "/ZI") {
                    records_paths = true;
                }
            }
            cache_store.emplace(config.compile_cache);
            cache_paths.emplace(std::vector<std::pair<std::string, std::string>>{{"out", out_dir},
                                                                                  {"rt", runtime_include_dir},
                                                                                  {"sgcl", sgcl_include_dir},
                                                                                  {"miniz", miniz_include_dir},
                                                                                  {"pch", shared_pch_dir}},
                                req.include_dirs, !records_paths);
        }
        // The files a compile read (its depfile) are what both the incremental state and the compile cache check.
        const bool record_deps = incremental_build || cache_store.has_value();
        // A translation unit's key covers its command line (the output and depfile paths included), its compiler's
        // identity, the PCH it loads and the content of every file it read last time; a TU is reused only when that
        // key and the content of its recorded object are both unchanged.
        const bool msvc_deps = rt.compiler_type == natpy::backend::CompilerType::MSVC;
        std::vector<CompileResult> compile_results(module_source_count + extra_jobs.size());
        std::vector<std::size_t> compile_indices(compile_results.size());
        for (std::size_t i = 0; i < compile_indices.size(); ++i) compile_indices[i] = i;

        // The file-group identity of every translation unit that a group can select: an emitted module (its `.py`,
        // the first `emitted_modules.size()` sources) or an extra native source. The fallback-bundle sources and the
        // bootstrap TU have none.
        std::vector<std::string> group_keys(compile_results.size());
        // In a Visual Studio project, the requests the compiles would have been spawned with (visual-studio.md §2).
        std::vector<natpy::backend::CxxInvokeRequest> vs_compiles(compile_results.size());
        if (!config.file_groups.empty()) {
            for (std::size_t i = 0; i < emitted_modules.size() && i < module_source_count; ++i) {
                group_keys[i] = file_group_key(modules.at(emitted_modules[i]).file_path);
            }
            for (std::size_t j = 0; j < extra_jobs.size(); ++j) {
                group_keys[module_source_count + j] = file_group_key(extra_jobs[j].source);
            }
        }

        parallel_for(compile_indices, jobs, [&](std::size_t i) {
            CompileResult& r = compile_results[i];

            natpy::backend::CxxInvokeRequest compile_req;
            compile_req.emit_kind = natpy::backend::EmitKind::Object;
            compile_req.std_version = req.std_version;
            compile_req.optimize = req.optimize;
            compile_req.debug = req.debug;
            compile_req.flto = req.flto;
            compile_req.section_gc = req.section_gc;
            compile_req.lto_cache = req.lto_cache;
            compile_req.verbose = req.verbose;
            compile_req.windows_toolchain = req.windows_toolchain;
            // A file a group selects is compiled with the group's optimization, LTO and flags -- and without the
            // precompiled header, which was built with the build's own and is only valid for them.
            std::optional<TuSettings> grouped;
            if (!group_keys[i].empty()) {
                TuSettings settings = tu_settings(config, memory_model_cxxflags, compile_flags, config.file_groups,
                                                  file_group_members, group_keys[i], *exported);
                if (settings.grouped) grouped = std::move(settings);
            }
            if (grouped.has_value()) {
                compile_req.optimize = grouped->optimize;
                compile_req.flto = grouped->flto;
            }
            // ldflags deliberately omitted (link step only).
            compile_req.include_dirs = req.include_dirs;
            compile_req.quote_include_dirs = req.quote_include_dirs;

            std::string src;
            std::string language_name = "C++";
            if (i < module_source_count) {
                src = req.source_files[i];
                compile_req.round_each_op =
                    config.no_stdlib && src == out_dir + "/" + natpy::codegen::module_source_relpath("random");
                // Derive the .o path: replace trailing .cpp with .o.
                std::string obj = src;
                if (obj.size() >= 4 && obj.substr(obj.size() - 4) == ".cpp") {
                    obj.replace(obj.size() - 4, 4, ".o");
                } else {
                    obj += ".o";
                }
                r.obj = obj;
                compile_req.cxx = req.cxx;
                if (grouped.has_value()) {
                    compile_req.cxxflags = grouped->flags.cxx;   // no precompiled-header flags
                } else {
                    compile_req.msvc_pch_header = req.msvc_pch_header;
                    compile_req.msvc_pch_path = req.msvc_pch_path;
                    compile_req.cxxflags = req.cxxflags;   // includes -DNATPY_RT_NO_GC etc.
                }
            } else {
                const ExtraSourceJob& job = extra_jobs[i - module_source_count];
                src = job.source;
                r.obj = job.object;
                language_name = language_label(job.language);
                compile_req.cxx = extra_source_compiler(config, job.language);
                compile_req.language = job.language;
                compile_req.cxxflags = (grouped.has_value() ? grouped->flags : compile_flags).for_language(job.language);
                compile_req.native_source = true;
            }
            compile_req.rtti = config.rtti;
            compile_req.source_files = {src};
            compile_req.output = r.obj;
            if (vcxproj) {
                vs_compiles[i] = std::move(compile_req);
                r.ok = true;
                return;
            }

            std::vector<std::string> key_parts;
            std::string loaded_pch;
            std::optional<natpy::backend::ResolvedToolchain> tu_rt;
            compile_req.no_cache_wrapper = cache_store.has_value();
            if (record_deps) {
                compile_req.dep_file = r.obj + (msvc_deps ? ".deps.json" : ".d");
                tu_rt = natpy::backend::resolve_toolchain(compile_req);
                key_parts = natpy::backend::build_cxx_argv(compile_req, *tu_rt);
                key_parts.push_back(compiler_ids.get(*tu_rt));
                std::error_code pch_ec;
                if (!grouped.has_value() && i < module_source_count && fs::exists(pch_path, pch_ec)) loaded_pch = pch_path;
            }
            if (incremental_build) {
                auto prev = previous_state.tus.find(r.obj);
                if (prev != previous_state.tus.end()) {
                    std::vector<std::string> inputs = prev->second.deps;
                    if (!loaded_pch.empty()) inputs.push_back(loaded_pch);
                    const std::optional<std::string> object_hash = incremental::hash_file(r.obj);
                    const std::optional<std::string> key =
                        object_hash == prev->second.object_hash ? incremental::work_key(key_parts, inputs, file_hashes)
                                                                : std::nullopt;
                    if (key.has_value() && *key == prev->second.key) {
                        r.ok = true;
                        r.reused = true;
                        r.record = prev->second;
                        return;
                    }
                }
            }

            // The compile cache's key: the command line in portable form (the compiler's own identity, last in
            // key_parts, replaced by its content identity), the source's content and the PCH's. An entry serves this
            // compile when every file one of its variants read still has the content it had then.
            std::string cache_key;
            if (cache_store.has_value()) {
                ContentHash hash;
                hash.field("natpy-compile-cache translation unit");
                for (std::size_t t = 0; t + 1 < key_parts.size(); ++t) hash.field(cache_paths->key(key_parts[t]));
                hash.field(content_compiler_ids.get(*tu_rt));
                hash.field(file_hashes.get(src).value_or("unreadable"));
                hash.field(loaded_pch.empty()           ? std::string()
                           : !shared_pch_key.empty() ? shared_pch_key
                                                     : file_hashes.get(loaded_pch).value_or("unreadable"));
                cache_key = hash.hex();
                for (const compile_cache::Variant& variant : cache_store->variants(cache_key)) {
                    std::vector<std::string> deps;
                    bool same = true;
                    for (const compile_cache::Dep& dep : variant.deps) {
                        const std::optional<std::string> local = cache_paths->local(dep.path);
                        if (!local.has_value() || file_hashes.get(*local) != dep.hash) {
                            same = false;
                            break;
                        }
                        deps.push_back(*local);
                    }
                    if (!same || !cache_store->fetch_object(variant.object_hash, r.obj)) continue;
                    r.ok = true;
                    r.cached = true;
                    if (incremental_build) {
                        std::vector<std::string> inputs = deps;
                        if (!loaded_pch.empty()) inputs.push_back(loaded_pch);
                        const std::optional<std::string> key = incremental::work_key(key_parts, inputs, file_hashes);
                        if (key.has_value()) r.record = incremental::TuRecord{*key, variant.object_hash, std::move(deps)};
                    }
                    return;
                }
            }

            if (record_deps) {
                // A compiler or wrapper that leaves the depfile alone must not record the previous compile's list.
                std::error_code dep_ec;
                fs::remove(extended_path(fs::path(compile_req.dep_file)), dep_ec);
            }
            natpy::backend::CxxInvokeResult cr = natpy::backend::invoke_backend(compile_req);

            if (!cr.error_message.empty()) {
                verbose_log(config, "S7: compile FAILED (pre-spawn): " + cr.error_message);
                r.pre_spawn_error = cr.error_message;
                return;
            }
            if (!cr.ok) {
                verbose_log(config, "S7: compile FAILED (exit code " +
                                std::to_string(cr.exit_code) + ") for " + src);
                const std::string output = natpy::backend::abbreviate_failure_output(cr.combined_output, 8 * 1024);
                r.failure_diagnostic = language_name + " compilation of '" + src + "' failed with exit code " +
                                        std::to_string(cr.exit_code) + ":\n" + output;
                return;
            }
            r.ok = true;
            if (record_deps) {
                // The files the compiler read, as absolute paths: the next build may run from another directory.
                std::ifstream dep_in(extended_path(fs::path(compile_req.dep_file)), std::ios::binary);
                std::ostringstream dep_text;
                dep_text << dep_in.rdbuf();
                std::vector<std::string> deps = msvc_deps ? incremental::parse_msvc_source_dependencies(dep_text.str())
                                                          : incremental::parse_make_depfile(dep_text.str());
                std::error_code abs_ec;
                for (std::string& dep : deps) {
                    const fs::path absolute = fs::absolute(fs::path(dep), abs_ec);
                    if (!abs_ec) dep = absolute.lexically_normal().string();
                }
                const std::optional<std::string> object_hash = incremental::hash_file(r.obj);
                // No dependency list means nothing to check a later build against: such a TU is neither recorded
                // nor cached.
                if (cache_store.has_value() && !deps.empty() && object_hash.has_value()) {
                    compile_cache::Variant variant{*object_hash, {}};
                    bool complete = true;
                    for (const std::string& dep : deps) {
                        const std::optional<std::string> dep_hash = file_hashes.get(dep);
                        if (!dep_hash.has_value()) {
                            complete = false;
                            break;
                        }
                        variant.deps.push_back({cache_paths->key(dep), *dep_hash});
                    }
                    if (complete) cache_store->put(cache_key, r.obj, variant);
                }
                if (incremental_build) {
                    std::vector<std::string> inputs = deps;
                    if (!loaded_pch.empty()) inputs.push_back(loaded_pch);
                    const std::optional<std::string> key = incremental::work_key(key_parts, inputs, file_hashes);
                    if (!deps.empty() && key.has_value() && object_hash.has_value()) {
                        r.record = incremental::TuRecord{*key, *object_hash, std::move(deps)};
                    }
                }
            }
        });

        // The modules' objects (and the bootstrap's), then the extra sources' in `--extra-source` order.
        std::vector<std::string> obj_files;
        std::vector<std::string> extra_obj_files;
        std::size_t reused_objects = 0;
        std::size_t cached_objects = 0;
        for (std::size_t i = 0; i < compile_results.size(); ++i) {
            CompileResult& r = compile_results[i];
            if (r.pre_spawn_error.has_value()) {
                result.diagnostics.emplace_back(
                    Severity::Error, Stage::Backend,
                    "backend error: " + *r.pre_spawn_error);
                result.exit_code = 3;
                return result;
            }
            if (r.failure_diagnostic.has_value()) {
                result.diagnostics.emplace_back(Severity::Error, Stage::Backend, *r.failure_diagnostic);
                result.exit_code = 3;
                return result;
            }
            if (r.record.has_value()) next_state.tus[r.obj] = *r.record;
            if (r.reused) ++reused_objects;
            if (r.cached) ++cached_objects;
            written_files.push_back(r.obj);
            if (record_deps) {
                written_files.push_back(r.obj + (msvc_deps ? ".deps.json" : ".d"));
            }
            (i < module_source_count ? obj_files : extra_obj_files).push_back(std::move(r.obj));
        }
        if (incremental_build) {
            verbose_log(config, "S7: " + std::to_string(reused_objects) + "/" + std::to_string(compile_results.size()) +
                                    " objects up to date");
        }
        if (cache_store.has_value()) {
            verbose_log(config, "S7: " + std::to_string(cached_objects) + "/" + std::to_string(compile_results.size()) +
                                    " objects from the compile cache");
        }

        if (!msvc_pch_obj_path.empty() && !vcxproj) {
            std::error_code pch_obj_ec;
            if (fs::exists(msvc_pch_obj_path, pch_obj_ec)) {
                obj_files.push_back(msvc_pch_obj_path);
            }
        }

        if (vcxproj) {
            natpy::backend::CxxInvokeRequest link_req = req;
            // A shared library is a DLL configuration, a library bundle's included: its import library and program
            // database beside it, named as natpy's own build names them (shared-libraries.md §3b).
            natpy::backend::EmitKind vs_emit_kind = emit_kind;
            if (shared_library_output) {
                vs_emit_kind = natpy::backend::EmitKind::Shared;
                link_req.emit_kind = natpy::backend::EmitKind::Shared;
                if (config.emit == "library") {
                    const fs::path dir = config.output.empty() ? fs::path(out_dir) : fs::path(config.output);
                    link_req.output =
                        (dir / shared_library_names(object_format, true, shared_library_base_name(config)).dso)
                            .string();
                }
                // Absolute: MSBuild runs link.exe from the project's directory, not natpy's.
                link_req.output = absolute_string(link_req.output);
                const std::string dir_text = fs::path(link_req.output).parent_path().string();
                append_flags(link_req.ldflags,
                             shared_library_link_flags(object_format, true, dir_text,
                                                       shared_library_names_for_output(object_format, true,
                                                                                       link_req.output)));
            }
            // Deployed now, by content, as a build deploys: natpy runs again before every MSBuild build of the
            // project (visual-studio.md §6), so the files are in place by the time the program runs.
            if (config.emit != "library" && (config.linkage == "shared" || !config.runtime_files.empty()) &&
                !config.no_deploy &&
                !deploy_runtime_files(loaded_bundles, linked_bundle_names ? &*linked_bundle_names : nullptr,
                                      absolute_string(link_req.output), false, config,
                                      incremental::recorded_files(out_dir), written_files, result.diagnostics)) {
                result.exit_code = 3;
                return result;
            }
            link_req.source_files = obj_files;
            link_req.source_files.insert(link_req.source_files.end(), extra_obj_files.begin(), extra_obj_files.end());
            link_req.source_files.insert(link_req.source_files.end(), config.native_archives.begin(),
                                         config.native_archives.end());
            link_req.source_files.insert(link_req.source_files.end(), config.link_inputs.begin(),
                                         config.link_inputs.end());
            std::vector<std::string> compiled = obj_files;
            compiled.insert(compiled.end(), extra_obj_files.begin(), extra_obj_files.end());
            VsProjectInputs inputs{config, executable_path, out_dir, vs_emit_kind, req, vs_compiles, compiled,
                                   link_req, pch_header_path, emitted_modules, modules};
            std::string project_path;
            const std::string error = write_visual_studio_project(inputs, result.diagnostics, project_path);
            if (!error.empty()) {
                result.diagnostics.emplace_back(Severity::Error, Stage::Backend, error);
                result.exit_code = 3;
                return result;
            }
            result.diagnostics.emplace_back(Severity::Note, Stage::Backend, "wrote the Visual Studio project " + project_path);
            return result;
        }

        auto compile_end = std::chrono::steady_clock::now();
        result.timing.compile_ms =
            std::chrono::duration<double, std::milli>(compile_end - compile_start).count();

        // ---- link phase ----
        // Step F -- `--emit library` produces the whole `.natpylib` bundle
        // tree in one call: a real `ar`/`llvm-ar` archive (rather than
        // EmitKind::Static's own undifferentiated link-style invocation --
        // see cxx_invoke.h's comment on create_static_archive), one `.ntpi`
        // per project module, a copy of each module's generated header, and
        // the manifest (library-bundles.md §5.1). Every other emit kind
        // (binary/static/shared) is unchanged below.
        const bool msvc_link = natpy::backend::uses_msvc_abi(rt);
        // The flags naming a shared library linked to `output` (shared-libraries.md); none for anything else.
        auto shared_library_link_flags_for = [&](const std::string& output) -> std::vector<std::string> {
            if (emit_kind != natpy::backend::EmitKind::Shared) return {};
            const fs::path dir = fs::path(output).parent_path();
            return shared_library_link_flags(object_format, msvc_link, dir.empty() ? std::string(".") : dir.string(),
                                             shared_library_names_for_output(object_format, msvc_link, output),
                                             natpy::backend::uses_cl_syntax(rt));
        };
        // Links `obj_files`, the extra sources' objects and the prebuilt link inputs into `output` as `kind`, with
        // `extra_ldflags` after the build's own link flags; false, with the error in `result`, when it fails.
        auto link_into = [&](natpy::backend::EmitKind kind, const std::string& output,
                             const std::vector<std::string>& extra_ldflags) -> bool {
            // The link line (library-bundles.md §5.2): the modules' objects, the extra sources' objects, the prebuilt link
            // inputs (`--native-archive`, the original spelling, first), then -- from `req.ldflags` -- every bundle's
            // archives and export flags, the user's --ldflags and the memory model's.
            verbose_log(config, "S7: linking " + std::to_string(obj_files.size() + extra_obj_files.size()) +
                                    " object file(s) and " +
                                    std::to_string(config.native_archives.size() + config.link_inputs.size()) +
                                    " link input(s)");
            auto link_start = std::chrono::steady_clock::now();

            natpy::backend::CxxInvokeRequest link_req;
            link_req.emit_kind = kind;
            link_req.cxx = req.cxx;
            link_req.std_version = req.std_version;
            link_req.optimize = req.optimize;
            link_req.debug = req.debug;
            link_req.flto = req.flto;
            link_req.section_gc = req.section_gc;
            link_req.lto_cache = req.lto_cache;
            link_req.verbose = req.verbose;
            link_req.windows_toolchain = req.windows_toolchain;
            link_req.cxxflags = req.cxxflags;
            link_req.ldflags = req.ldflags;
            link_req.ldflags.insert(link_req.ldflags.end(), extra_ldflags.begin(), extra_ldflags.end());
            link_req.include_dirs = req.include_dirs;
            link_req.quote_include_dirs = req.quote_include_dirs;
            link_req.source_files = obj_files;
            link_req.source_files.insert(link_req.source_files.end(), extra_obj_files.begin(), extra_obj_files.end());
            link_req.source_files.insert(link_req.source_files.end(), config.native_archives.begin(),
                                         config.native_archives.end());
            link_req.source_files.insert(link_req.source_files.end(), config.link_inputs.begin(),
                                         config.link_inputs.end());
            // A framework (shared-libraries.md §3e) is a directory: the library binary inside it, and its Info.plist.
            const bool framework = kind == natpy::backend::EmitKind::Shared && is_framework_name(output);
            link_req.output = framework ? framework_binary(output) : output;
            if (framework) {
                std::error_code framework_ec;
                fs::create_directories(extended_path(fs::path(output)), framework_ec);
                const std::string plist_path = (fs::path(output) / "Info.plist").string();
                try {
                    natpy::codegen::write_if_changed(
                        plist_path, framework_info_plist(fs::path(output).stem().string(), framework_bundle_id(config),
                                                         framework_version(config), framework_minimum_os,
                                                         apple_supported_platform(slot_target_for_build)));
                } catch (const std::exception& e) {
                    result.diagnostics.emplace_back(Severity::Error, Stage::Backend,
                                                     "failed to write " + plist_path + ": " + e.what());
                    result.exit_code = 3;
                    return false;
                }
                written_files.push_back(plist_path);
                written_files.push_back(output);
            }

            // The link is reused when its command line, its tool and the content of every file it names are what the
            // recorded output was linked from, and the output itself is unchanged.
            std::optional<std::string> link_key;
            if (incremental_build && !link_req.output.empty()) {
                const natpy::backend::ResolvedToolchain link_rt = natpy::backend::resolve_toolchain(link_req);
                std::vector<std::string> parts = natpy::backend::build_cxx_argv(link_req, link_rt);
                const std::vector<std::string> inputs = incremental::link_inputs(parts, link_req.output);
                parts.push_back(compiler_ids.get(link_rt));  // free text, never a path: only the command line is scanned
                link_key = incremental::work_key(parts, inputs, file_hashes);
                auto prev = previous_state.outputs.find(link_req.output);
                if (link_key.has_value() && prev != previous_state.outputs.end() && *link_key == prev->second.key &&
                    incremental::hash_file(linked_output_path(link_req.output)) == prev->second.output_hash) {
                    next_state.outputs[link_req.output] = prev->second;
                    written_files.push_back(linked_output_path(link_req.output));
                    verbose_log(config, "S7: link: up to date");
                    return true;
                }
            }

            natpy::backend::CxxInvokeResult lr = natpy::backend::invoke_backend(link_req);

            auto link_end = std::chrono::steady_clock::now();
            result.timing.link_ms =
                std::chrono::duration<double, std::milli>(link_end - link_start).count();

            if (!lr.error_message.empty()) {
                verbose_log(config, "S7: link FAILED (pre-spawn): " + lr.error_message);
                result.diagnostics.emplace_back(
                    Severity::Error, Stage::Backend,
                    "backend error: " + lr.error_message);
                result.exit_code = 3;
                return false;
            }
            if (!lr.ok) {
                verbose_log(config, "S7: link FAILED (exit code " +
                                std::to_string(lr.exit_code) + ")");
                const std::string output = natpy::backend::abbreviate_failure_output(lr.combined_output, 8 * 1024);
                result.diagnostics.emplace_back(
                    Severity::Error, Stage::Backend,
                    "C++ linker failed with exit code " +
                        std::to_string(lr.exit_code) + ":\n" + output);
                result.exit_code = 3;
                return false;
            }
            // Success: leave result.exit_code at its default (0).
            verbose_log(config, "S7: link ok (exit code 0)");
            // The linker signs only the binary; a framework's signature also seals its Info.plist, or codesign and an
            // app embedding it reject the bundle. Ad hoc: an app's own signing replaces it. Before the output's hash
            // is recorded, so the next build compares the signed binary.
            if (framework) {
                std::error_code codesign_ec;
                if (fs::exists("/usr/bin/codesign", codesign_ec)) {
                    const natpy::backend::ProcessResult signed_result = natpy::backend::run_process(
                        {"/usr/bin/codesign", "--force", "--sign", "-", "--timestamp=none", output});
                    if (signed_result.exit_code != 0 || !signed_result.spawn_error.empty()) {
                        result.diagnostics.emplace_back(Severity::Error, Stage::Backend,
                                                         "codesign of " + output + " failed: " +
                                                             signed_result.spawn_error + signed_result.output);
                        result.exit_code = 3;
                        return false;
                    }
                    written_files.push_back((fs::path(output) / "_CodeSignature").string());
                }
            }
            const std::string linked_output = linked_output_path(link_req.output);
            written_files.push_back(linked_output);
            const std::optional<std::string> output_hash = incremental::hash_file(linked_output);
            if (link_key.has_value() && output_hash.has_value()) {
                next_state.outputs[link_req.output] = incremental::OutputRecord{*link_key, *output_hash};
            }
            return true;
        };

        if (config.emit == "library") {
            auto link_start = std::chrono::steady_clock::now();
            // A shared library is linked first, like a program, against its dependencies' shared slots; the bundle
            // then ships it (shared-libraries.md).
            std::optional<SharedLibraryOutput> shared_output;
            if (config.linkage == "shared") {
                const SharedLibraryNames names =
                    shared_library_names(object_format, msvc_link, shared_library_base_name(config), apple_embedded);
                const fs::path dir = fs::path(out_dir) / "natpy_shared";
                std::error_code dir_ec;
                fs::create_directories(extended_path(dir), dir_ec);
                verbose_log(config, "S7: linking the shared library " + (dir / names.dso).string());
                if (!link_into(natpy::backend::EmitKind::Shared, (dir / names.dso).string(),
                               shared_library_link_flags(object_format, msvc_link, dir.string(), names,
                                                         natpy::backend::uses_cl_syntax(rt)))) {
                    return result;
                }
                // A program database exists only from a debug link; one left by an earlier build is not this one's.
                shared_output = SharedLibraryOutput{(dir / names.dso).string(), (dir / names.link).string(),
                                                    names.debug.empty() || !config.debug
                                                        ? std::string()
                                                        : (dir / names.debug).string()};
                record_shared_library_files(dir, names, written_files);
            } else {
                verbose_log(config, "S7: archiving " + std::to_string(obj_files.size() + extra_obj_files.size()) +
                                        " object file(s)");
            }
            const std::vector<BundleDependency> dependencies =
                collect_bundle_dependencies(emitted_modules, outlines, loaded_bundles, stdlib_index,
                                            config.linkage == "shared");
            // The bundle is reused when its objects, headers, sources, interfaces and dependencies are what the
            // recorded bundle was written from, and the bundle's own files are unchanged.
            const std::string bundle_dir = library_bundle_dir(config).string();
            std::optional<std::string> bundle_key;
            if (incremental_build) {
                std::vector<std::string> parts = {"library", compiler_ids.get(rt)};
                std::vector<std::string> inputs = obj_files;
                inputs.insert(inputs.end(), extra_obj_files.begin(), extra_obj_files.end());
                inputs.insert(inputs.end(), config.native_archives.begin(), config.native_archives.end());
                inputs.insert(inputs.end(), config.link_inputs.begin(), config.link_inputs.end());
                inputs.insert(inputs.end(), config.runtime_files.begin(), config.runtime_files.end());
                if (shared_output.has_value()) {
                    // A framework is a directory: what it holds is its binary and its Info.plist.
                    for (const std::string& file : {shared_output->dso, shared_output->link}) {
                        if (is_framework_name(file)) {
                            inputs.push_back(framework_binary(file));
                            inputs.push_back((fs::path(file) / "Info.plist").string());
                        } else {
                            inputs.push_back(file);
                        }
                    }
                }
                for (const std::string& dotted_name : emitted_modules) {
                    parts.push_back(dotted_name);
                    parts.push_back(std::to_string(resolved_interfaces.at(dotted_name).fp_iface));
                    inputs.push_back(out_dir + "/" + natpy::codegen::module_header_relpath(dotted_name));
                    inputs.push_back(modules.at(dotted_name).file_path);
                }
                for (const BundleDependency& dependency : dependencies) {
                    parts.push_back(dependency.name + "==" + dependency.version + "#" + dependency.headers);
                }
                bundle_key = incremental::work_key(parts, inputs, file_hashes);
                auto prev = previous_state.outputs.find(bundle_dir);
                if (bundle_key.has_value() && prev != previous_state.outputs.end() && *bundle_key == prev->second.key &&
                    incremental::hash_tree(bundle_dir) == prev->second.output_hash) {
                    next_state.outputs[bundle_dir] = prev->second;
                    written_files.push_back(bundle_dir);
                    verbose_log(config, "S7: bundle up to date");
                    save_build_state();
                    verbose_log(config, "compilation complete");
                    return result;
                }
            }
            bool bundle_ok = write_library_bundle(config, obj_files, extra_obj_files, emitted_modules, out_dir,
                                                   resolved_interfaces, dependencies, result.diagnostics,
                                                   rt, msvc_pch_obj_path,
                                                   shared_output.has_value() ? &*shared_output : nullptr);
            result.timing.link_ms =
                std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - link_start).count();
            if (!bundle_ok) {
                result.exit_code = 3;
                return result;
            }
            verbose_log(config, "S7: bundle ok");
            written_files.push_back(bundle_dir);
            const std::optional<std::string> bundle_hash = incremental::hash_tree(bundle_dir);
            if (bundle_key.has_value() && bundle_hash.has_value()) {
                next_state.outputs[bundle_dir] = incremental::OutputRecord{*bundle_key, *bundle_hash};
            }
            save_build_state();
            verbose_log(config, "compilation complete");
            return result;
        }

        if (!link_into(emit_kind, req.output, shared_library_link_flags_for(req.output))) return result;
        if (emit_kind == natpy::backend::EmitKind::Shared) {
            const fs::path dir = fs::path(req.output).parent_path().empty() ? fs::path(".")
                                                                              : fs::path(req.output).parent_path();
            record_shared_library_files(dir, shared_library_names_for_output(object_format, msvc_link, req.output),
                                        written_files);
            // A bare shared library's host finds its C header beside it (shared-libraries.md §3d).
            const std::string header_path = (dir / library_header_name).string();
            try {
                natpy::codegen::write_if_changed(header_path, library_header_text);
            } catch (const std::exception& e) {
                result.diagnostics.emplace_back(Severity::Error, Stage::Backend,
                                                 "failed to write " + header_path + ": " + e.what());
                result.exit_code = 3;
                return result;
            }
            written_files.push_back(header_path);
        }
        if ((config.linkage == "shared" || !config.runtime_files.empty()) && !config.no_deploy &&
            !deploy_runtime_files(loaded_bundles, linked_bundle_names ? &*linked_bundle_names : nullptr,
                                  linked_output_path(req.output),
                                  apple_embedded && emit_kind == natpy::backend::EmitKind::Binary, config,
                                  incremental::recorded_files(out_dir), written_files, result.diagnostics)) {
            result.exit_code = 3;
            return result;
        }
        save_build_state();
    }
    verbose_log(config, "compilation complete");
    return result;
}

RunResult run(const natpy::cli::Config& config, const std::string& executable_path) {
    return run_with(config, executable_path, false);
}

namespace {

// One argument of --host-flags' human output, quoted for the host's shell when it would split or expand it: POSIX
// single quotes, or on Windows the C runtime's double quotes (backslashes are literal except before a quote).
std::string host_flag_text(const std::string& argument) {
#if defined(_WIN32)
    // Quoting also keeps cmd.exe's operators literal; cmd still expands a %VAR% inside quotes, which no quoting
    // prevents.
    if (!argument.empty() && argument.find_first_of(" \t\"&|<>^%") == std::string::npos) return argument;
    std::string quoted = "\"";
    std::size_t backslashes = 0;
    for (char c : argument) {
        if (c == '\\') {
            ++backslashes;
            continue;
        }
        quoted.append(c == '"' ? 2 * backslashes + 1 : backslashes, '\\');
        backslashes = 0;
        quoted += c;
    }
    return quoted.append(2 * backslashes, '\\') + "\"";
#else
    const bool plain = !argument.empty() && std::all_of(argument.begin(), argument.end(), [](char c) {
        return std::isalnum(static_cast<unsigned char>(c)) != 0 ||
               std::string_view("_@%+=:,./-").find(c) != std::string_view::npos;
    });
    if (plain) return argument;
    std::string quoted = "'";
    for (char c : argument) quoted += c == '\'' ? std::string("'\\''") : std::string(1, c);
    return quoted + "'";
#endif
}

std::string host_flag_line(const std::vector<std::string>& arguments) {
    std::string line;
    for (const std::string& argument : arguments) line += (line.empty() ? "" : " ") + host_flag_text(argument);
    return line;
}

}  // namespace

RunResult run_host_flags(const natpy::cli::Config& config, const std::string& executable_path) {
    RunResult result;
    if (config.linkage == "shared") {
        if (const auto why = shared_linkage_unsupported(
                !config.target.empty() ? config.target : host_triple(parse_windows_toolchain(config)))) {
            result.diagnostics.emplace_back(Severity::Error, Stage::Internal, *why);
            result.exit_code = 2;
            return result;
        }
    }
    const std::string install_prefix =
        bootstrap_home_prefix(resolve_install_prefix(executable_path), config.version);
    std::vector<LoadedLibraryBundle> bundles;
    std::optional<std::size_t> stdlib_index;
    if (!load_build_bundles(config, executable_path, install_prefix, false, false, bundles, stdlib_index, result)) {
        return result;
    }
    if (!check_shared_dependency_pins(bundles, nullptr, result)) return result;
    for (const LoadedLibraryBundle& bundle : bundles) {
        if (!bundle.source_fallback) continue;
        // Its modules would be compiled into the consumer, which a host's own build does not do.
        result.diagnostics.emplace_back(Severity::Error, Stage::Internal,
                                         "library bundle '" + bundle.bundle_dir + "' has no compiled slot for this "
                                         "target and backend, so a host cannot link it");
        result.exit_code = 1;
        return result;
    }

    const std::string runtime_include_dir = resolve_runtime_include_dir(executable_path, install_prefix);
    const std::string sgcl_include_dir = resolve_sgcl_include_dir(executable_path, install_prefix);
    if (runtime_include_dir.empty() || (sgcl_include_dir.empty() && !config.no_gc)) {
        result.diagnostics.emplace_back(Severity::Error, Stage::Backend,
                                         "NatPy runtime headers not found (looked for "
                                         "runtime/include/natpy_rt/object.h and third_party/sgcl/sgcl/sgcl.h)");
        result.exit_code = 3;
        return result;
    }
    const std::string miniz_include_dir = resolve_miniz_include_dir(executable_path, install_prefix);

    natpy::backend::CxxInvokeRequest probe;
    probe.cxx = config.cxx;
    probe.windows_toolchain = parse_windows_toolchain(config);
    const natpy::backend::ResolvedToolchain rt = natpy::backend::resolve_toolchain(probe);
    const bool msvc = natpy::backend::uses_cl_syntax(rt);
    const bool msvc_abi = natpy::backend::uses_msvc_abi(rt);

    // What every compile of the build would carry (run_with, Step D): the bundles' exported settings, the build's
    // own flags and the memory model's, then the include directories in the same order.
    std::vector<std::string> memory_model_cxxflags;
    std::vector<std::string> memory_model_ldflags;
    apply_memory_model_backend_flags(config, memory_model_cxxflags, memory_model_ldflags);
    std::vector<BundleCompileExports> bundle_exports;
    for (const LoadedLibraryBundle& bundle : bundles) {
        const std::string label = bundle.name.empty() ? fs::path(bundle.bundle_dir).filename().string() : bundle.name;
        bundle_exports.push_back({label, bundle.export_ccflags, bundle.export_defines, bundle.export_include_dirs});
    }
    std::string exports_error;
    const std::optional<ExportedCompileSettings> exported =
        collect_exported_compile_settings(bundle_exports, process_environment, &exports_error);
    if (!exported.has_value()) {
        result.diagnostics.emplace_back(Severity::Error, Stage::Backend, exports_error);
        result.exit_code = 2;
        return result;
    }
    std::vector<std::string> compile = host_language_flags(msvc, rt.msvc_target);
    append_flags(compile, compose_compile_flags(config, memory_model_cxxflags, *exported).cxx);
    std::vector<std::string> include_dirs = {runtime_include_dir};
    if (!sgcl_include_dir.empty()) include_dirs.push_back(sgcl_include_dir);
    if (!miniz_include_dir.empty()) include_dirs.push_back(miniz_include_dir);
    for (const LoadedLibraryBundle& bundle : bundles) include_dirs.push_back(bundle.include_dir);
    for (const std::string& dir : exported->include_dirs) {
        if (std::find(include_dirs.begin(), include_dirs.end(), dir) == include_dirs.end()) include_dirs.push_back(dir);
    }
    include_dirs.insert(include_dirs.end(), config.include_dirs.begin(), config.include_dirs.end());
    for (const std::string& dir : include_dirs) compile.push_back((msvc ? "/I" : "-I") + dir);

    // The link line after a program's own objects (run_with, Step D), and a shared build's program flags.
    const std::string target = !config.target.empty() ? config.target : host_triple(probe.windows_toolchain);
    const ObjectFormat format = object_format_for(target, msvc_abi);
    std::vector<std::string> link;
    // clang-cl's link is its driver's too: the MSVC target, lld-link (which reads the LTO flavors' bitcode).
    if (rt.msvc_target) {
        link.push_back(natpy::backend::kClangMsvcTarget);
        link.push_back("-fuse-ld=lld");
    }
    for (const LoadedLibraryBundle& bundle : bundles) {
        int link_exit_code = 3;
        if (!append_library_archive_link(bundle, link, msvc_abi, result.diagnostics, link_exit_code)) {
            result.exit_code = link_exit_code;
            return result;
        }
    }
    append_flags(link, config.ldflags);
    append_flags(link, memory_model_ldflags);
    // A static LTO flavor's archives hold bitcode, which only an LTO link reads; a shared library is linked already.
    if (config.flto && config.linkage != "shared") {
        if (msvc) {
            link.push_back("/LTCG");
        } else {
            link.push_back(rt.compiler_type == natpy::backend::CompilerType::Clang ? "-flto=thin" : "-flto");
        }
    }
    std::vector<std::string> runtime;
    if (config.linkage == "shared") {
        append_flags(link, shared_program_link_flags(format, apple_embedded_target(target)));
        std::vector<std::pair<std::string, std::vector<std::string>>> files;
        for (const LoadedLibraryBundle& bundle : bundles) {
            std::vector<std::string> names = bundle.runtime_files;
            names.insert(names.end(), bundle.debug_files.begin(), bundle.debug_files.end());
            files.emplace_back(bundle.link_dir, std::move(names));
        }
        std::pair<std::string, std::string> collision;
        const std::optional<std::vector<DeployedFile>> plan = plan_deployment(files, &collision);
        if (!plan.has_value()) {
            result.diagnostics.emplace_back(Severity::Error, Stage::Backend,
                                             "'" + collision.first + "' and '" + collision.second +
                                                 "' share a file name, so no host can place both beside itself");
            result.exit_code = 1;
            return result;
        }
        for (const DeployedFile& file : *plan) runtime.push_back(file.source);
    }

    if (config.host_flags_json) {
        std::cout << "{\"compile\": [" << json_string_list(compile) << "], \"link\": [" << json_string_list(link)
                  << "], \"runtime\": [" << json_string_list(runtime) << "]}\n";
    } else {
        std::cout << "compile: " << host_flag_line(compile) << "\nlink: " << host_flag_line(link)
                  << "\nruntime: " << host_flag_line(runtime) << "\n";
    }
    std::cout << std::flush;
    return result;
}


}  // namespace natpy::driver
