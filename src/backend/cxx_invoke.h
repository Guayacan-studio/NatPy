#pragma once

#include <cstddef>
#include <string>
#include <string_view>
#include <vector>
#include <optional>

#include "section_gc.h"

namespace natpy::backend {

/// Build artifact kind, mirrors `--emit`.
enum class EmitKind {
    Binary,    // --emit binary  -> executable
    Static,    // --emit static  -> static library (.a / .lib)
    Shared,    // --emit shared  -> shared library (.so / .dylib / .dll)
    Object,    // compile-only: produce .o files (internal, not exposed via --emit)
    Cpp,       // --emit cpp / -c -> C++ only (no S7 invocation; caller short-circuits)
    Pch,       // precompiled-header generation only (internal)
};

// The main thread's stack of a Windows program, and the default of its threads: what macOS and Linux give a main thread,
// so a recursion that fits there fits everywhere.
inline constexpr int kWindowsStackReserve = 8 * 1024 * 1024;

/// Which Windows toolchain family `resolve_toolchain()`'s autodetect branch
/// should search for. Only meaningful on `_WIN32`; ignored on the other
/// platforms, whose autodetect branch is single-toolchain. Defaults to
/// `Mingw`; MSVC and clang-cl are explicit opt-ins (`--windows-toolchain`),
/// never autodetected ahead of LLVM-mingw.
enum class WindowsToolchain {
    Mingw,   // LLVM-mingw clang++ (project-layout.md's default Windows toolchain)
    Msvc,    // native cl.exe / link.exe / lib.exe
    ClangCl, // LLVM for the MSVC ABI: clang++ --target=x86_64-pc-windows-msvc, lld-link, llvm-ar, the MSVC STL and CRT
};

/// The toolchain a `--windows-toolchain` / `windows-toolchain` value names ("mingw" | "msvc" | "clang-cl", validated
/// where it is read); anything else is the default, LLVM-mingw.
inline WindowsToolchain windows_toolchain_from_name(std::string_view name) {
    if (name == "msvc") return WindowsToolchain::Msvc;
    if (name == "clang-cl") return WindowsToolchain::ClangCl;
    return WindowsToolchain::Mingw;
}

/// The Clang target of the clang-cl toolchain. The GNU-style driver is used rather than `clang-cl.exe` (the same
/// compiler) so the command lines are the LLVM-mingw ones apart from the ABI (project-layout.md §4).
inline constexpr const char* kClangMsvcTarget = "--target=x86_64-pc-windows-msvc";

/// Language of the translation units of one `CxxInvokeRequest` (the extra-source table of
/// docs/04-compiler-internals/project-config.md). A request compiles sources of a single language; the driver
/// issues one request per language group.
enum class SourceLanguage {
    Cxx,     // C++ (.cpp .cc .cxx .c++, and every emitted module): the C++ standard flag, as always
    C,       // C (.c): no C++ standard flag; Clang/GCC `-x c`, MSVC `/TC`
    ObjC,    // Objective-C (.m): Clang/GCC `-x objective-c`, no C++ standard flag
    ObjCxx,  // Objective-C++ (.mm): Clang/GCC `-x objective-c++` plus the C++ standard flag
};

/// The language a source file is compiled as, from its extension (compared case-insensitively): `.cpp .cc .cxx
/// .c++` are C++, `.c` is C, `.m` is Objective-C, `.mm` is Objective-C++; any other extension, or none, gives
/// nullopt. The one place the extra-source extension table lives, so the command line, `pyproject.toml` globs
/// and the driver agree on it.
inline std::optional<SourceLanguage> source_language_for_path(std::string_view path) {
    const std::size_t dot = path.rfind('.');
    const std::size_t separator = path.find_last_of("/\\");
    if (dot == std::string_view::npos || (separator != std::string_view::npos && dot < separator)) {
        return std::nullopt;
    }
    std::string extension(path.substr(dot + 1));
    for (char& c : extension) {
        if (c >= 'A' && c <= 'Z') c = static_cast<char>(c - 'A' + 'a');
    }
    if (extension == "cpp" || extension == "cc" || extension == "cxx" || extension == "c++") {
        return SourceLanguage::Cxx;
    }
    if (extension == "c") return SourceLanguage::C;
    if (extension == "m") return SourceLanguage::ObjC;
    if (extension == "mm") return SourceLanguage::ObjCxx;
    return std::nullopt;
}

/// Inputs the driver collects for the backend. The driver builds these from
/// `out_dir` + the set of emitted modules + the bootstrap TU path.
struct CxxInvokeRequest {
    EmitKind emit_kind = EmitKind::Binary;     // from config.emit
    std::string cxx;                            // --cxx path; empty = autodetect per platform. For a C or Objective-C
                                                // request the driver puts `--cc` here when it was given, so this is
                                                // always "the driver executable of this request".
    std::string std_version = "c++20";          // fixed C++ standard for emitted code (not CLI-configurable)
    std::string optimize = "0";                 // -O value (validated 0|1|2|3|s|z)
    bool debug = false;                         // -g
    bool flto = false;                          // -flto: emitted as -flto=thin (clang) / -flto (gcc)
    std::optional<bool> rtti;                   // -f[no-]rtti; unset = off (compile_rtti)
    bool native_source = false;                 // an extra native source, not a NatPy TU (compile_rtti)
    bool round_each_op = false;                 // `random`, whose seeded floats are the same bits on every CPU
    bool no_cache_wrapper = false;              // never wrap with ccache: the driver's own compile cache serves this
                                                // compile (pipeline.md §7b)
    bool section_gc = true;                     // --no-section-gc clears it: per-function sections and a dead-code
                                                // eliminating link at -O1 and above (section_gc.h)
    std::string lto_cache;                      // --lto-cache dir; empty = no linker cache flag
    std::vector<std::string> cxxflags;          // compile flags of this request, already whitespace-split by the CLI:
                                                // the driver composes exactly the lists `language` receives (every
                                                // language: --ccflags and the -D defines; C/ObjC: --cflags; C++/
                                                // ObjC++: --cxxflags; ObjC/ObjC++: --objcflags), so no flag meant
                                                // for another language ever reaches this compile
    std::vector<std::string> ldflags;           // --ldflags, already whitespace-split by CLI
    std::vector<std::string> include_dirs;      // -I directories (<runtime/include>, maybe more)
    std::vector<std::string> quote_include_dirs; // -iquote directories (<out_dir>, searched for #include "..." only)
    std::vector<std::string> source_files;      // every emitted <module>.cpp + the bootstrap .cpp
    std::string output;                         // -o final artifact path
    bool verbose = false;                       // -v/--verbose: log every external command this module spawns
    WindowsToolchain windows_toolchain = WindowsToolchain::Mingw;  // --windows-toolchain; _WIN32-only

