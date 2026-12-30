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
#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <iterator>
#include <map>
#include <mutex>
#include <sstream>
#include <string>
#include <utility>
#include <vector>

#include "process.h"

namespace natpy::backend {

namespace fs = std::filesystem;

namespace {

bool path_exists(const std::string& p) {
    std::error_code ec;
    return fs::exists(p, ec);
}

bool is_program(const fs::path& path, HostPlatform platform) {
    std::error_code ec;
    const fs::file_status status = fs::status(path, ec);
    if (!fs::exists(status)) return false;
    constexpr fs::perms any_exec = fs::perms::owner_exec | fs::perms::group_exec | fs::perms::others_exec;
    // Windows has no execute permission; elsewhere a directory or a data file named like the program is none.
    return platform == HostPlatform::Windows ||
           (fs::is_regular_file(status) && (status.permissions() & any_exec) != fs::perms::none);
}

// The first program called `name` in the directories of the host's PATH, or empty. On Windows the name with `.exe` is
// looked for first, as CreateProcessW does.
std::string which(const std::string& name, const ToolchainHost& host) {
    const bool windows = host.platform == HostPlatform::Windows;
    std::vector<std::string> spellings = {name};
    if (windows) spellings.insert(spellings.begin(), name + ".exe");
    const std::string path = host.env("PATH").value_or("");
    for (const std::string& spelling : spellings) {
        std::istringstream dirs(path);
        for (std::string dir; std::getline(dirs, dir, windows ? ';' : ':');) {
            const fs::path candidate = fs::path(dir) / spelling;
            if (!dir.empty() && is_program(candidate, host.platform)) return candidate.generic_string();
        }
    }
    return {};
}

// The ccache natpy wraps compiles with, found once per process.
const CacheTool& cache_tool() {
    static const CacheTool tool = find_cache_tool(this_host());
    return tool;
}

// True iff `path`'s basename is exactly "cl" or "cl.exe" (case-insensitive). cl.exe does not accept `--version`, so MSVC
// is detected from the resolved path's filename alone rather than by spawning the compiler. Both separators count: a
// Windows path is classified the same on every host.
bool is_msvc_cl_basename(const std::string& path) {
    std::string name = path.substr(path.find_last_of("/\\") + 1);  // npos + 1 is 0
    std::transform(name.begin(), name.end(), name.begin(),
                   [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
    return name == "cl" || name == "cl.exe";
}

// The archiver of the LLVM install `compiler` belongs to (llvm-ar beside it), so a ThinLTO archive is indexed by the
// same LLVM version that wrote its bitcode; empty when there is none.
std::string sibling_llvm_ar(const std::string& compiler) {
    for (const char* name : {"llvm-ar.exe", "llvm-ar"}) {
        const fs::path candidate = fs::path(compiler).parent_path() / name;
        if (path_exists(candidate.string())) return candidate.generic_string();
    }
    return {};
}

// The family of the compiler at `path`: MSVC by its name, Clang and GCC by the banner `--version` prints. Unknown when
// it does not exist, fails or prints neither: a missing compiler fails later, at the actual compile.
CompilerType detect_compiler_type(const std::string& path, bool verbose) {
    if (!path_exists(path)) return CompilerType::Unknown;
    if (is_msvc_cl_basename(path)) return CompilerType::MSVC;
    ProcessOptions options;
    options.verbose = verbose;
    const ProcessResult probe = run_process({path, "--version"}, options);
    // The output of a failed run is not a version banner (run_process may append the failed command line to it).
    if (probe.exit_code != 0) return CompilerType::Unknown;
    const auto names = [&](const char* word) { return probe.output.find(word) != std::string::npos; };
    if (names("clang") || names("Clang")) return CompilerType::Clang;
    if (names("gcc") || names("GCC") || names("g++")) return CompilerType::GCC;
    return CompilerType::Unknown;
}

}  // namespace

ToolchainHost this_host() {
    ToolchainHost host;
    host.env = [](const char* name) -> std::optional<std::string> {
        const char* value = std::getenv(name);
        if (value == nullptr) return std::nullopt;
        return std::string(value);
    };
    return host;
}

CacheTool find_cache_tool(const ToolchainHost& host) {
    CacheTool found;
    const std::string exe = which("ccache", host);
    if (exe.empty()) return found;
    // "ccache version 4.9.1"
    const std::string banner = run_process({exe, "--version"}).output;
    int major = 0;
    int minor = 0;
    const std::size_t at = banner.find("ccache version ");
    if (at == std::string::npos || std::sscanf(banner.c_str() + at, "ccache version %d.%d", &major, &minor) != 2 ||
        std::pair(major, minor) < std::pair(4, 8)) {
        return found;
    }
    found.exe = "ccache";
    found.major = major;
    found.minor = minor;
    return found;
}

std::string ask_vswhere(const ToolchainHost& host, const std::string& component, const std::string& property,
                        bool verbose) {
    const std::string vswhere = (fs::path(host.env("ProgramFiles(x86)").value_or("C:\\Program Files (x86)")) /
                                 "Microsoft Visual Studio" / "Installer" / "vswhere.exe")
                                    .string();
    if (!path_exists(vswhere)) return {};
    // Asked once per process: compiles resolve their toolchain from several threads, and vswhere takes a noticeable
    // fraction of a second.
    static std::mutex mutex;
    static std::map<std::vector<std::string>, std::string> answers;
    std::lock_guard<std::mutex> lock(mutex);
    const std::vector<std::string> question = {vswhere,     "-latest", "-products", "*",
                                               "-requires", component, "-property", property};
    const auto [answer, first] = answers.try_emplace(question);
    if (first) {
        ProcessOptions options;
        options.verbose = verbose;
        const ProcessResult run = run_process(question, options);
        if (run.exit_code == 0) answer->second = run.output.substr(0, run.output.find_first_of("\r\n"));
    }
    return answer->second;
}

std::string clang_msvc_bin_dir(const ToolchainHost& host, bool verbose) {
    const auto bin_with_clang = [](const fs::path& vc_dir) {
        const fs::path bin = vc_dir / "Tools" / "Llvm" / "x64" / "bin";
        return path_exists((bin / "clang++.exe").string()) ? bin.generic_string() : std::string();
    };
    const std::string active = bin_with_clang(host.env("VCINSTALLDIR").value_or(""));
    if (!active.empty()) return active;
    return bin_with_clang(
        fs::path(ask_vswhere(host, "Microsoft.VisualStudio.Component.VC.Llvm.Clang", "installationPath", verbose)) / "VC");
}

ResolvedToolchain locate_toolchain(const CxxInvokeRequest& req, const ToolchainHost& host) {
    const bool windows = host.platform == HostPlatform::Windows;
    const bool clang_cl = windows && req.windows_toolchain == WindowsToolchain::ClangCl;
    ResolvedToolchain rt;
    rt.host = host.platform;
    const auto settle = [&](const std::string& found, const std::string& name) {
        rt.found = !found.empty();
        rt.cxx_path = rt.found ? found : name;  // a missing one is named as it was looked for
    };
    // A recipe shared by several machines names a cross compiler without `.exe` (`${NDK_BIN}/clang++`).
    const auto existing = [&](const std::string& path) {
        if (windows && path_exists(path + ".exe")) return path + ".exe";
        return path_exists(path) ? path : std::string();
    };
    if (!req.cxx.empty()) {
        // A name with a separator is a path; a bare one is looked up on PATH.
        const bool is_path = req.cxx.find_first_of("/\\") != std::string::npos;
        settle(is_path ? existing(req.cxx) : which(req.cxx, host), req.cxx);
        rt.how = "user-supplied";
        rt.compiler_type = detect_compiler_type(rt.cxx_path, req.verbose);
        rt.msvc_target = clang_cl && rt.compiler_type == CompilerType::Clang;
    } else if (host.platform == HostPlatform::MacOS) {
        // Apple Clang at a fixed path (project-layout.md §4).
        settle(existing("/usr/bin/clang++"), "/usr/bin/clang++");
        rt.how = "autodetect:macos";
        rt.compiler_type = CompilerType::Clang;
    } else if (windows && req.windows_toolchain == WindowsToolchain::Msvc) {
        settle(which("cl", host), "cl.exe");
        rt.how = "autodetect:windows-msvc";
        rt.compiler_type = CompilerType::MSVC;
    } else if (clang_cl) {
        // LLVM for the MSVC ABI (project-layout.md §4 "Windows -- clang-cl"): the clang++ of Visual Studio's Clang tools,
        // which drives lld-link and finds the MSVC STL and the Windows SDK by itself. A `clang++` on PATH is never taken:
        // it is LLVM-mingw's far more often than not.
        const std::string bin = clang_msvc_bin_dir(host, req.verbose);
        settle(bin.empty() ? "" : bin + "/clang++.exe", "clang++.exe");
        rt.how = rt.found ? "autodetect:windows-clang-cl"
                          : "autodetect:windows-clang-cl; no Visual Studio with the C++ Clang tools "
                            "(Microsoft.VisualStudio.Component.VC.Llvm.Clang) was found, pass --cxx";
        rt.compiler_type = CompilerType::Clang;
        rt.msvc_target = true;
    } else {
        // LLVM-mingw's clang++ on Windows, the distribution's on Linux.
        settle(which("clang++", host), windows ? "clang++.exe" : "clang++");
        rt.how = windows ? "autodetect:windows" : "autodetect:linux";
        rt.compiler_type = rt.found ? CompilerType::Clang : CompilerType::Unknown;
    }
    if (rt.msvc_target) rt.ar_path = sibling_llvm_ar(rt.cxx_path);

    // The linker a Clang driver of this host invokes (section_gc.h). It follows the machine natpy runs on because the
    // compiler is found there: Apple Clang links with Apple's ld (a `-target ...-ios` build on a Mac included), an
    // LLVM-mingw Clang with lld, clang-cl with lld-link. GCC and MSVC have no style: GNU ld has no `--icf`, and link.exe
    // applies /OPT itself.
    if (rt.compiler_type == CompilerType::Clang && host.platform != HostPlatform::Linux) {
        rt.linker_style = !windows                                                ? LinkerStyle::AppleLd
                          : clang_cl                                              ? LinkerStyle::LldLink
                          : req.windows_toolchain == WindowsToolchain::Mingw ? LinkerStyle::LldGnu
                                                                                  : LinkerStyle::None;
    }
    return rt;
}

bool compile_rtti(const CxxInvokeRequest& req) { return req.native_source && req.rtti.value_or(false); }

std::string linker_in_driver_listing(const std::string& listing) {
    std::string linker;
    std::istringstream lines(listing);
    for (std::string line; std::getline(lines, line);) {
        // A command's line is indented and starts with the quoted program.
        const std::string text = line.substr(std::min(line.find_first_not_of(' '), line.size()));
        const std::size_t close = text.find('"', 1);
        if (text.starts_with('"') && close != std::string::npos) linker = text.substr(1, close - 1);
    }
    return linker;
}

std::string elf_lto_cache_flag(bool lld, const std::string& dir) {
    return lld ? "-Wl,--thinlto-cache-dir=" + dir : "-Wl,-plugin-opt,cache-dir=" + dir;
}

static bool is_link(const CxxInvokeRequest& req) {
    return req.emit_kind == EmitKind::Binary || req.emit_kind == EmitKind::Shared;
}

// Whether the link `req` asks for runs ld.lld: `-###` lists the commands the driver would run, with the request's
// own target and linker flags (`-fuse-ld=`, `--target=`), and runs none of them.
static bool clang_links_with_lld(const std::string& cxx, const CxxInvokeRequest& req) {
    std::vector<std::string> argv{cxx};
    argv.insert(argv.end(), req.cxxflags.begin(), req.cxxflags.end());
    argv.insert(argv.end(), req.ldflags.begin(), req.ldflags.end());
    for (const char* flag : {"-flto=thin", "-###", "-x", "c++", "/dev/null", "-o", "/dev/null"}) argv.push_back(flag);
    ProcessOptions options;
    options.verbose = req.verbose;
    const fs::path linker = linker_in_driver_listing(run_process(argv, options).output);
    return linker.filename().string().find("lld") != std::string::npos;
}

ResolvedToolchain resolve_toolchain(const CxxInvokeRequest& req, const ToolchainHost& host) {
    ResolvedToolchain rt = locate_toolchain(req, host);
    // Never wrap cl.exe in ccache: its preprocessor mode hashes every file named by a `#line` directive in the
    // preprocessed output, and natpy's directives name the `.py` source relative to its source root and the generated
    // file relative to out_dir (module_map.h's display_path), neither resolvable from the compile cwd -- so every call
    // ends in "bad input file" and falls back to the real compiler after a wasted full preprocessor pass. Its depend
    // mode avoids the preprocessor but relies on parsing cl.exe's localized `/showIncludes` prefix (ccache's
    // msvc_dep_prefix), silently recording *no* header dependencies under a non-English locale.
    if (rt.compiler_type != CompilerType::MSVC) rt.cache = cache_tool();
    if (host.platform == HostPlatform::Linux && rt.compiler_type == CompilerType::Clang && is_link(req) && req.flto &&
        !req.lto_cache.empty()) {
        rt.links_with_lld = clang_links_with_lld(rt.cxx_path, req);
    }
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
    return language == SourceLanguage::C        ? "c"
           : language == SourceLanguage::ObjC   ? "objective-c"
           : language == SourceLanguage::ObjCxx ? "objective-c++"
                                                : nullptr;
}

bool is_compile(const CxxInvokeRequest& req) {
    return req.emit_kind == EmitKind::Object || req.emit_kind == EmitKind::Pch;
}

// Appends the flags a user or a bundle gave; an empty one (`--cxxflag ""`) is no argument.
void append_flags(std::vector<std::string>& argv, const std::vector<std::string>& flags) {
    std::copy_if(flags.begin(), flags.end(), std::back_inserter(argv), [](const std::string& f) { return !f.empty(); });
}

constexpr const char* kObjectiveCNeedsClangOrGcc = "Objective-C sources need a Clang or GCC toolchain";

}  // namespace

// On Windows, ccache before 4.12 gets its
// arguments through the ANSI code page (it declares no UTF-8 one) and fails on a non-ASCII argument -- a path under a
// directory named outside ASCII -- so such a compile runs the compiler directly.
bool cache_wrapper_takes(const std::vector<std::string>& argv, HostPlatform host, const CacheTool& tool) {
    if (host != HostPlatform::Windows || std::pair(tool.major, tool.minor) >= std::pair(4, 12)) return true;
    return std::all_of(argv.begin(), argv.end(), [](const std::string& token) {
        return std::all_of(token.begin(), token.end(), [](char c) { return static_cast<unsigned char>(c) < 0x80; });
    });
}

// The cache wrapper and the configuration natpy runs it with (`ccache KEY=VALUE... compiler`, which overrides every
// configuration file): ccache decides by content and never by file times (AGENTS.md rule 11). It hashes the compiler's
// bytes rather than its mtime and size, never reuses a file's hash on the strength of its inode, mtime and ctime, and
// ignores the mtime/ctime checks it otherwise makes on headers (`include_file_mtime`/`include_file_ctime` turn those
// checks off: the headers are hashed either way). `pch_defines,time_macros` let it cache a TU that loads natpy's PCH,
// and depend mode, with the depfile natpy asks for, keeps it from running the preprocessor, whose `#line` file names
// it cannot resolve.
static std::vector<std::string> cache_wrapper_argv(const ResolvedToolchain& rt, const CxxInvokeRequest& req) {
    std::vector<std::string> argv = {rt.cache.exe, "compiler_check=content", "inode_cache=false",
                                     "sloppiness=pch_defines,time_macros,include_file_mtime,include_file_ctime"};
    if (!req.dep_file.empty()) argv.push_back("depend_mode=true");
    return argv;
}

// Puts the cache wrapper in front of `argv`, a compile's command, unless there is none or it cannot take the command.
static std::vector<std::string> with_cache_wrapper(std::vector<std::string> argv, const ResolvedToolchain& rt,
                                                   const CxxInvokeRequest& req) {
    if (rt.cache.exe.empty() || req.no_cache_wrapper || !cache_wrapper_takes(argv, rt.host, rt.cache)) return argv;
    std::vector<std::string> wrapped = cache_wrapper_argv(rt, req);
    wrapped.insert(wrapped.end(), argv.begin(), argv.end());
    return wrapped;
}

// Maps -O<level> (0|1|2|3|s|z) to cl.exe's /O switches. MSVC has no split
// between -Os and -Oz; `s` and `z` both map to /O1 (minimize size) with an
// explicit /Os (favor small code) -- the closest equivalent, an approximation
// rather than exact optimization parity (project-layout.md's Windows-toolchain
// plan, Phase 2 table). /O1 already implies /Os; spelling it keeps the size
// intent visible on the command line.
std::vector<std::string> msvc_optimize_flags(const std::string& level) {
    if (level.empty()) return {};
    if (level == "0") return {"/Od"};
    if (level == "1") return {"/O1"};
    if (level == "2" || level == "3") return {"/O2"};  // cl.exe has no distinct -O3; /O2 is its top speed level
    return {"/O1", "/Os"};
}

// The cl.exe flags that change the code generated for a translation unit and that cl.exe checks a /Yu compile's
// against the /Yc compile of its precompiled header: the optimization level and, with section GC, /Gy /Gw. The
// single source of the list for an object compile and for the PCH (EmitKind::Object and EmitKind::Pch), so the two
// cannot drift; a link takes none of it.
static std::vector<std::string> msvc_codegen_flags(const CxxInvokeRequest& req) {
    std::vector<std::string> flags = msvc_optimize_flags(req.optimize);
    if (req.section_gc && is_compile(req)) {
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
//     STL internals. module_header_relpath() now defuses that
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
//   - No ThinLTO linker cache equivalent: req.lto_cache is silently unused
//     for MSVC (documented parity gap, not a bug -- /LTCG has no per-run
//     cache-directory concept the way Clang/GCC's thin/incremental LTO do).
//   - CRT linkage is hardcoded to /MD (dynamic CRT) for v1; no user-facing
//     flag exposes /MT (open item in the plan, needs explicit sign-off
//     before ever changing).
//   - PCH creation (EmitKind::Pch) emits /Yc+/Fp assuming req.source_files
//     is a wrapper .cpp that #includes the PCH header (MSVC's /Yc
//     cannot precompile a bare header the way Clang/GCC's `-x c++-header`
//     can), which backend_build.cpp writes.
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
        if (is_compile(req)) {
            argv.push_back(compile_rtti(req) ? "/GR" : "/GR-");  // runtime-type-info.md §8
        }
    // Disables MSVC's legacy non-conformant-parser compatibility mode.
    // Without it, /std:c++20 alone is not enough: <compare>'s C++20 concept
    // syntax (std::partial_order and friends, pulled in transitively by
    // NatPy's own string.h) fails to parse under permissive mode.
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

    if (!c_language) {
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
    argv.push_back("/MD");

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
        argv.push_back("/Fp" + req.msvc_pch_path);
        argv.push_back("/FI" + req.msvc_pch_header);
        // A /Yu compile whose codegen options (C4653) differ from the precompiled header's is only warned about, and
        // cl.exe then ignores the option and compiles the unit unoptimized. Make that an error so the mismatch can
        // never go unnoticed; C4605 (a /D given here but not to the PCH) is promoted too, best effort.
        argv.push_back("/we4653");
        argv.push_back("/we4605");
    }

    append_flags(argv, req.cxxflags);

    if (req.emit_kind == EmitKind::Pch) {
        // PCH creation: /Yc"<header>" precompiles everything up to and
        // including the #include of <header> in the given source, which
        // must be a wrapper .cpp that #includes msvc_pch_header (MSVC's
        // /Yc cannot precompile a bare header directly the way Clang/GCC's
        // `-x c++-header` can) -- driver.cpp's PCH step is responsible for
        // writing that wrapper .cpp and passing it as source_files[0].
        // /Fp<msvc_pch_path> names the .pch artifact.
        argv.push_back("/Yc" + req.msvc_pch_header);
        argv.push_back("/Fp" + req.msvc_pch_path);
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
        argv.push_back("/c");
        argv.push_back("/Fo" + req.output);
        argv.insert(argv.end(), req.source_files.begin(), req.source_files.end());
        return argv;
    }

    argv.insert(argv.end(), req.source_files.begin(), req.source_files.end());

    if (req.emit_kind == EmitKind::Object) {
        argv.push_back("/c");
        argv.push_back("/Fo" + req.output);
        if (!req.dep_file.empty()) {
            argv.push_back("/sourceDependencies");
            argv.push_back(req.dep_file);
        }
        return argv;
    }

    if (req.emit_kind == EmitKind::Shared) {
        argv.push_back("/LD");
    }
    argv.push_back("/Fe" + req.output);

    // Linker-only flags go after /link in a combined cl.exe compile+link
    // invocation. /DEBUG and /LTCG have no compile-step spelling (unlike
    // -g/-flto, which apply identically to both steps under Clang/GCC).
    argv.push_back("/link");
    if (req.debug) argv.push_back("/DEBUG");
    if (req.flto) argv.push_back("/LTCG");
    // Before the user's flags, so an `/OPT:` in --ldflags still wins. Identical-code folding is withheld from a debug
    // link and from one that carries a sanitizer.
    const bool icf = !req.debug && !names_sanitizer(req.cxxflags) && !names_sanitizer(req.ldflags);
    for (std::string& flag : section_gc_msvc_link_flags(req.section_gc, req.optimize, icf)) argv.push_back(std::move(flag));
    if (req.emit_kind == EmitKind::Binary) argv.push_back("/STACK:" + std::to_string(kWindowsStackReserve));
    append_flags(argv, req.ldflags);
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
    argv.push_back(rt.cxx_path);

    // clang-cl: the MSVC target and its dynamic CRT (the `/MD` of cl.exe, which every NatPy library and its host
    // share: shared-libraries.md I2) on every compile, precompile and link; the link runs lld-link.
    if (rt.msvc_target) {
        argv.push_back(kClangMsvcTarget);
        argv.push_back("-fms-runtime-lib=dll");
        if (is_link(req)) {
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
    if (is_cxx_family(language)) {
        argv.push_back("-std=" + req.std_version);
    }
    const bool compiles = is_compile(req);
    if (compiles && is_cxx_family(language) && !compile_rtti(req)) {
        argv.push_back("-fno-rtti");
    }
    // `a * b + c` fuses into one instruction, across statements too, wherever the target has one (operators-dunders.md
    // §5, "Rounding"). A build's own flag comes later and wins.
    if (compiles && is_cxx_family(language) && !req.native_source) {
        argv.push_back(req.round_each_op ? "-ffp-contract=off" : "-ffp-contract=fast");
    }

    // -O<level>, one glued token (e.g. -O0, -O2, -Os) -- NOT "-O 2".
    argv.push_back("-O" + req.optimize);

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
    // --cxxflags forwarded verbatim (already whitespace-split by the CLI).
    append_flags(argv, req.cxxflags);

    // Source files for Object/Pch/other emit kinds.
    // Pch puts them after -x c++-header (see that branch).
    if (req.emit_kind != EmitKind::Pch) {
        // -x names the language of the inputs that follow it, so a C, Objective-C or Objective-C++ source is
        // compiled as such whatever its extension. Nothing follows the sources but -c/-o, so no "-x none" is needed.
        if (const char* name = gnu_language_name(language); name != nullptr) {
            argv.push_back("-x");
            argv.push_back(name);
        }
        argv.insert(argv.end(), req.source_files.begin(), req.source_files.end());
    }

    if (req.emit_kind == EmitKind::Object) {
        // Compile-only: produce a .o file from each source. `-c` compiles
        // only; `-o` lets the driver control the output path so the link
        // step can find the object files.
        argv.push_back("-c");
        argv.push_back("-o");
        argv.push_back(req.output);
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
        argv.insert(argv.end(), req.source_files.begin(), req.source_files.end());
        // Clang needs explicit -o for PCH; GCC auto-names it <header>.gch
        // and ignores -o, so we only emit -o when we detect Clang.
        if (rt.compiler_type == CompilerType::Clang) {
            argv.push_back("-o");
            argv.push_back(req.output);
        }
    } else {
        // -shared for shared libraries.
        if (req.emit_kind == EmitKind::Shared) {
            argv.push_back("-shared");
        }
        // Output / link. lld-link writes a program exactly where `-o` says, where link.exe and the mingw driver add
        // `.exe` to a name without an extension (driver.cpp linked_output_path); clang-cl adds it here to match.
        const bool bare_program = rt.msvc_target && req.emit_kind == EmitKind::Binary &&
                                  !std::filesystem::path(req.output).has_extension();
        argv.push_back("-o");
        argv.push_back(bare_program ? req.output + ".exe" : req.output);

        // ThinLTO linker cache (link step only, Clang). Apple's ld64 (Mach-O),
        // ELF ld.lld and GNU ld / gold's LLVMgold plugin spell the same concept
        // differently (resolve_toolchain probes which ELF linker runs), and COFF
        // lld-link uses a non-`-Wl,`-shaped option; only emit the flag for
        // the platform's actual linker. GCC's incremental cache is already
        // handled by -flto-incremental above.
        if (req.flto && !req.lto_cache.empty() &&
            rt.compiler_type != CompilerType::GCC) {
            if (rt.host == HostPlatform::Windows) {
                // clang++'s own driver takes a token that starts with `/` for an input path; -Xlinker forwards the next
                // one to lld-link verbatim.
                argv.push_back("-Xlinker");
                argv.push_back("/lldltocache:" + req.lto_cache);
            } else if (rt.host == HostPlatform::MacOS) {
                argv.push_back("-Wl,-cache_path_lto," + req.lto_cache);
            } else {
                argv.push_back(elf_lto_cache_flag(rt.links_with_lld, req.lto_cache));
            }
        }

        // Dead-section removal and identical-code folding, before --ldflags so a user flag can still follow them.
        // A sanitizer anywhere on the command line withholds the folding (names_sanitizer).
        if (is_link(req)) {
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
        append_flags(argv, req.ldflags);
    }

    // ccache is a *compiler* cache: a link, which has no source to hash, is never wrapped -- and one long enough to need
    // a response file would hide its every argument from ccache behind one `@file`.
    return compiles ? with_cache_wrapper(std::move(argv), rt, req) : argv;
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
    run.ok = process.exit_code == 0;
    run.exit_code = process.exit_code;
    run.combined_output = std::move(process.output);
    if (!process.spawn_error.empty()) run.combined_output += "natpy backend: " + process.spawn_error;
    return run;
}

}  // namespace

std::vector<std::string> archive_command(const std::vector<std::string>& object_files, const std::string& output,
                                         CompilerType compiler_type, const std::string& ar_override,
                                         const ToolchainHost& host) {
    const bool windows = host.platform == HostPlatform::Windows;
    // lib.exe (MSVC's archiver) takes `/OUT:<output>` as one token and has no `rcs`-style mode string.
    const bool lib = windows && compiler_type == CompilerType::MSVC;
    const std::string name = lib ? "lib" : windows ? "llvm-ar" : "ar";
    std::string tool = ar_override.empty() ? which(name, host) : ar_override;
    if (tool.empty()) tool = windows ? name + ".exe" : name;
    std::vector<std::string> argv = lib ? std::vector<std::string>{tool, "/NOLOGO", "/OUT:" + output}
                                        : std::vector<std::string>{tool, "rcs", output};
    argv.insert(argv.end(), object_files.begin(), object_files.end());
    return argv;
}

ArchiveResult create_static_archive(const std::vector<std::string>& object_files, const std::string& output, bool verbose,
                                    CompilerType compiler_type, const std::string& ar_override) {
    // A leftover archive of an earlier run would be added to, or mistaken for a fresh one when the archiver never runs.
    std::error_code ec;
    fs::remove(output, ec);
    CapturedRun run =
        run_captured(archive_command(object_files, output, compiler_type, ar_override, this_host()), verbose);
    return {run.ok, run.exit_code, std::move(run.combined_output)};
}

std::string compiler_banner(const ResolvedToolchain& rt) {
    // cl.exe prints its version banner when run without arguments; Clang and GCC print it for --version.
    std::vector<std::string> argv = {rt.cxx_path};
    if (rt.compiler_type != CompilerType::MSVC) argv.push_back("--version");
    return run_captured(argv, false).combined_output;
}

CxxInvokeResult invoke_backend(const CxxInvokeRequest& req) {
    const ResolvedToolchain rt = resolve_toolchain(req);
    CxxInvokeResult result;
    result.cxx_path = rt.cxx_path;
    if (rt.compiler_type == CompilerType::MSVC && is_objective_c(effective_language(req))) {
        // cl.exe has no Objective-C front end: a pre-spawn failure like a missing toolchain, whatever the compiler's
        // presence on disk.
        result.error_message = kObjectiveCNeedsClangOrGcc;
    } else if (!rt.found) {
        result.error_message = "toolchain not found: " + rt.cxx_path + " (" + rt.how + ")";
    } else {
        CapturedRun run = run_captured(build_cxx_argv(req, rt), req.verbose);
        result.ok = run.ok;
        result.exit_code = run.exit_code;
        result.combined_output = std::move(run.combined_output);
    }
    return result;
}

}  // namespace natpy::backend
