#pragma once

#include <optional>
#include <string>
#include <vector>

#include "../backend/cxx_invoke.h"
#include "args.h"

namespace natpy::cli {

/// Configuration that drives the compiler run.
/// Mirrors the fields of ParsedArgs that matter for compilation.
struct Config {
  // Output and mode.
  bool check_only = false;
  bool compile_only = false;          // set when --emit cpp OR -c/--compile-only
  std::string error_format = "human";
  std::string main_module;
  std::string entry_name;             // --entry-name (empty = `main`)
  std::string output;
  std::string out_dir;
  std::string emit = "binary";         // --emit binary|static|shared|library|cpp|wheel|umbrella-wheel
  std::string emit_vcxproj;           // --emit-vcxproj <dir> (visual-studio.md)
  std::string vs_project_name;
  std::string vs_version = "auto";
  std::string vs_platform;
  std::string vs_config_name;
  std::string vs_debug_dir;
  std::string vs_debug_args;
  std::vector<std::string> vs_debug_env;
  std::string vs_game_config;
  std::string vs_gdk_edition;
  std::string vs_regen;
  std::vector<std::string> build_options;  // `invocation` without the options that change no artifact (incremental key)
  std::vector<std::string> invocation;  // this run's options and inputs (cli::to_argv), the default regeneration
  int jobs = -1;                       // -j/--jobs (-1 = hardware concurrency, by driver)
  std::string cache_dir;              // --cache-dir (empty = ".natpy-cache" resolved by driver)
  std::string compile_cache;          // --compile-cache, else $NATPY_COMPILE_CACHE (empty = no shared compile cache)
  int unity_build = 0;                // --unity-build (0/1 = one translation unit per emitted module)
  bool clean = false;                 // --clean
  bool no_incremental = false;        // --no-incremental
  std::vector<std::string> source_paths;
  std::vector<std::string> inputs;
  std::vector<std::string> lib_paths;  // --lib <bundle.natpylib> (library-bundles.md)
  std::string target;                  // --target <label> (platform-triple slot label; empty = host triple)
  std::string linkage = "static";      // --linkage static|shared; --emit shared implies shared (shared-libraries.md)
  bool no_deploy = false;              // --no-deploy
  bool embed_source = false;           // --embed-source (--emit library only, library-bundles.md §5.5)
  std::string lib_name;                // --lib-name (--emit library)
  std::string lib_version = "0.0.0";   // --lib-version (--emit library; "git" is resolved by main.cpp / project mode)
  std::string require_tag;             // --require-tag (empty = no release gate)
  std::string lib_distribution;        // --lib-distribution (--emit library: manifest `distribution`)
  std::string lib_bundle_id;           // --lib-bundle-id
  std::string stdlib_flavor;           // --stdlib-flavor (empty = derived from the build flags)
  std::vector<std::string> native_archives;  // --native-archive: the original spelling of --link-input
  bool bundle_merge = false;           // --bundle-merge (distinct mode, library-bundles.md §5.4a)
  bool host_flags = false;             // --host-flags (distinct mode, shared-libraries.md §3d)
  bool host_flags_json = false;        // --host-flags-json