    /// Language of `source_files` for an `EmitKind::Object` request (link, archive and PCH requests stay `Cxx`).
    /// It selects the language flag and whether the C++ standard flag (and, for MSVC, the C++-only options
    /// /EHsc, /permissive-, /Zc:__cplusplus) are passed. MSVC cannot compile Objective-C: for `ObjC`/`ObjCxx`
    /// on an MSVC toolchain `build_cxx_argv` returns an empty vector and `invoke_backend` returns `ok == false`
    /// with `error_message` "Objective-C sources need a Clang or GCC toolchain", without spawning anything.
    SourceLanguage language = SourceLanguage::Cxx;

    // MSVC-only PCH fields (ignored by the Clang/GCC branch, which instead
    // uses the Clang/GCC-shaped `-include <header>` pushed onto cxxflags by
    // the driver -- see driver.cpp's PCH step). MSVC's two-sided /Yc+/Yu
    // model needs the header name and .pch artifact path threaded as
    // structured fields rather than opaque cxxflags tokens, since /Yc vs
    // /Yu depends on emit_kind (Pch = creating TU, everything else =
    // consuming TU) and /FI (force-include) must be paired with /Yu.
    // Empty msvc_pch_header means "no MSVC PCH involvement for this
    // request" (the common case: PCH disabled, or non-MSVC toolchain).
    std::string msvc_pch_header;                // header name, e.g. "natpy_pch_gc.h"
    std::string msvc_pch_path;                  // .pch artifact path, for /Fp

