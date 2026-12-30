#pragma once

#include <optional>
#include <set>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace natpy::cli {

/// One file group (docs/04-compiler-internals/project-config.md, "File groups"): build settings that replace the
/// build's own for every source file the globs select -- an emitted module's `.py` or an extra native source. The
/// command line spells a group as `--file-group <glob>` (which opens it), followed by the `--group-*` options that
/// apply to the group opened last.
struct FileGroup {
  std::vector<std::string> globs;       // --file-group <glob>, then --group-glob <glob>; relative ones resolve
                                        // against the working directory. Never empty.
  std::string optimize;                 // --group-optimize 0|1|2|3|s|z ("" = the build's -O)
  std::optional<bool> lto;              // --group-lto / --group-no-lto (nullopt = the build's -flto)
  std::vector<std::string> flags;       // --group-flag <flag> / --group-flags <flags>: added to every language's
                                        // compile flags after the build's own
  bool replace_flags = false;           // --group-replace-flags: the build's --ccflags/--cxxflags/--cflags/
                                        // --objcflags do not apply to these files (defines, the memory model's
                                        // flags and the sanitizer flag always do)
  bool operator==(const FileGroup&) const = default;
};

/// One `--lib-flavor [<lib>=]<id>` override (library-bundles.md §4a): the flavor to pick for the searched bundle
/// named `lib`; an empty `lib` applies to every searched bundle that has no override of its own.
struct LibFlavor {
  std::string lib;
  std::string flavor;
  bool operator==(const LibFlavor&) const = default;
};

/// Parsed command-line arguments.
///
/// `parse_args` and `to_argv` round-trip: `parse_args(to_argv(a)).args == a` for every `a` whose `given` names
/// each option it sets. That is how project mode hands a fully merged recipe to a child `natpy` through a
/// response file (docs/04-compiler-internals/project-config.md).
struct ParsedArgs {
  // Output and mode.
  bool check = false;                            // --check
  bool compile_only = false;                     // -c / --compile-only (also set when --emit cpp)
  std::string error_format = "human";            // --error-format human|json|msvc
  std::string color = "auto";                    // --color auto|off|on
  std::string main_module;                       // --main
  std::string entry_name;                        // --entry-name <name>: the C symbol of the bootstrap's entry
                                                  // function (empty = `main`); binary emits only
  std::string output;                            // -o / --output
  std::string out_dir;                           // --out-dir (default: "natpy-out" relative to cwd)
  std::string emit = "binary";                   // --emit binary|static|shared|library|cpp|wheel|umbrella-wheel
                                                  // (wheel and umbrella-wheel are project-mode only)
  // Visual Studio project instead of a build (docs/04-compiler-internals/visual-studio.md).
  std::string emit_vcxproj;                      // --emit-vcxproj <dir> (empty = build as usual)
  std::string vs_project_name;                   // --vs-project-name <name> (empty = --lib-name, --main or "natpy")
  std::string vs_version = "auto";               // --vs-version 2022|2026|auto (PlatformToolset v143|v145)
  std::string vs_platform;                       // --vs-platform <name> (empty = derived from --target)
  std::string vs_config_name;                    // --vs-config-name <name> (empty = "natpy")
  std::string vs_debug_dir;                      // --vs-debug-dir <dir>: debugger working directory
  std::string vs_debug_args;                     // --vs-debug-args <args>: debugger command arguments
  std::vector<std::string> vs_debug_env;         // --vs-debug-env NAME=VALUE (repeatable)
  std::string vs_game_config;                    // --vs-game-config <MicrosoftGame.config>
  std::string vs_gdk_edition;                    // --vs-gdk-edition <edition> (XdkEditionTarget; empty = latest)
  std::string vs_regen;                          // --vs-regen <rsp>: the command that regenerates this configuration
                                                  // (set by project mode; empty = this invocation)
  std::string vs_backend;                        // --vs-backend gc|no_gc: project mode regenerates one backend
  int jobs = -1;                                 // -j/--jobs (default -1 = hardware concurrency)
  std::string cache_dir;                         // --cache-dir <dir> (empty = ".natpy-cache" resolved by driver)
  std::string compile_cache;                     // --compile-cache <dir> (empty = $NATPY_COMPILE_CACHE, else none)
  int unity_build = 0;                           // --unity-build <n> (0/1 = one translation unit per module)
  bool clean = false;                            // --clean
  bool no_incremental = false;                   // --no-incremental
  std::vector<std::string> source_paths;         // -I / --source-path (repeatable)
  std::vector<std::string> lib_paths;            // --lib <bundle.natpylib> (repeatable, library-bundles.md)
  std::string target;                            // --target <label> (platform-triple slot label; empty = host triple)
  std::string linkage = "static";                // --linkage static|shared (shared-libraries.md; --emit shared implies shared)
  bool embed_source = false;                     // --embed-source (--emit library only, library-bundles.md §5.5)
  bool no_deploy = false;                        // --no-deploy (shared linkage: leave the libraries' run-time files)
  std::string lib_name;                          // --lib-name <name> (--emit library: the bundle's name)
  std::string lib_version = "0.0.0";             // --lib-version <v> (--emit library); the literal `git` asks for
                                                  // the version of the git work tree (resolved after parsing)
  std::string require_tag;                       // --require-tag <tag>: the library's version must be that release
                                                  // (CLI only; never empty when given)
  std::string lib_distribution;                  // --lib-distribution <dist> (--emit library: manifest `distribution`)
  std::string lib_bundle_id;                     // --lib-bundle-id <id> (an Apple embedded shared library's framework)
  std::string stdlib_flavor;                     // --stdlib-flavor <id> (empty = derived from the build flags)
  std::vector<std::string> native_archives;      // --native-archive <file>: the original spelling of --link-input.
                                                  // Kept as its own list so the driver can treat both alike
                                                  // (native_archives first, then link_inputs).
  bool bundle_merge = false;                     // --bundle-merge (distinct mode, library-bundles.md §5.4a)
  bool check_lock = false;                       // --check-lock (distinct mode: is the uv.lock consistent?)
  std::string lock;                              // --lock <uv.lock> (with --check-lock; empty = discover)
  std::vector<std::string> inputs;               // positional args: files/dirs/module names (or, under
                                                  // --bundle-merge, the input bundle directories)
   bool verbose = false;                          // -v / --verbose
    bool show_version = false;                     // --version
    bool show_help = false;                        // -h / --help

