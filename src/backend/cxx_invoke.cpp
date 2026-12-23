// cxx_invoke.cpp -- S7 backend module: detect the host C++ toolchain, build
// the compiler/linker/archiver argv for the emitted .cpp files + bootstrap TU
// (and for the extra C, Objective-C and Objective-C++ sources), and run it
// through process.h's run_process to produce the final artifact.
//
// The driver (T7.4) builds a CxxInvokeRequest from the resolved config +
// the set of emitted .cpp paths and calls invoke_backend(); everything here
// is a pure library (no <iostream> rendering -- the driver turns
// combined_output into a Stage::Backend Diagnostic, see
// docs/04-compiler-internals/cli.md §4 exit code 3). The runtime is
// header-only, so the backend only needs `-I <runtime/include>`; it links no
// .a/.so. See docs/04-compiler-internals/project-layout.md §4:
// process spawning goes through one small platform-abstracted helper,
// src/backend/process.{h,cpp}; everything else is standard C++20.

#include "cxx_invoke.h"

#include <algorithm>
#include <cctype>
#include <cstdlib>
#include <filesystem>
#include <string>
#include <utility>
#include <vector>

#include "process.h"

namespace natpy::backend {

namespace fs = std::filesystem;

namespace {

// --------------------------------------------------------------------------
// Toolchain autodetect helpers
// --------------------------------------------------------------------------

// Best-effort existence check via std::filesystem (project-layout.md §4:
// "all filesystem work goes through std::filesystem"). Used to populate
// ResolvedToolchain.found; never throws.
bool path_exists(const std::string& p) {
    if (p.empty()) return false;
    std::error_code ec;
    return fs::exists(p, ec);
}

#if defined(_WIN32) || defined(__MINGW32__)
// `which`-style PATH search for Windows: scan the ';' separator-colon'd
// `PATH` and return the first directory containing `name` (caller passes
// "clang++.exe" then "clang++"). Pure existence check (the .exe suffix
// disambiguates an executable from a same-named directory on Windows).
std::string which(const std::string& name, const std::string& path_env,
                   const std::string& sep) {
    if (name.empty()) return "";
    std::string::size_type start = 0;
    while (start <= path_env.size()) {
        std::string::size_type end = path_env.find(sep, start);
        std::string dir;
        if (end == std::string::npos) {
            dir = path_env.substr(start);
            start = path_env.size() + 1;  // terminate loop
        } else {
            dir = path_env.substr(start, end - start);
            start = end + sep.size();
        }
        if (dir.empty()) continue;
        // std::filesystem joins with the platform separator; the generic
        // string form keeps this portable regardless of host separator.
        fs::path candidate = fs::path(dir) / name;
        std::error_code ec;
        if (fs::exists(candidate, ec)) {
            return candidate.generic_string();
        }
    }
    return "";
}
#else
// POSIX `which clang++`: split `PATH` on ':' and return the first directory
// holding an executable `clang++`. We additionally check the executable bit
// so a directory named `clang++` on PATH does not masquerade as a compiler
// (the spec asks for "exists & is executable"). Used by the Linux branch
// and the unknown-host fallback, AND by the user-supplied bare-name branch
// (e.g. `--cxx clang++` on macOS / Linux / BSD): a bare name with no path
// separator must be PATH-searched just like the autodetect branches do, or
// `clang++` is rejected as "toolchain not found" even though it is on PATH.
// NB: macOS is a POSIX system, so this helper is compiled for Apple hosts
// too -- gating it on `!defined(__APPLE__)` would make the macOS
// user-supplied branch fall through to the literal path_exists() and reject
// bare `clang++`.
std::string which_posix(const std::string& name) {
    const char* path_env_c = std::getenv("PATH");
    std::string path_env = path_env_c ? path_env_c : "";
    std::string::size_type start = 0;
    while (start <= path_env.size()) {
        std::string::size_type end = path_env.find(':', start);
        std::string dir;
        if (end == std::string::npos) {
            dir = path_env.substr(start);
            start = path_env.size() + 1;  // terminate loop
        } else {
            dir = path_env.substr(start, end - start);
            start = end + 1;
        }
        if (dir.empty()) continue;
        fs::path candidate = fs::path(dir) / name;
        std::error_code ec;
        auto st = fs::status(candidate, ec);
        if (ec || !fs::exists(st)) continue;
        using std::filesystem::perms;
        // Any of the execute bits set (owner / group / other) is good enough
        // on POSIX -- group/other-exec is what `which` itself checks.
        auto p = st.permissions();
        bool exec = (p & perms::owner_exec) != perms::none ||
                    (p & perms::group_exec) != perms::none ||
                    (p & perms::others_exec) != perms::none;
        if (exec) return candidate.generic_string();
    }
    return "";
}
#endif  // which (Windows) / which_posix (POSIX) platform split

// --------------------------------------------------------------------------
// Cache-tool detection (ccache)
// --------------------------------------------------------------------------

/// The ccache natpy wraps compiles with: found on PATH once per process, and used only when it is new enough (4.8) to
/// take its configuration on its own command line (cache_wrapper_argv), which is how natpy keeps it deciding by
/// content alone whatever the user's ccache.conf says. An older one is not used at all.
struct CacheTool {
    std::string exe;
    int major = 0;
    int minor = 0;
};

const CacheTool& cache_tool() {
    static const CacheTool tool = [] {
        CacheTool found;
        std::string exe;
#if defined(_WIN32) || defined(__MINGW32__)
        const char* path_env_c = std::getenv("PATH");
        const std::string path_env = path_env_c ? path_env_c : "";
        exe = which("ccache.exe", path_env, ";");
        if (exe.empty()) exe = which("ccache", path_env, ";");
#else
        exe = which_posix("ccache");
#endif
        if (exe.empty()) return found;
        ProcessOptions options;
        options.capture_output = true;
        const ProcessResult version = run_process({exe, "--version"}, options);
        // "ccache version 4.9.1"
        const std::string marker = "ccache version ";
        const std::size_t at = version.output.find(marker);
        if (version.exit_code != 0 || at == std::string::npos) return found;
        int major = 0;
        int minor = 0;
        std::size_t i = at + marker.size();
        for (; i < version.output.size() && std::isdigit(static_cast<unsigned char>(version.output[i])); ++i) {
            major = major * 10 + (version.output[i] - '0');
        }
        if (i < version.output.size() && version.output[i] == '.') {
            for (++i; i < version.output.size() && std::isdigit(static_cast<unsigned char>(version.output[i])); ++i) {
                minor = minor * 10 + (version.output[i] - '0');
            }
        }
        if (major < 4 || (major == 4 && minor < 8)) return found;
        found.exe = "ccache";
        found.major = major;
        found.minor = minor;
        return found;
    }();
    return tool;
}

/// Returns the name of a usable cache compiler wrapper ("ccache"), or empty string when none is available.
std::string find_cache_tool() { return cache_tool().exe; }

// True iff `path`'s basename is exactly "cl" or "cl.exe" (case-insensitive).
// cl.exe does not accept `--version` (it prints its banner to stderr for any
// unrecognized/no-op invocation, in a form the --version-banner substring
// match below can't reliably parse), so MSVC is detected from the resolved
// path's filename alone rather than by spawning the compiler. An exact
// match (not a substring match) is required since "cl" is a short, generic
// name -- a substring match would misfire on unrelated tools.
bool is_msvc_cl_basename(const std::string& path) {
    std::string name = fs::path(path).filename().string();
    for (char& c : name) {
        c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    }
    return name == "cl" || name == "cl.exe";
}

#if defined(_WIN32) || defined(__MINGW32__)
// The LLVM `bin` directory of the clang-cl toolchain (cli.md `--windows-toolchain`): the Clang tools of the Visual
// Studio whose environment is active (`VCINSTALLDIR`, set by vcvars), else those of the newest Visual Studio with the
// "C++ Clang Compiler for Windows" component, found through vswhere. A `clang++` on PATH is never taken: it is
// LLVM-mingw's far more often than not. Empty when neither has one. Looked up once per process: compiles call
// resolve_toolchain from several threads, and vswhere takes a noticeable fraction of a second.
std::string clang_msvc_bin_dir(bool verbose) {
    static const std::string dir = [verbose]() -> std::string {
        auto bin_with_clang = [](const fs::path& vc_dir) -> std::string {
            const fs::path bin = vc_dir / "Tools" / "Llvm" / "x64" / "bin";
            std::error_code ec;
            return fs::exists(bin / "clang++.exe", ec) ? bin.generic_string() : std::string{};
        };
        if (const char* vc = std::getenv("VCINSTALLDIR"); vc != nullptr && *vc != '\0') {
            if (std::string found = bin_with_clang(fs::path(vc)); !found.empty()) return found;
        }
        const char* program_files = std::getenv("ProgramFiles(x86)");
        if (program_files == nullptr || *program_files == '\0') return {};
        const fs::path vswhere = fs::path(program_files) / "Microsoft Visual Studio" / "Installer" / "vswhere.exe";
        if (!path_exists(vswhere.string())) return {};
        ProcessOptions options;
        options.verbose = verbose;
        const ProcessResult probe =
            run_process({vswhere.string(), "-latest", "-products", "*", "-requires",
                         "Microsoft.VisualStudio.Component.VC.Llvm.Clang", "-property", "installationPath"},
                        options);
        if (!probe.spawn_error.empty() || probe.exit_code != 0) return {};
        std::string install = probe.output;
        while (!install.empty() && (install.back() == '\n' || install.back() == '\r' || install.back() == ' ')) {
            install.pop_back();
        }
        if (const std::size_t newline = install.find_first_of("\r\n"); newline != std::string::npos) {
            install.resize(newline);  // -latest prints one installation; keep the first line regardless
        }
        return install.empty() ? std::string{} : bin_with_clang(fs::path(install) / "VC");
    }();
    return dir;
}
#endif

// The archiver of the LLVM install `compiler` belongs to (llvm-ar beside it), so a ThinLTO archive is indexed by the
// same LLVM version that wrote its bitcode; empty when there is none.
std::string sibling_llvm_ar(const std::string& compiler) {
    if (compiler.empty()) return {};
    const fs::path dir = fs::path(compiler).parent_path();
    for (const char* name : {"llvm-ar.exe", "llvm-ar"}) {
        const fs::path candidate = dir / name;
        if (path_exists(candidate.string())) return candidate.generic_string();
    }
    return {};
}

// Detect compiler type. MSVC (cl.exe) is classified from its resolved
// path's basename alone (see is_msvc_cl_basename) without a spawn; Clang and
// GCC are classified by running `<compiler> --version` and substring-
// matching the output. Returns CompilerType::Unknown when the probe cannot
// run, fails, or prints nothing recognizable. This is a best-effort spawn; no
// diagnostics are surfaced to the user (a missing compiler will fail later
// at actual compile time). Under verbose mode the probe is logged like any
// other external invocation.
CompilerType detect_compiler_type(const std::string& compiler_path, bool verbose) {
    if (compiler_path.empty() || !path_exists(compiler_path)) {
        return CompilerType::Unknown;
    }

    if (is_msvc_cl_basename(compiler_path)) {
        return CompilerType::MSVC;
    }

    ProcessOptions options;
    options.verbose = verbose;
    const ProcessResult probe = run_process({compiler_path, "--version"}, options);
    // The output of a failed run is not a version banner (run_process may append the failed command line to it).
    if (!probe.spawn_error.empty() || probe.exit_code != 0) {
        return CompilerType::Unknown;
    }

    // Look for "clang", "Apple clang", or "gcc" / "g++".
    if (probe.output.find("clang") != std::string::npos ||
        probe.output.find("Clang") != std::string::npos) {
        return CompilerType::Clang;
    }
    if (probe.output.find("gcc") != std::string::npos ||
        probe.output.find("GCC") != std::string::npos ||
        probe.output.find("g++") != std::string::npos) {
        return CompilerType::GCC;
    }

    return CompilerType::Unknown;
}

}  // namespace

// --------------------------------------------------------------------------
// resolve_toolchain (spec §1)
// --------------------------------------------------------------------------

static ResolvedToolchain locate_toolchain(const CxxInvokeRequest& req) {
    ResolvedToolchain rt;

    // User-supplied path wins verbatim; we only best-effort verify it. A
    // name containing a path separator ('/' or '\\') is treated as a literal
    // filesystem path (e.g. "/usr/bin/clang++" or "./toolchains/clang++"). A
    // BARE name (no separator, e.g. "clang++") is a PATH-searchable program
    // name: we resolve it via PATH the same way the autodetect branches do,
    // so a bare `--cxx clang++` becomes `found=true` when clang++ is on PATH
    // (otherwise it spuriously failed with "toolchain not found" -- T7.6).
    if (!req.cxx.empty()) {
        bool has_sep = req.cxx.find('/') != std::string::npos ||
                       req.cxx.find('\\') != std::string::npos;
        if (has_sep) {
            rt.cxx_path = req.cxx;
            rt.found = path_exists(req.cxx);
        } else {
#if defined(_WIN32) || defined(__MINGW32__)
            const char* path_env_c = std::getenv("PATH");
            std::string path_env = path_env_c ? path_env_c : "";
            // On Windows the user may or may not have typed the .exe; try the
            // .exe-suffixed name first, then the bare name, mirroring
            // CreateProcessW's PATH-search.
            std::string resolved = which(req.cxx + ".exe", path_env, ";");
            if (resolved.empty()) resolved = which(req.cxx, path_env, ";");
#else
            std::string resolved = which_posix(req.cxx);
#endif
            if (!resolved.empty()) {
                rt.cxx_path = resolved;
                rt.found = true;
            } else {
                // Preserve the bare user-supplied name on not-found so the
                // "toolchain not found" message still names what they typed.
                rt.cxx_path = req.cxx;
                rt.found = false;
            }
        }
        rt.how = "user-supplied";
        rt.compiler_type = detect_compiler_type(rt.cxx_path, req.verbose);
        // Never wrap cl.exe in ccache (same rule as the autodetected MSVC
        // branch below): ccache's preprocessor mode hashes every file named
        // by a `#line` directive in the preprocessed output, and natpy's
        // directives name the `.py` source relative to its source root and
        // the generated file relative to out_dir (module_map.h's
        // display_path), neither resolvable from the compile cwd -- so every
        // call ends in "bad input file" and falls back to the real compiler
        // after a wasted full preprocessor pass. Its depend mode avoids the
        // preprocessor but relies on parsing cl.exe's localized
        // `/showIncludes` prefix (ccache's msvc_dep_prefix), silently
        // recording *no* header dependencies under a non-English locale.
        rt.cache_wrapper = rt.compiler_type == CompilerType::MSVC ? std::string{} : find_cache_tool();
#if defined(_WIN32) || defined(__MINGW32__)
        if (req.windows_toolchain == WindowsToolchain::ClangCl && rt.compiler_type == CompilerType::Clang) {
            rt.msvc_target = true;
            rt.ar_path = sibling_llvm_ar(rt.cxx_path);
        }
#endif
        return rt;
    }

#if defined(__APPLE__)
    // macOS -- Apple Clang at a fixed path (project-layout.md §4 "macOS --
    // Apple Clang" + cli.md §2 "--cxx").
    rt.cxx_path = "/usr/bin/clang++";
    rt.found = path_exists(rt.cxx_path);
    rt.how = "autodetect:macos";
    rt.cache_wrapper = find_cache_tool();
    rt.compiler_type = CompilerType::Clang;  // Apple Clang is always Clang
    return rt;

#elif defined(__linux__)
    // Linux -- clang++ somewhere on PATH (project-layout.md §4 "Linux --
    // clang").
    {
        std::string resolved = which_posix("clang++");
        if (!resolved.empty()) {
            rt.cxx_path = resolved;
            rt.found = true;
            rt.compiler_type = CompilerType::Clang;  // Explicit clang++ lookup
        } else {
            rt.cxx_path = "clang++";  // unresolved; left for the driver
            rt.found = false;
            rt.compiler_type = CompilerType::Unknown;
        }
    }
    rt.how = "autodetect:linux";
    rt.cache_wrapper = find_cache_tool();
    return rt;

#elif defined(_WIN32) || defined(__MINGW32__)
    // Windows -- toolchain family selected by req.windows_toolchain, default
    // Mingw so existing users/CI see zero behavior change (MSVC is opt-in
    // via --windows-toolchain msvc, never autodetected ahead of LLVM-mingw).
    if (req.windows_toolchain == WindowsToolchain::Msvc) {
        // MSVC -- cl.exe on PATH. Prefer the .exe suffix, then the bare
        // name, mirroring the mingw branch's own PATH-search shape.
        // compiler_type is set directly (not probed) since this branch only
        // ever runs when the caller explicitly asked for MSVC.
        const char* path_env_c = std::getenv("PATH");
        std::string path_env = path_env_c ? path_env_c : "";
        std::string resolved = which("cl.exe", path_env, ";");
        if (resolved.empty()) resolved = which("cl", path_env, ";");
        if (!resolved.empty()) {
            rt.cxx_path = resolved;
            rt.found = true;
        } else {
            rt.cxx_path = "cl.exe";
            rt.found = false;
        }
        rt.compiler_type = CompilerType::MSVC;
        rt.how = "autodetect:windows-msvc";
        // No ccache for cl.exe -- see the user-supplied branch above for
        // why neither of ccache's modes works with natpy's `#line` output.
        rt.cache_wrapper.clear();
        return rt;
    }

    if (req.windows_toolchain == WindowsToolchain::ClangCl) {
        // LLVM for the MSVC ABI (project-layout.md §4 "Windows -- clang-cl"): the clang++ of Visual Studio's Clang
        // tools, which drives lld-link and finds the MSVC STL and the Windows SDK by itself.
        const std::string bin = clang_msvc_bin_dir(req.verbose);
        if (!bin.empty()) {
            rt.cxx_path = bin + "/clang++.exe";
            rt.found = true;
            rt.ar_path = sibling_llvm_ar(rt.cxx_path);
        } else {
            rt.cxx_path = "clang++.exe";
            rt.found = false;
        }
        rt.compiler_type = CompilerType::Clang;
        rt.msvc_target = true;
        rt.how = rt.found ? "autodetect:windows-clang-cl"
                          : "autodetect:windows-clang-cl; no Visual Studio with the C++ Clang tools "
                            "(Microsoft.VisualStudio.Component.VC.Llvm.Clang) was found, pass --cxx";
        rt.cache_wrapper = find_cache_tool();
        return rt;
    }

    // LLVM-mingw clang++ on PATH (project-layout.md §4 "Windows --
    // LLVM-mingw (clang)"). Prefer the .exe suffix, then the bare name.
    {
        const char* path_env_c = std::getenv("PATH");
        std::string path_env = path_env_c ? path_env_c : "";
        std::string resolved = which("clang++.exe", path_env, ";");
        if (resolved.empty()) resolved = which("clang++", path_env, ";");
        if (!resolved.empty()) {
            rt.cxx_path = resolved;
            rt.found = true;
            rt.compiler_type = CompilerType::Clang;  // Explicit clang++ lookup
        } else {
            rt.cxx_path = "clang++.exe";
            rt.found = false;
            rt.compiler_type = CompilerType::Unknown;
        }
    }
    rt.how = "autodetect:windows";
    rt.cache_wrapper = find_cache_tool();
    return rt;

#else
    // Unknown host -- fall back to bare `clang++` and let the spawn fail
    // loudly (run_process PATH-searches a bare name; on a non-POSIX host
    // this is a best-effort guess).
    rt.cxx_path = "clang++";
    std::string resolved = which_posix("clang++");
    rt.found = !resolved.empty();
    rt.how = "autodetect:unknown";
    rt.cache_wrapper = find_cache_tool();
    rt.compiler_type = rt.found ? detect_compiler_type(resolved, req.verbose) : CompilerType::Unknown;
    return rt;
#endif
}

// The linker a Clang driver of this host invokes (section_gc.h). It follows the machine natpy runs on because the
// compiler is found there: Apple Clang links with Apple's ld (a `-target ...-ios` build on a Mac included), an
// LLVM-mingw Clang with lld, clang-cl with lld-link. GCC and MSVC have no style: GNU ld has no `--icf`, and link.exe
// applies /OPT itself.
static LinkerStyle host_linker_style(CompilerType type, const CxxInvokeRequest& req) {
    if (type != CompilerType::Clang) return LinkerStyle::None;
#if defined(__APPLE__)
    (void)req;
    return LinkerStyle::AppleLd;
#elif defined(_WIN32) || defined(__MINGW32__)
    if (req.windows_toolchain == WindowsToolchain::ClangCl) return LinkerStyle::LldLink;
    return req.windows_toolchain == WindowsToolchain::Mingw ? LinkerStyle::LldGnu : LinkerStyle::None;
#else
    (void)req;
    return LinkerStyle::None;
#endif
}

bool compile_rtti(const CxxInvokeRequest& req) { return req.native_source && req.rtti.value_or(false); }

std::string linker_in_driver_listing(const std::string& listing) {
    std::string linker;
    size_t start = 0;
    while (start < listing.size()) {
        size_t end = listing.find('\n', start);
        if (end == std::string::npos) end = listing.size();
        const size_t quote = listing.find_first_not_of(' ', start);
        if (quote < end && listing[quote] == '"') {
            const size_t close = listing.find('"', quote + 1);
            if (close < end) linker = listing.substr(quote + 1, close - quote - 1);
        }
        start = end + 1;
    }
    return linker;
}

std::string elf_lto_cache_flag(bool lld, const std::string& dir) {
    return lld ? "-Wl,--thinlto-cache-dir=" + dir : "-Wl,-plugin-opt,cache-dir=" + dir;
}

#if !defined(_WIN32) && !defined(__MINGW32__) && !defined(__APPLE__)
// Whether the link `req` asks for runs ld.lld: `-###` lists the commands the driver would run, with the request's
// own target and linker flags (`-fuse-ld=`, `--target=`), and runs none of them.
static bool clang_links_with_lld(const std::string& cxx, const CxxInvokeRequest& req) {
    std::vector<std::string> argv{cxx};
    argv.insert(argv.end(), req.cxxflags.begin(), req.cxxflags.end());
    argv.insert(argv.end(), req.ldflags.begin(), req.ldflags.end());
    for (const char* flag : {"-flto=thin", "-###", "-x", "c++", "/dev/null", "-o", "/dev/null"}) argv.push_back(flag);
    ProcessOptions options;
    options.verbose = req.verbose;
    const ProcessResult probe = run_process(argv, options);
    if (!probe.spawn_error.empty() || probe.exit_code != 0) return false;
    return std::filesystem::path(linker_in_driver_listing(probe.output)).filename().string().find("lld") !=
           std::string::npos;
}
#endif

ResolvedToolchain resolve_toolchain(const CxxInvokeRequest& req) {
    ResolvedToolchain rt = locate_toolchain(req);
    rt.linker_style = host_linker_style(rt.compiler_type, req);
#if !defined(_WIN32) && !defined(__MINGW32__) && !defined(__APPLE__)
    if (rt.compiler_type == CompilerType::Clang && req.flto && !req.lto_cache.empty() &&
        (req.emit_kind == EmitKind::Binary || req.emit_kind == EmitKind::Shared)) {
        rt.links_with_lld = clang_links_with_lld(rt.cxx_path, req);
    }
#endif
    return rt;
}

namespace {

// The language a request compiles. Only an Object compile has a language of its own (the sources of one translation
// unit); link, archive and PCH requests carry objects or a C++ header and are always C++.
SourceLanguage effective_language(const CxxInvokeRequest& req) {
    return req.emit_kind == EmitKind::Object ? req.language : SourceLanguage::Cxx;
}

bool is_objective_c(SourceLanguage language) {
    return language == SourceLanguage::ObjC || language == SourceLanguage::ObjCxx;
}

// The language the C++ standard flag applies to.
bool is_cxx_family(SourceLanguage language) {
    return language == SourceLanguage::Cxx || language == SourceLanguage::ObjCxx;
}

// The Clang/GCC `-x` argument for a language that needs one; nullptr for C++, whose sources are told apart by their
// extension (and are left that way so the C++ argv is the same one every build has always produced).
const char* gnu_language_name(SourceLanguage language) {
    switch (language) {
        case SourceLanguage::C:
            return "c";
        case SourceLanguage::ObjC:
            return "objective-c";
        case SourceLanguage::ObjCxx:
            return "objective-c++";
        case SourceLanguage::Cxx:
            break;
    }
    return nullptr;
}

constexpr const char* kObjectiveCNeedsClangOrGcc = "Objective-C sources need a Clang or GCC toolchain";

// Whether the cache wrapper can run a compile with these arguments. On Windows, ccache before 4.12 gets its
// arguments through the ANSI code page (it declares no UTF-8 one) and fails on a non-ASCII argument -- a path under a
// directory named outside ASCII -- so such a compile runs the compiler directly.
bool cache_wrapper_takes(const std::vector<std::string>& argv) {
#if defined(_WIN32)
    const CacheTool& tool = cache_tool();
    if (tool.major > 4 || (tool.major == 4 && tool.minor >= 12)) return true;
    for (const std::string& token : argv) {
        for (const char c : token) {
            if (static_cast<unsigned char>(c) >= 0x80) return false;
        }
    }
#else
    (void)argv;
#endif
    return true;
}

// The cache wrapper and the configuration natpy runs it with (`ccache KEY=VALUE... compiler`, which overrides every
// configuration file): ccache decides by content and never by file times (AGENTS.md rule 11). It hashes the compiler's
// bytes rather than its mtime and size, never reuses a file's hash on the strength of its inode, mtime and ctime, and
// ignores the mtime/ctime checks it otherwise makes on headers (`include_file_mtime`/`include_file_ctime` turn those
// checks off: the headers are hashed either way). `pch_defines,time_macros` let it cache a TU that loads natpy's PCH,
// and depend mode, with the depfile natpy asks for, keeps it from running the preprocessor, whose `#line` file names
// it cannot resolve.
std::vector<std::string> cache_wrapper_argv(const ResolvedToolchain& rt, const CxxInvokeRequest& req) {
    std::vector<std::string> argv = {rt.cache_wrapper, "compiler_check=content", "inode_cache=false",
                                     "sloppiness=pch_defines,time_macros,include_file_mtime,include_file_ctime"};
    if (!req.dep_file.empty()) argv.push_back("depend_mode=true");
    return argv;
}

// Drops the cache wrapper's prefix (cache_wrapper_argv) from the front of `argv`.
void drop_cache_wrapper(std::vector<std::string>& argv, const ResolvedToolchain& rt, const CxxInvokeRequest& req) {
    argv.erase(argv.begin(), argv.begin() + static_cast<std::ptrdiff_t>(cache_wrapper_argv(rt, req).size()));
}

}  // namespace

// Maps -O<level> (0|1|2|3|s|z) to cl.exe's /O switches. MSVC has no split
// between -Os and -Oz; `s` and `z` both map to /O1 (minimize size) with an
// explicit /Os (favor small code) -- the closest equivalent, an approximation
// rather than exact optimization parity (project-layout.md's Windows-toolchain
// plan, Phase 2 table). /O1 already implies /Os; spelling it keeps the size
// intent visible on the command line.
std::vector<std::string> msvc_optimize_flags(const std::string& level) {
    if (level == "0") return {"/Od"};
    if (level == "1") return {"/O1"};
    if (level == "2") return {"/O2"};
    if (level == "3") return {"/O2"};  // cl.exe has no distinct -O3; /O2 is its top speed level
    if (level == "s" || level == "z") return {"/O1", "/Os"};
    return {};
}

// The cl.exe flags that change the code generated for a translation unit and that cl.exe checks a /Yu compile's
// against the /Yc compile of its precompiled header: the optimization level and, with section GC, /Gy /Gw. The
// single source of the list for an object compile and for the PCH (EmitKind::Object and EmitKind::Pch), so the two
// cannot drift; a link takes none of it.
static std::vector<std::string> msvc_codegen_flags(const CxxInvokeRequest& req) {
    std::vector<std::string> flags = msvc_optimize_flags(req.optimize);
    if (req.section_gc && (req.emit_kind == EmitKind::Object || req.emit_kind == EmitKind::Pch)) {
        for (std::string& flag : section_gc_msvc_compile_flags(req.optimize)) flags.push_back(std::move(flag));
    }
    return flags;
}

// Builds the argv for native MSVC (cl.exe), a wholly separate shape from
// the Clang/GCC branch below -- the two syntaxes (leading-dash vs leading-
// slash, single-step vs two-sided PCH, combined-invocation linker flags via
// `/link`) diverge too much to share structure. See the plan's Phase 2 flag
// table (docs/04-compiler-internals/project-layout.md's Windows-toolchain
// section) for the full GNU->MSVC mapping and its documented gaps:
//   - No -iquote equivalent: MSVC has no quote-vs-angle include-search
//     distinction at all -- unlike -iquote, an MSVC /I directory is
//     consulted for *both* quote- and angle-form includes, for every file
//     in the whole translation unit, regardless of argv position. This used
//     to make adding out_dir as /I unsafe: real-hardware verification once
//     showed it let a natpy-generated `string.h` stdlib module shadow the
//     *system* <string.h> for angle-bracket includes, breaking MSVC's own
//     STL internals. driver.cpp's module_header_relpath() now defuses that
//     at the source: every root-level module name -- the only names short
//     enough to ever collide with a real C standard header (`string`,
//     `math`, `types`, ...) -- is wrapped in its own `<name>/__init__.h`
//     directory, so a bare `string.h` never exists under out_dir, a library
//     bundle's include/ dir to
//     begin with. req.include_dirs (below, the plain /I loop) therefore
//     safely carries all three now, same as Clang/GCC's -I -- this is what
//     lets a cross-module import resolve on MSVC at all (a module's *own*
//     header never needed this: same-directory quote resolution, checked
//     before any /I on every compiler, covers that case for free).
//     req.quote_include_dirs is left empty by driver.cpp -- nothing needs
//     quote-only treatment anymore -- so this backend never has anything to
//     consume there regardless.
//   - No ThinLTO linker cache equivalent: req.lto_cache is silently unused
//     for MSVC (documented parity gap, not a bug -- /LTCG has no per-run
//     cache-directory concept the way Clang/GCC's thin/incremental LTO do).
//   - CRT linkage is hardcoded to /MD (dynamic CRT) for v1; no user-facing
//     flag exposes /MT (open item in the plan, needs explicit sign-off
//     before ever changing).
//   - PCH creation (EmitKind::Pch) emits /Yc+/Fp assuming req.source_files
//     is a wrapper .cpp that #includes the PCH header (MSVC's /Yc
//     cannot precompile a bare header the way Clang/GCC's `-x c++-header`
//     can) -- driver.cpp does not yet supply that wrapper for the MSVC path;
//     wiring it up, and the PCH-*consuming* side (/Yu+/Fp+/FI on every
//     compiling TU), is Phase 3's PCH-restructuring work, not this phase's.
//   - C sources (SourceLanguage::C) are compiled with /TC and none of the
//     C++-only options (/EHsc, /permissive-, /std:, /Zc:__cplusplus), and take
//     no PCH. cl.exe cannot compile Objective-C: the result for ObjC/ObjCxx
//     is an empty argv, and invoke_backend reports the reason without
//     building one.
std::vector<std::string> build_msvc_argv(const CxxInvokeRequest& req,
                                         const ResolvedToolchain& rt) {
    const SourceLanguage language = effective_language(req);
    if (is_objective_c(language)) {
        return {};
    }
    const bool c_language = language == SourceLanguage::C;

    std::vector<std::string> argv;
    bool have_cache = !rt.cache_wrapper.empty() && !req.no_cache_wrapper;
    if (have_cache) {
        const std::vector<std::string> wrapper = cache_wrapper_argv(rt, req);
        argv.insert(argv.end(), wrapper.begin(), wrapper.end());
    }
    argv.push_back(rt.cxx_path);
    argv.push_back("/nologo");  // suppress the copyright banner from combined_output
    if (c_language) {
        argv.push_back("/TC");  // compile every source as C, whatever its extension
    }
    // Standard C++ exception-handling model. Without this, cl.exe's STL
    // headers only partially model the exception hierarchy ("'exception':
    // base class undefined" errors from <stdexcept>/<optional>); NatPy's
    // runtime uses genuine C++ exceptions throughout (exceptions.md), so it
    // is required for any MSVC compile of NatPy-emitted or -runtime code.
    if (!c_language) {
        argv.push_back("/EHsc");
        if (req.emit_kind == EmitKind::Object || req.emit_kind == EmitKind::Pch) {
            argv.push_back(compile_rtti(req) ? "/GR" : "/GR-");  // runtime-type-info.md §8
        }
    }
    // Disables MSVC's legacy non-conformant-parser compatibility mode.
    // Without it, /std:c++20 alone is not enough: <compare>'s C++20 concept
    // syntax (std::partial_order and friends, pulled in transitively by
    // NatPy's own string.h) fails to parse under permissive mode.
    if (!c_language) {
        argv.push_back("/permissive-");
    }
    // Raises the COFF object file's number-of-sections limit. NatPy-emitted
    // code for a single Python module can synthesize a large amount of
    // inline/templated C++ in one translation unit (e.g. several builtin
    // container-constructor specializations materializing a fixed enum
    // member list each, across a handful of test classes in one file) --
    // MSVC's *default* object format section count is far lower than what a
    // TU this size routinely needs, hit in practice as a real CI failure
    // ("fatal error C1128: number of sections exceeded object file format
    // limit: compile with /bigobj") well before any comparable limit on
    // Clang/GCC's ELF/Mach-O object formats. /bigobj is Microsoft's own
    // documented, no-downside mitigation (larger section count only,
    // otherwise behaviorally identical) -- applied unconditionally rather
    // than only for the one TU that happened to hit the limit first, since
    // any sufficiently large generated module can hit the same wall. Verified
    // against a real CI failure (cases_aggregate's enums/__init__.cpp) on the
    // real Windows/MSVC worker: 157/157 harness runs pass with this flag,
    // where cases_aggregate previously failed outright with C1128.
    argv.push_back("/bigobj");

    if (!c_language && !req.std_version.empty()) {
        argv.push_back("/std:" + req.std_version);
        // cl.exe reports __cplusplus as 199711L (C++98) by default
        // regardless of /std:, for legacy-macro-compatibility reasons;
        // /Zc:__cplusplus makes it reflect the real selected standard. Any
        // of NatPy's own headers (or a dependency's) gating on __cplusplus
        // directly, rather than the MSVC-internal _MSVC_LANG the STL
        // itself uses, would otherwise silently take a pre-C++20 branch.
        argv.push_back("/Zc:__cplusplus");
        // Drops the unreferenced inline functions and templates' code before codegen instead of leaving it to the
        // linker, so the headers' many unused inline definitions cost no object-file code (a smaller object, a
        // faster compile). Conforming code is unaffected; the precompiled header and every object take the same flag.
        argv.push_back("/Zc:inline");
    }

    // The code-generation flags, one list for the precompiled header and every object that uses it: cl.exe refuses
    // to mix them (C4653 "compiler option ... is inconsistent with the precompiled header; current command-line
    // option will be ignored") and then compiles each user unoptimized, so the PCH's /Yc compile takes exactly
    // what the /Yu compiles take. /GL is the one exception (see below).
    for (std::string& flag : msvc_codegen_flags(req)) argv.push_back(std::move(flag));

    if (req.debug) {
        // Debug info embedded in each object (/Z7), not a shared vcNNN.pdb: natpy compiles translation
        // units in parallel, and concurrent cl.exe processes writing one /Zi database fail with C1041.
        argv.push_back("/Z7");
    }

    // Whole-program optimization (compile side of /LTCG). Not on the header precompile: a /GL object compiled with
    // /Yu keeps a reference to the .pch, and cl.exe accepts the mix (no C4653) -- driver.cpp builds no MSVC PCH
    // for an LTO library at all.
    if (req.flto && req.emit_kind != EmitKind::Pch) {
        argv.push_back("/GL");
    }

    // Hardcoded dynamic-CRT linkage for v1 (see comment above the function).
    if (req.emit_kind == EmitKind::Object || req.emit_kind == EmitKind::Pch ||
        req.emit_kind == EmitKind::Binary || req.emit_kind == EmitKind::Static ||
        req.emit_kind == EmitKind::Shared) {
        argv.push_back("/MD");
    }

    // req.quote_include_dirs is never populated by driver.cpp anymore (see
    // the function's own top comment) -- everything MSVC needs -- out_dir,
    // any loaded bundle's include/ dir -- is on req.include_dirs already, now that
    // module_header_relpath() keeps every root-level module name out of any
    // bare-filename collision with a real C standard header.
    for (const std::string& dir : req.include_dirs) {
        argv.push_back("/I" + dir);
    }

    // PCH consumption: every non-Pch-creating TU that participates in an
    // MSVC PCH gets /Yu"<header>" (use, don't create) + /Fp<path> (which
    // .pch artifact) + /FI"<header>" (force-include, the direct analog of
    // the Clang/GCC branch's `-include <header>` -- driver.cpp does not
    // push msvc_pch_header/msvc_pch_path-bearing requests through cxxflags
    // the way it does for Clang/GCC, precisely because /Yu/Fp/FI are
    // structured flags, not a single opaque token pair). A C translation unit
    // cannot use a C++ precompiled header and gets none.
    if (req.emit_kind != EmitKind::Pch && !req.msvc_pch_header.empty() && !c_language) {
        argv.push_back("/Yu" + req.msvc_pch_header);
        if (!req.msvc_pch_path.empty()) {
            argv.push_back("/Fp" + req.msvc_pch_path);
        }
        argv.push_back("/FI" + req.msvc_pch_header);
        // A /Yu compile whose codegen options (C4653) differ from the precompiled header's is only warned about, and
        // cl.exe then ignores the option and compiles the unit unoptimized. Make that an error so the mismatch can
        // never go unnoticed; C4605 (a /D given here but not to the PCH) is promoted too, best effort.
        argv.push_back("/we4653");
        argv.push_back("/we4605");
    }

    for (const std::string& f : req.cxxflags) {
        if (!f.empty()) argv.push_back(f);
    }

    if (req.emit_kind == EmitKind::Pch) {
        // PCH creation: /Yc"<header>" precompiles everything up to and
        // including the #include of <header> in the given source, which
        // must be a wrapper .cpp that #includes msvc_pch_header (MSVC's
        // /Yc cannot precompile a bare header directly the way Clang/GCC's
        // `-x c++-header` can) -- driver.cpp's PCH step is responsible for
        // writing that wrapper .cpp and passing it as source_files[0].
        // /Fp<msvc_pch_path> (falling back to req.output, kept for
        // backward-compatible callers) names the .pch artifact explicitly.
        std::string pch_out = !req.msvc_pch_path.empty() ? req.msvc_pch_path : req.output;
        if (!req.msvc_pch_header.empty() && !pch_out.empty()) {
            argv.push_back("/Yc" + req.msvc_pch_header);
            argv.push_back("/Fp" + pch_out);
        }
        // Object output for the PCH-owning TU (driver.cpp sets req.output to
        // this path, distinct from pch_out/`/Fp` above): without `/c`, cl.exe
        // defaults to compile-and-link, which fails outright (no `main`) once
        // this wrapper TU has nothing in it but the one #include. Even when
        // that link failure went unnoticed (a bare compile still emits the
        // .pch before any linking is attempted), the resulting .obj was
        // never captured -- and MSVC's linker requires the *exact* object
        // file that owns a /Yc PCH to be part of the final link (it holds
        // the compiled code for everything the wrapper TU contains before
        // its #include boundary), so every real link later failed with
        // "LNK2011: precompiled object not linked in".
        if (!req.msvc_pch_header.empty() && !req.output.empty()) {
            argv.push_back("/c");
            argv.push_back("/Fo" + req.output);
        }
        for (const std::string& s : req.source_files) {
            argv.push_back(s);
        }
        return argv;
    }

    for (const std::string& s : req.source_files) {
        argv.push_back(s);
    }

    if (req.emit_kind == EmitKind::Object) {
        argv.push_back("/c");
        if (!req.output.empty()) {
            argv.push_back("/Fo" + req.output);
        }
        if (!req.dep_file.empty()) {
            argv.push_back("/sourceDependencies");
            argv.push_back(req.dep_file);
        }
        return argv;
    }

    if (req.emit_kind == EmitKind::Shared) {
        argv.push_back("/LD");
    }
    if (!req.output.empty()) {
        argv.push_back("/Fe" + req.output);
    }

    // Linker-only flags go after /link in a combined cl.exe compile+link
    // invocation. /DEBUG and /LTCG have no compile-step spelling (unlike
    // -g/-flto, which apply identically to both steps under Clang/GCC).
    std::vector<std::string> link_flags;
    if (req.debug) link_flags.push_back("/DEBUG");
    if (req.flto) link_flags.push_back("/LTCG");
    // Before the user's flags, so an `/OPT:` in --ldflags still wins. Identical-code folding is withheld from a debug
    // link and from one that carries a sanitizer.
    if (req.emit_kind == EmitKind::Binary || req.emit_kind == EmitKind::Shared) {
        const bool icf = !req.debug && !names_sanitizer(req.cxxflags) && !names_sanitizer(req.ldflags);
        for (std::string& flag : section_gc_msvc_link_flags(req.section_gc, req.optimize, icf)) {
            link_flags.push_back(std::move(flag));
        }
    }
    if (req.emit_kind == EmitKind::Binary) link_flags.push_back("/STACK:" + std::to_string(kWindowsStackReserve));
    for (const std::string& f : req.ldflags) {
        if (!f.empty()) link_flags.push_back(f);
    }
    if (!link_flags.empty()) {
        argv.push_back("/link");
        for (const std::string& f : link_flags) {
            argv.push_back(f);
        }
    }

    return argv;
}

// --------------------------------------------------------------------------
// build_cxx_argv (spec §2)
// --------------------------------------------------------------------------

std::vector<std::string> build_cxx_argv(const CxxInvokeRequest& req,
                                          const ResolvedToolchain& rt) {
    if (rt.compiler_type == CompilerType::MSVC) {
        return build_msvc_argv(req, rt);
    }

    const SourceLanguage language = effective_language(req);

    std::vector<std::string> argv;
    // ccache is a *compiler* cache: it hashes preprocessed source input to
    // key its cache, which has no meaning for a link invocation (arbitrarily
    // many .o files, no source to hash). Restrict wrapping to the two
    // compile-shaped emit kinds -- wrapping Binary/Shared (the link step)
    // broke a large aggregate test (cases_aggregate) whose link line is long
    // enough to need a response file: with the *entire* argv hidden behind
    // one opaque `@rspfile` token, ccache's own arg parser has nothing to
    // classify as "not a compile" and pass through, so it fails the spawn
    // outright with no useful diagnostic (natpy's own "C++ linker failed
    // with exit code 1" carries no compiler/linker stderr at all -- ccache
    // never got far enough to invoke one).
    bool have_cache = !rt.cache_wrapper.empty() && !req.no_cache_wrapper &&
                       (req.emit_kind == EmitKind::Object || req.emit_kind == EmitKind::Pch);
    // Reserve a rough upper bound so the ordering comments below read in
    // append order.  Extra room when a cache wrapper is active
    // (wrapper + real compiler in argv[0..1]).
    argv.reserve(8 + req.include_dirs.size() + req.cxxflags.size() +
                 req.source_files.size() + req.ldflags.size() + (have_cache ? 5 : 0));

    // Cache wrapper (ccache): wraps the real compiler transparently.
    // argv layout: wrapper, real-compiler, [flags...].
    if (have_cache) {
        const std::vector<std::string> wrapper = cache_wrapper_argv(rt, req);
        argv.insert(argv.end(), wrapper.begin(), wrapper.end());
    }

    // After the wrapper prefix: the resolved compiler path (empty if !found --
    // invoke_backend short-circuits before spawn).
    argv.push_back(rt.cxx_path);

    // clang-cl: the MSVC target and its dynamic CRT (the `/MD` of cl.exe, which every NatPy library and its host
    // share: shared-libraries.md I2) on every compile, precompile and link; the link runs lld-link.
    if (rt.msvc_target) {
        argv.push_back(kClangMsvcTarget);
        argv.push_back("-fms-runtime-lib=dll");
        if (req.emit_kind == EmitKind::Binary || req.emit_kind == EmitKind::Shared) {
            argv.push_back("-fuse-ld=lld");
            // Clang's driver links ASan's dynamic-CRT thunk only on seeing `/MD` or `-D_DLL`, never for
            // `-fms-runtime-lib=dll`; its static-CRT thunk defines `malloc`/`free` over the UCRT DLL's.
            auto names_asan = [](const std::vector<std::string>& flags) {
                for (const std::string& flag : flags) {
                    if (flag.rfind("-fsanitize=", 0) == 0 && flag.find("address") != std::string::npos) return true;
                }
                return false;
            };
            if (names_asan(req.cxxflags) || names_asan(req.ldflags)) argv.push_back("-D_DLL");
        }
    }

    // -std=<version>, one glued token (e.g. -std=c++17). A C or Objective-C
    // compile takes the compiler's own default C standard: a C++ standard is
    // not a valid value there.
    if (!req.std_version.empty() && is_cxx_family(language)) {
        argv.push_back("-std=" + req.std_version);
    }
    const bool compiles = req.emit_kind == EmitKind::Object || req.emit_kind == EmitKind::Pch;
    if (compiles && is_cxx_family(language) && !compile_rtti(req)) {
        argv.push_back("-fno-rtti");
    }
    // `a * b + c` fuses into one instruction, across statements too, wherever the target has one (operators-dunders.md
    // §5, "Rounding"). A build's own flag comes later and wins.
    if (compiles && is_cxx_family(language) && !req.native_source) {
        argv.push_back(req.round_each_op ? "-ffp-contract=off" : "-ffp-contract=fast");
    }

    // -O<level>, one glued token (e.g. -O0, -O2, -Os) -- NOT "-O 2".
    if (!req.optimize.empty()) {
        argv.push_back("-O" + req.optimize);
    }

    // One section per function and data object, so the link can drop what nothing references (section_gc.h). An
    // object compile only: Clang and GCC check -O against the PCH (it takes it above) but no section option, and a
    // header precompile has no code.
    const LinkerStyle linker_style = req.section_gc ? rt.linker_style : LinkerStyle::None;
    if (req.emit_kind == EmitKind::Object) {
        for (std::string& flag : section_gc_compile_flags(linker_style, req.optimize)) {
            argv.push_back(std::move(flag));
        }
    }

    // -g if debug info requested.
    if (req.debug) {
        argv.push_back("-g");
    }

    // -flto (link-time optimization), skipped for PCH generation (a header
    // precompile carries no codegen). Clang gets -flto=thin (thin LTO:
    // bitcode objects, scalable + incremental via the linker cache below);
    // GCC gets -flto and, when a cache dir is set, -flto-incremental=<dir>
    // (GCC 15+ incremental LTO cache). GCC's cache flag belongs on the
    // compile step too (its docs/example show it on `-c`); Clang's cache
    // control is a linker-only option emitted in the link branch below.
    if (req.flto && req.emit_kind != EmitKind::Pch) {
        if (rt.compiler_type == CompilerType::GCC) {
            argv.push_back("-flto");
            if (!req.lto_cache.empty()) {
                argv.push_back("-flto-incremental=" + req.lto_cache);
            }
        } else {
            argv.push_back("-flto=thin");
        }
    }

    // -I<dir> per include directory (header-only runtime lives under one of
    // these, so no .a/.so link is needed). out_dir (a project's own emitted
    // modules) is one of these, not a quote-only -iquote dir: a bare
    // `<string.h>` (angle brackets, e.g. from libc++'s own <cstring>) cannot
    // resolve to anything under out_dir, since a root-level module like
    // NatPy's own stdlib `string` is emitted wrapped in its own
    // `string/__init__.h` directory (module_header_relpath(),
    // type_mapping.h) -- no file literally named `string.h` exists there, so
    // there is no libc++ <optional>/<__ranges/movable_box.h> circular-
    // dependency false hit to guard against on Apple Clang 17+ either.
    for (const std::string& dir : req.include_dirs) {
        argv.push_back("-I" + dir);
    }
    // req.quote_include_dirs is never populated by driver.cpp anymore (see
    // build_msvc_argv's top comment) -- kept as a genuine quote-only
    // mechanism for any future case that needs one; a no-op loop today.
    for (const std::string& dir : req.quote_include_dirs) {
        argv.push_back("-iquote" + dir);
    }

    // --cxxflags forwarded verbatim (already whitespace-split by the CLI).
    for (const std::string& f : req.cxxflags) {
        if (!f.empty()) argv.push_back(f);
    }

    // Source files for Object/Pch/other emit kinds.
    // Pch puts them after -x c++-header (see that branch).
    if (req.emit_kind != EmitKind::Pch) {
        // -x names the language of the inputs that follow it, so a C, Objective-C or Objective-C++ source is
        // compiled as such whatever its extension. Nothing follows the sources but -c/-o, so no "-x none" is needed.
        if (const char* name = gnu_language_name(language); name != nullptr && !req.source_files.empty()) {
            argv.push_back("-x");
            argv.push_back(name);
        }
        for (const std::string& s : req.source_files) {
            argv.push_back(s);
        }
    }

    if (req.emit_kind == EmitKind::Object) {
        // Compile-only: produce a .o file from each source. `-c` compiles
        // only; `-o` lets the driver control the output path so the link
        // step can find the object files.
        argv.push_back("-c");
        if (!req.output.empty()) {
            argv.push_back("-o");
            argv.push_back(req.output);
        }
        if (!req.dep_file.empty()) {
            argv.push_back("-MD");
            argv.push_back("-MF");
            argv.push_back(req.dep_file);
        }
    } else if (req.emit_kind == EmitKind::Pch) {
        // Precompiled-header generation: compile a header with -x c++-header.
        // Clang produces <header>.pch with explicit -o, GCC produces <header>.gch
        // automatically without -o. We let the caller (driver) provide the
        // expected output path via req.output and emit -o only for Clang.
        argv.push_back("-x");
        argv.push_back("c++-header");
        // Source files here are the header to precompile.
        for (const std::string& s : req.source_files) {
            argv.push_back(s);
        }
        // Clang needs explicit -o for PCH; GCC auto-names it <header>.gch
        // and ignores -o, so we only emit -o when we detect Clang.
        if (rt.compiler_type == CompilerType::Clang && !req.output.empty()) {
            argv.push_back("-o");
            argv.push_back(req.output);
        }
        if (have_cache && !cache_wrapper_takes(argv)) drop_cache_wrapper(argv, rt, req);
        return argv;
    } else {
        // -shared for shared libraries.
        if (req.emit_kind == EmitKind::Shared) {
            argv.push_back("-shared");
        }
        // Output / link. lld-link writes a program exactly where `-o` says, where link.exe and the mingw driver add
        // `.exe` to a name without an extension (driver.cpp linked_output_path); clang-cl adds it here to match.
        if (!req.output.empty()) {
            argv.push_back("-o");
            const bool bare_program = rt.msvc_target && req.emit_kind == EmitKind::Binary &&
                                      !std::filesystem::path(req.output).has_extension();
            argv.push_back(bare_program ? req.output + ".exe" : req.output);
        }

        // ThinLTO linker cache (link step only, Clang). Apple's ld64 (Mach-O),
        // ELF ld.lld and GNU ld / gold's LLVMgold plugin spell the same concept
        // differently (resolve_toolchain probes which ELF linker runs), and COFF
        // lld-link uses a non-`-Wl,`-shaped option; only emit the flag for
        // the platform's actual linker. GCC's incremental cache is already
        // handled by -flto-incremental above.
        if (req.flto && !req.lto_cache.empty() &&
            rt.compiler_type != CompilerType::GCC) {
#if defined(_WIN32) || defined(__MINGW32__)
            // clang++'s own driver does not recognize a bare `/lldltocache:`
            // token (it starts with `/`, which the driver otherwise treats
            // as a positional input path, producing a "no such file or
            // directory" error) -- -Xlinker forwards the next argv token to
            // the linker (lld-link, whose own flag spelling this is)
            // verbatim, as two argv entries, unlike -Wl,'s single
            // comma-joined token (which would also work here since the path
            // has no embedded comma, but -Xlinker avoids that assumption
            // entirely for a path that theoretically could).
            argv.push_back("-Xlinker");
            argv.push_back("/lldltocache:" + req.lto_cache);
#elif defined(__APPLE__)
            argv.push_back("-Wl,-cache_path_lto," + req.lto_cache);
#else
            argv.push_back(elf_lto_cache_flag(rt.links_with_lld, req.lto_cache));
#endif
        }

        // Dead-section removal and identical-code folding, before --ldflags so a user flag can still follow them.
        // A sanitizer anywhere on the command line withholds the folding (names_sanitizer).
        if (req.emit_kind == EmitKind::Binary || req.emit_kind == EmitKind::Shared) {
            const bool icf = !names_sanitizer(req.cxxflags) && !names_sanitizer(req.ldflags);
            for (std::string& flag : section_gc_link_flags(linker_style, req.optimize, icf)) {
                argv.push_back(std::move(flag));
            }
            // lld-link has link.exe's defaults (`/OPT:REF,ICF` unless `/DEBUG`), so its passes are spelled either way,
            // and folding is withheld from a debug link, as for cl.exe.
            if (rt.linker_style == LinkerStyle::LldLink) {
                for (std::string& flag : section_gc_lld_link_flags(req.section_gc, req.optimize, icf && !req.debug)) {
                    argv.push_back(std::move(flag));
                }
            }
        }

        // A Windows program's stack is 1 MiB unless its link asks for more.
        if (req.emit_kind == EmitKind::Binary && rt.linker_style == LinkerStyle::LldLink) {
            argv.push_back("-Wl,/STACK:" + std::to_string(kWindowsStackReserve));
        } else if (req.emit_kind == EmitKind::Binary && linker_style == LinkerStyle::LldGnu) {
            argv.push_back("-Wl,--stack," + std::to_string(kWindowsStackReserve));
        }

        // --ldflags forwarded verbatim, after sources.
        for (const std::string& f : req.ldflags) {
            if (!f.empty()) argv.push_back(f);
        }
    }

    if (have_cache && !cache_wrapper_takes(argv)) drop_cache_wrapper(argv, rt, req);
    return argv;
}

// --------------------------------------------------------------------------
// invoke_backend orchestration (spec §4)
// --------------------------------------------------------------------------

namespace {

// One captured command, in the shape CxxInvokeResult and ArchiveResult share. A command that could not be started
// has no output of its own, so the reason is folded into the text the driver shows.
struct CapturedRun {
    bool ok = false;
    int exit_code = 0;
    std::string combined_output;
};

CapturedRun run_captured(const std::vector<std::string>& argv, bool verbose) {
    ProcessOptions options;
    options.verbose = verbose;
    options.capture_output = true;
    ProcessResult process = run_process(argv, options);

    CapturedRun run;
    run.ok = process.exit_code == 0 && process.spawn_error.empty();
    run.exit_code = process.exit_code;
    run.combined_output = std::move(process.output);
    if (!process.spawn_error.empty()) {
        if (!run.combined_output.empty() && run.combined_output.back() != '\n') run.combined_output += '\n';
        run.combined_output += "natpy backend: " + process.spawn_error;
    }
    return run;
}

}  // namespace

ArchiveResult create_static_archive(const std::vector<std::string>& object_files,
                                     const std::string& output, bool verbose,
                                     CompilerType compiler_type,
                                     const std::string& ar_override) {
    ArchiveResult result;
    if (object_files.empty()) {
        result.error_message = "create_static_archive: no object files given for '" + output + "'";
        return result;
    }

    // Best-effort: delete a stale archive first, mirroring `ar rcs`'s own
    // "replace/create" semantics but making a leftover archive from a prior
    // failed run impossible to mistake for a fresh one if the spawn itself
    // fails before `ar`/`lib.exe` ever runs.
    std::error_code ec;
    std::filesystem::remove(output, ec);

#if defined(_WIN32) || defined(__MINGW32__)
    if (compiler_type == CompilerType::MSVC) {
        // lib.exe (MSVC's archiver, also shipped as llvm-lib in an LLVM
        // install) uses `/OUT:<output>` as one combined token, not a
        // positional argument, and has no `rcs`-style mode string.
        std::string tool = ar_override;
        if (tool.empty()) tool = which("lib.exe", std::getenv("PATH") ? std::getenv("PATH") : "", ";");
        if (tool.empty()) tool = which("lib", std::getenv("PATH") ? std::getenv("PATH") : "", ";");
        if (tool.empty()) tool = "lib.exe";
        std::vector<std::string> argv = {tool, "/NOLOGO", "/OUT:" + output};
        for (const std::string& obj : object_files) argv.push_back(obj);

        CapturedRun run = run_captured(argv, verbose);
        result.ok = run.ok;
        result.exit_code = run.exit_code;
        result.combined_output = std::move(run.combined_output);
        return result;
    }
    std::string tool = ar_override;
    if (tool.empty()) tool = which("llvm-ar.exe", std::getenv("PATH") ? std::getenv("PATH") : "", ";");
    if (tool.empty()) tool = which("llvm-ar", std::getenv("PATH") ? std::getenv("PATH") : "", ";");
    if (tool.empty()) tool = "llvm-ar.exe";
    std::vector<std::string> argv = {tool, "rcs", output};
#else
    (void)compiler_type;  // MSVC is Windows-only; no-op elsewhere
    std::string tool = ar_override;
    if (tool.empty()) tool = which_posix("ar");
    if (tool.empty()) tool = "ar";
    std::vector<std::string> argv = {tool, "rcs", output};
#endif
    for (const std::string& obj : object_files) argv.push_back(obj);

    CapturedRun run = run_captured(argv, verbose);
    result.ok = run.ok;
    result.exit_code = run.exit_code;
    result.combined_output = std::move(run.combined_output);
    return result;
}

std::string compiler_identity(const ResolvedToolchain& rt) {
    // cl.exe prints its version banner when run without arguments; Clang and GCC print it for --version.
    std::vector<std::string> argv = {rt.cxx_path};
    if (rt.compiler_type != CompilerType::MSVC) argv.push_back("--version");
    CapturedRun run = run_captured(argv, false);
    return rt.cxx_path + "\n" + run.combined_output;
}

CxxInvokeResult invoke_backend(const CxxInvokeRequest& req) {
    ResolvedToolchain rt = resolve_toolchain(req);

    // cl.exe has no Objective-C front end: a pre-spawn failure like a missing toolchain, whatever the compiler's
    // presence on disk (build_cxx_argv would yield no argv for it either).
    if (rt.compiler_type == CompilerType::MSVC && is_objective_c(effective_language(req))) {
        CxxInvokeResult result;
        result.ok = false;
        result.exit_code = 0;
        result.cxx_path = rt.cxx_path;
        result.error_message = kObjectiveCNeedsClangOrGcc;
        return result;
    }

    if (!rt.found) {
        CxxInvokeResult result;
        result.ok = false;
        result.exit_code = 0;
        result.combined_output = "";
        result.cxx_path = rt.cxx_path;
        // Pre-spawn failure: populate error_message and leave
        // combined_output empty so the driver knows this is a toolchain
        // problem, distinct from a post-spawn compile failure.
        result.error_message = "toolchain not found: " + rt.cxx_path + " (" + rt.how + ")";
        return result;
    }

    std::vector<std::string> argv = build_cxx_argv(req, rt);
    CapturedRun run = run_captured(argv, req.verbose);

    CxxInvokeResult result;
    result.ok = run.ok;
    result.exit_code = run.exit_code;
    result.combined_output = std::move(run.combined_output);
    result.cxx_path = rt.cxx_path;
    result.error_message = "";
    return result;
}

}  // namespace natpy::backend