  // Backend (S7).
  std::string cxx;                    // --cxx (empty = autodetect per platform, by backend)
  std::string ar;                     // --ar (empty = autodetect: PATH search / next to --cxx)
  std::vector<std::string> cxxflags;  // --cxxflags
  std::vector<std::string> ldflags;  // --ldflags
  std::string optimize = "0";        // -O
  bool debug = false;                 // -g
  std::vector<std::string> sanitizers;  // -fsanitize=<list>, sorted; folded into cxxflags by build_config
  bool flto = false;                  // -flto (clang: -flto=thin, gcc: -flto)
  std::string lto_cache;              // --lto-cache (empty = "<cache-dir>/lto" resolved by driver)
  bool no_lto_cache = false;          // --no-lto-cache (never pass the host-spelled LTO-cache link flag)
  bool no_gc = false;                 // --no-gc (intrusive refcounting)
  bool no_stdlib = false;             // --no-stdlib (omit the implicit stdlib source root)
  bool rebuild_pch = false;           // --rebuild-pch (force PCH regeneration)
  bool no_pch = false;                // --no-pch (skip PCH entirely; needed for ccache+MSVC, which can't cache /Yc-/Yu objects)
  std::string ast_bridge = "native";  // --ast-bridge native|python (S1 parser backend)
  bool verbose = false;               // -v / --verbose
  bool no_line_directives = false;    // --no-line-directives (disable #line emission in .cpp)
  bool refcount_opt = true;           // -f[no-]refcount-opt (ownership/borrow analysis; refcount-elision.md)
  bool store_effect_pins = true;      // -f[no-]store-effect-pins (store-effects.md; off reintroduces the use-after-free of store-effects.md §1)
  bool native_numbers = false;        // -f[no-]native-numbers (primitives.md §5): this build's modules only
  bool noexcept_inference = true;     // -f[no-]noexcept-inference (noexcept-inference.md)
  bool forward_decl_imports = true;   // -f[no-]forward-decl-imports (header_deps.h)
  std::optional<bool> rtti;           // -f[no-]rtti; unset = the C++ runtime's default (runtime-type-info.md §8)
  std::string windows_toolchain = "mingw";  // --windows-toolchain mingw|msvc|clang-cl (_WIN32-only; ignored elsewhere)
  bool no_section_gc = false;         // --no-section-gc
  std::vector<FileGroup> file_groups; // --file-group and the --group-* options (same meaning as in ParsedArgs)

  // Native sources and C/C++ build inputs (same meaning as in ParsedArgs).
  std::vector<std::string> defines;         // "NAME" or "NAME=VALUE", one -D each, in order
  std::vector<std::string> include_dirs;    // --include-dir
  std::string cc;                           // --cc
  std::vector<std::string> ccflags;         // --ccflags: every language
  std::vector<std::string> cflags;          // --cflags: C and Objective-C
  std::vector<std::string> objcflags;       // --objcflags: Objective-C and Objective-C++
  std::vector<std::string> extra_sources;   // --extra-source
  std::vector<std::string> link_inputs;     // --link-input (native_archives are the same kind of input)
  std::vector<std::string> runtime_files;   // --runtime-file
  std::vector<std::string> export_ldflags;  // --export-ldflags: stored unexpanded as `targets[].ldflags`
  std::vector<std::string> export_ccflags;  // --export-ccflags: stored unexpanded as `targets[].ccflags`
  std::vector<std::string> export_defines;  // --export-define: "NAME" / "NAME=V", `targets[].defines`
  std::vector<std::string> export_include_dirs;  // --export-include-dir: `targets[].include_dirs`
  bool strict_exports = false;              // --strict-exports

  // Library-bundle search.
  std::vector<std::string> lib_search;      // --lib-search
  std::string venv;                         // --venv
  std::vector<LibFlavor> lib_flavors;       // --lib-flavor [<lib>=]<id>

  // Project mode (docs/04-compiler-internals/project-config.md).
  std::string project;                      // --project
  std::string variant;                      // --variant
  bool list_variants = false;               // --list-variants

  std::string version;                // Build-time natpy version (e.g. `git describe --tags`, dirty-suffixed)
};

/// The build-time natpy version string (`git describe --tags`, `-dirty`-suffixed; "unknown" without git).
/// Available without a Config so `--version` can answer before any option is interpreted.
std::string compiler_version();

/// Build a Config from parsed arguments: copies every field, folds the sanitizer selection into the compiler
/// and linker flags (spelled for the toolchain of `host`) and stamps `version`. A project's pyproject.toml is not read
/// here -- project mode resolves a variant into a ParsedArgs of its own first (src/project/pyproject.h).
Config build_config(const ParsedArgs& args, backend::HostPlatform host = backend::kHostPlatform);

}  // namespace natpy::cli