  // Backend (S7) options.
  std::string cxx;                               // --cxx <path> (empty = autodetect per platform)
  std::string ar;                                // --ar <path> (empty = autodetect: PATH search / next to --cxx)
  std::vector<std::string> cxxflags;             // --cxxflags <flags> (split on whitespace) / --cxxflag <flag> (one
                                                  // argument, never split); repeatable
  std::vector<std::string> ldflags;              // --ldflags <flags> / --ldflag <flag>, same split rule
  std::string optimize = "0";                    // -O 0|1|2|3|s|z
  bool debug = false;                            // -g (-g0 clears it)
  std::vector<std::string> sanitizers;           // -fsanitize=<list>, canonical sorted (address|thread|undefined)
  bool flto = false;                             // -flto (forwarded as -flto=thin to clang, -flto to gcc); -fno-lto clears it
  std::string lto_cache;                         // --lto-cache <dir> (empty = "<cache-dir>/lto" resolved by driver)
  bool no_lto_cache = false;                     // --no-lto-cache (never pass the host-spelled LTO-cache link flag,
                                                  // which a cross target's linker does not understand)
  bool store_effect_pins = true;                 // -f[no-]store-effect-pins (store-effects.md; off is UNSAFE)
  bool native_numbers = false;                   // -f[no-]native-numbers (primitives.md §5)
  bool no_gc = false;                            // --no-gc (intrusive refcounting)
  bool no_stdlib = false;                        // --no-stdlib (omit the implicit stdlib source root)
  bool rebuild_pch = false;                      // --rebuild-pch (force PCH regeneration)
  bool no_pch = false;                           // --no-pch (skip PCH entirely; needed for ccache+MSVC, which can't cache /Yc-/Yu objects)
  std::string ast_bridge = "native";             // --ast-bridge native|python (S1 parser backend)
  bool no_line_directives = false;               // --no-line-directives (disable #line emission in .cpp)
  bool refcount_opt = true;                      // -f[no-]refcount-opt (ownership/borrow analysis; on by default)
  bool noexcept_inference = true;                // -f[no-]noexcept-inference (S5.7; on by default)
  bool forward_decl_imports = true;              // -f[no-]forward-decl-imports (header_deps.h; on by default)
  bool rtti = false;                             // -f[no-]rtti, when given (see `given`); unset = the runtime default
  std::string windows_toolchain = "mingw";       // --windows-toolchain mingw|msvc|clang-cl (_WIN32-only; ignored elsewhere)
  bool no_section_gc = false;                    // --no-section-gc (no per-function sections and no dead-section
                                                  // removal at -O1 and above; for a linker the host's does not match)
  std::vector<FileGroup> file_groups;            // --file-group and the --group-* options, in order; a file in
                                                  // several groups takes each in turn (a later one wins per setting)