    // `EmitKind::Object` only: where the compiler writes the files it read (`-MD -MF`, or MSVC's
    // `/sourceDependencies` JSON); empty = none.
    std::string dep_file;
};

/// Result of one backend invocation.
struct CxxInvokeResult {
    bool ok = false;                // true iff the subprocess exited 0
    int exit_code = 0;              // subprocess exit status (meaningful even when ok)
    std::string combined_output;    // merged stdout+stderr
    std::string cxx_path;           // resolved compiler path (after autodetect)
    std::string error_message;      // populated when ok==false AND the failure is pre-spawn
                                    // (e.g. toolchain not found). Post-spawn compile failures
                                    // put the diagnostics in combined_output and leave this
                                    // empty -- the driver wraps combined_output into a Diagnostic.
};

/// Compiler type detected during toolchain resolution.
enum class CompilerType {
    Unknown,  // Failed to detect or determine compiler type
    Clang,    // Clang or Apple Clang
    GCC,      // GCC (g++)
    MSVC,     // cl.exe / link.exe / lib.exe (native MSVC). clang-cl is a Clang with `msvc_target` set.
};

/// Resolve the compiler path: return `request.cxx` if non-empty, else
/// autodetect per platform (macOS=/usr/bin/clang++, Linux=clang++ on PATH,
/// Windows=LLVM-mingw clang++ on PATH). Does NOT spawn. Returns the path
/// and whether it appears to exist (best-effort std::filesystem check).
/// Exported so the driver can surface "toolchain not found" before spawn.
struct ResolvedToolchain {
    std::string cxx_path;
    bool found = false;
    std::string how;  // "user-supplied" | "autodetect:<platform>"
    CompilerType compiler_type = CompilerType::Unknown;
    /// The linker the driver invokes, from the host and the compiler family (a Clang on an Apple host links with
    /// Apple's ld, an LLVM-mingw Clang with lld). `None` unless `resolve_toolchain` knows it, which keeps the
    /// section-GC flags off a hand-built toolchain.
    LinkerStyle linker_style = LinkerStyle::None;
    /// On an ELF host, whether this Clang ThinLTO link runs ld.lld, whose LTO cache option differs from the LLVMgold
    /// plugin's of GNU ld and gold. Probed (`-###`) only for such a link with an LTO cache; false otherwise.
    bool links_with_lld = false;
    /// Cache wrapper (ccache) detected in PATH; empty when no cache tool is
    /// available.  When non-empty, build_cxx_argv() prepends this as argv[0]
    /// and the real compiler as argv[1].
    std::string cache_wrapper;
    /// A Clang driving the MSVC target (`--windows-toolchain clang-cl`): GNU-style command lines with
    /// kClangMsvcTarget, the MSVC ABI's file names and the dynamic CRT. See uses_msvc_abi.
    bool msvc_target = false;
    /// The archiver that belongs to this compiler (clang-cl: the llvm-ar beside clang++, so its LLVM version reads
    /// the compiler's bitcode); empty = create_static_archive's own search.
    std::string ar_path;
};
ResolvedToolchain resolve_toolchain(const CxxInvokeRequest& req);

/// Whether the toolchain takes `cl.exe`'s command-line syntax (`/Fo`, `/Yc`+`/Yu`, `/link`): native MSVC only.
inline bool uses_cl_syntax(const ResolvedToolchain& rt) { return rt.compiler_type == CompilerType::MSVC; }

/// Whether the toolchain produces the MSVC ABI -- the MSVC STL and dynamic CRT, `<name>.lib` archives, `<name>.dll`
/// with its `<name>.lib` import library and `<name>.pdb` -- native MSVC or clang-cl.
inline bool uses_msvc_abi(const ResolvedToolchain& rt) {
    return rt.compiler_type == CompilerType::MSVC || rt.msvc_target;
}

/// Whether this compile keeps C++ RTTI (runtime-type-info.md §8). A NatPy TU never does: NatPy's type tests are NTI's,
/// it throws only the RTTI-free NatpyThrown carrier, and it classifies a C++ library exception by reading its typeinfo
/// through the C++ ABI (exceptions.md §7). -frtti gives it to the extra native sources.
bool compile_rtti(const CxxInvokeRequest& req);

/// The linker a Clang driver's `-###` listing would run: the first quoted token of the listing's last command line,
/// empty when it has none. Exposed for testing.
std::string linker_in_driver_listing(const std::string& listing);

/// The ELF ThinLTO cache option for `dir`: ld.lld's own, or the LLVMgold plugin's that GNU ld and gold take.
std::string elf_lto_cache_flag(bool lld, const std::string& dir);

/// Build the full compiler argv (no spawn) for the request; the same vector
/// invoke_backend spawns. Exposed for testing.
std::vector<std::string> build_cxx_argv(const CxxInvokeRequest& req,
                                        const ResolvedToolchain& rt);

/// Run the backend compiler. Resolves the toolchain, builds the argv,
/// spawns the subprocess through the platform-abstracted helper, and
/// returns the merged result. This is the one entry point the driver calls.
CxxInvokeResult invoke_backend(const CxxInvokeRequest& req);

/// The compiler's path and the version banner it prints, which identify it in an incremental build's keys (an
/// upgraded compiler at the same path prints a different banner).
std::string compiler_identity(const ResolvedToolchain& rt);

/// Result of an archiver invocation, mirroring CxxInvokeResult's shape.
struct ArchiveResult {
    bool ok = false;
    int exit_code = 0;
    std::string combined_output;
    std::string error_message;  // populated on a pre-spawn failure (archiver not found)
};

/// Produces a real static archive at `output` from `object_files` via the
/// platform archiver (`ar` on POSIX/macOS, `llvm-ar` on the LLVM-mingw
/// Windows toolchain, `lib.exe` when `compiler_type == MSVC` --
/// project-layout.md's toolchain set), reusing the same one platform-
/// abstracted spawn helper invoke_backend uses (project-layout.md §4's
/// portability rule -- this is not a second spawn implementation).
/// `compiler_type` defaults to `Unknown`, which preserves the pre-MSVC
/// behavior (`ar`/`llvm-ar` by `_WIN32`, never `lib.exe`) for callers that
/// don't yet thread a resolved toolchain through -- only an explicit `MSVC`
/// selects `lib.exe`.
/// `ar_override`, when non-empty, is used verbatim as the archiver
/// executable (the `--ar` CLI flag, cli.md), bypassing PATH search
/// entirely -- needed on hosts where the archiver isn't on `PATH` at all
/// (e.g. a cross-compiling LLVM-mingw toolchain named
/// `<triple>-llvm-ar.exe`, installed next to `--cxx` rather than as a bare
/// `llvm-ar` on PATH). Empty (the default) falls back to the PATH-search
/// autodetection described above.
/// Used by `--emit library` (docs/04-compiler-internals/library-bundles.md
/// §5.1) to produce a genuine `.a`/`.lib` for a bundle's `lib/` tree,
/// independent of EmitKind::Static's own (undifferentiated, non-archiving)
/// link-style invocation.
ArchiveResult create_static_archive(const std::vector<std::string>& object_files,
                                     const std::string& output, bool verbose,
                                     CompilerType compiler_type = CompilerType::Unknown,
                                     const std::string& ar_override = "");

}  // namespace natpy::backend