  // Native sources and C/C++ build inputs (docs/04-compiler-internals/project-config.md). `defines`,
  // `include_dirs`, `ccflags` and the per-language flag lists apply to the emitted C++, to the extra sources and
  // to the PCH.
  std::vector<std::string> defines;              // -D NAME[=V] / -DNAME[=V] / --define: "NAME" or "NAME=VALUE" in
                                                  // first-seen order; a later same-name entry replaces the value in place
  std::vector<std::string> include_dirs;         // --include-dir <dir> (C/C++ include path after natpy's own)
  std::string cc;                                // --cc <path> (C compiler for .c and .m extra sources; empty = the
                                                  // --cxx driver with -x c / -x objective-c)
  std::vector<std::string> ccflags;              // --ccflags / --ccflag: every C, C++, Objective-C and
                                                  // Objective-C++ compile, the PCH and the link
  std::vector<std::string> cflags;               // --cflags / --cflag: C and Objective-C (.m) compiles
  std::vector<std::string> objcflags;            // --objcflags / --objcflag: Objective-C and Objective-C++ (.m, .mm)
  std::vector<std::string> extra_sources;        // --extra-source <file> (.c .cpp .cc .cxx .c++ .m .mm)
  std::vector<std::string> link_inputs;          // --link-input <file>: binary/shared = passed to the link; library =
                                                  // .a/.lib copied into the slot, .o/.obj into the bundle archive
  std::vector<std::string> runtime_files;        // --runtime-file <file>: deployed beside the output; a shared
                                                  // library bundle ships it in its slot's `runtime`
  std::vector<std::string> export_ldflags;       // --export-ldflags / --export-ldflag: library only, stored unexpanded
                                                  // as the manifest's `targets[].ldflags`
  std::vector<std::string> export_ccflags;       // --export-ccflags / --export-ccflag: library only, stored unexpanded
                                                  // as `targets[].ccflags`; consumers compile with them
  std::vector<std::string> export_defines;       // --export-define NAME[=V]: library only, first-seen order, a later
                                                  // same-name entry replaces the value in place (`targets[].defines`)
  std::vector<std::string> export_include_dirs;  // --export-include-dir: library only, stored unexpanded
                                                  // (`targets[].include_dirs`)
  bool strict_exports = false;                   // --strict-exports: an absolute path in an exported setting is an error

  // Library-bundle search (docs/04-compiler-internals/library-bundles.md §5.2).
  std::vector<std::string> lib_search;           // --lib-search <dir> (repeatable; each holds *.natpylib directories)
  std::string venv;                              // --venv <dir> (= --lib-search <dir>/lib/natpy/bundles/<target>)
  std::vector<LibFlavor> lib_flavors;            // --lib-flavor [<lib>=]<id> (repeatable; a later same-lib entry wins)

  // Project mode (docs/04-compiler-internals/project-config.md); all unset in a classic invocation.
  std::string project;                           // --project <pyproject.toml | directory containing one>
  std::string variant;                           // --variant <name>
  bool list_variants = false;                    // --list-variants
  bool list_docs = false;                        // --list-docs (distinct mode: the installed docs and assets)
  bool list_docs_json = false;                   // --list-docs-json (the same, as JSON)
  bool host_flags = false;                       // --host-flags (distinct mode: what a C++ host of the bundles needs)
  bool host_flags_json = false;                  // --host-flags-json (the same, as JSON)

  /// The options that appeared on the command line (response files included), each spelled as the ParsedArgs
  /// field it sets: "optimize" for -O, "flto" for -flto and -fno-lto, "debug" for -g and -g0, "lto_cache" for
  /// --lto-cache, "sanitizers" for -fsanitize=, "defines" for -D, "source_paths" for -I, "output" for -o,
  /// "no_gc" for --no-gc, "lib_flavors" for --lib-flavor, "variant" for --variant, ... A flag that sets two
  /// fields records both (-c records "compile_only" and "emit"; --emit cpp records "emit" and "compile_only").
  /// --help and --version are not recorded. Project mode uses this set to tell a CLI override from a field
  /// that merely holds its default, and `to_argv` renders every option named here even when its value equals
  /// the default.
  std::set<std::string> given;

  bool operator==(const ParsedArgs&) const = default;
};

/// Result of argument parsing.
struct ArgsResult {
  ParsedArgs args;
  bool ok = true;
  std::string error_message;  // populated when a flag is malformed/unknown
  int exit_code = 0;          // 0 for success/help/version, 2 for usage error
};

/// Whether `name` can be the C symbol of the program's entry function (`--entry-name`, the `entry-name` project
/// key): a C identifier that is not a C++20 keyword, is not reserved for the implementation (`__*`, `_` followed by
/// an uppercase letter), is not another platform's entry point (wmain, WinMain, wWinMain, DllMain, _tmain) and is
/// not a `__natpy` name. On false and a non-null `why`, `*why` completes the sentence "'<name>' ...".
bool is_valid_entry_name(std::string_view name, std::string* why = nullptr);

/// True for a CFBundleIdentifier: reverse-DNS segments of letters, digits and hyphens (Apple's rule), as
/// `--lib-bundle-id` takes.
bool is_bundle_id(std::string_view value);

/// True for a target whose shared library holds everything it needs, the stdlib included: an Android app loads each of
/// its libraries by name and in its own namespace (shared-libraries.md §3f).
inline bool self_contained_shared_library(std::string_view target) { return target.starts_with("android"); }

/// A preprocessor macro name: [A-Za-z_][A-Za-z0-9_]*.
inline bool is_macro_name(std::string_view name) {
  if (name.empty()) return false;
  for (size_t i = 0; i < name.size(); ++i) {
    const char c = name[i];
    const bool letter = (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || c == '_';
    const bool digit = c >= '0' && c <= '9';
    if (!letter && !(digit && i > 0)) return false;
  }
  return true;
}

/// The NAME of a "NAME" / "NAME=VALUE" definition.
inline std::string_view define_name(std::string_view definition) { return definition.substr(0, definition.find('=')); }

/// Adds "NAME" or "NAME=VALUE" to `defines`; a definition of a name already present replaces that entry in place, so
/// the list keeps first-seen order and the last value wins. False, with `defines` untouched, when NAME is not a macro
/// name. The one rule of `-D`, `--export-define` and the exported defines a consumer merges.
inline bool add_define(std::vector<std::string>& defines, const std::string& definition) {
  if (!is_macro_name(define_name(definition))) return false;
  for (std::string& existing : defines) {
    if (define_name(existing) == define_name(definition)) {
      existing = definition;
      return true;
    }
  }
  defines.push_back(definition);
  return true;
}

/// Parse command-line arguments.
/// Returns an ArgsResult with ok=true and exit_code=0 on success,
/// or ok=false and exit_code=2 for usage errors.
ArgsResult parse_args(int argc, char** argv);

/// Render `args` as the argument list (argv[0] excluded) that `parse_args` turns back into `args`: every option
/// whose field differs from its default plus every option named in `args.given`, in a fixed order, then the
/// positional `inputs`. Options that take a list are rendered once per element in their singular spelling
/// (--cxxflag, --ldflag, --ccflag, ... never the whitespace-splitting plural ones), and no token is an `@file`
/// reference. Used by project mode to write a child's response file.
std::vector<std::string> to_argv(const ParsedArgs& args);

/// Format `tokens` (as returned by `to_argv`) as response-file text, one token per line: a token with no
/// whitespace and no quote character is written bare, any other token in "..." or '...' (a token holding both
/// quote kinds is split into adjacent segments of each kind), and every token that starts with '@' is quoted so
/// it is never mistaken for a nested response file. `parse_args` reads the result back to the same tokens.
std::string format_response_file(const std::vector<std::string>& tokens);

/// Return a short multi-line usage string.
/// Lists at least: -c/--compile-only, --check, -I <dir>, -o/--output <path>,
/// --main <module>, --error-format <human|json>, -h/--help, --version.
std::string usage_text();

}  // namespace natpy::cli
