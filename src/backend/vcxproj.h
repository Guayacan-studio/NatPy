#pragma once

#include <optional>
#include <string>
#include <vector>

#include "cxx_invoke.h"

// The Visual Studio project natpy writes instead of building (`--emit-vcxproj`,
// docs/04-compiler-internals/visual-studio.md). The driver hands over the very requests it would have spawned
// cl.exe with; `classify_compile` / `classify_link` turn their flags into MSBuild properties, so the project
// compiles exactly what the classic MSVC build compiles.
namespace natpy::backend::vs {

/// One `ClCompile` metadata set, derived from the flags of an MSVC compile request.
struct ClSettings {
    std::string optimize = "0";               // natpy -O level
    bool debug = false;
    bool flto = false;
    bool section_gc = false;
    bool asan = false;
    bool c_language = false;
    bool rtti = false;                        // C++ RTTI (/GR); off for emitted code (runtime-type-info.md §8)
    std::string pch_header;                   // the PCH it uses and force-includes; empty = none
    std::vector<std::string> include_dirs;
    std::vector<std::string> defines;
    std::vector<std::string> disabled_warnings;
    std::string enhanced_instruction_set;     // MSBuild's EnableEnhancedInstructionSet value; empty = none
    std::vector<std::string> options;         // every flag without a property, in order

    bool operator==(const ClSettings&) const = default;
};

/// Link (or Lib) settings, derived from the flags of an MSVC link request.
struct LinkSettings {
    bool debug = false;
    bool flto = false;
    bool opt_ref = false;
    bool opt_icf = false;
    std::vector<std::string> dependencies;    // archives, import libraries and objects natpy does not compile
    std::vector<std::string> library_dirs;
    std::vector<std::string> ignored_libraries;
    bool ignore_all_default_libraries = false;
    std::string subsystem;                    // MSBuild's SubSystem value; empty = the linker's default
    std::string entry;
    std::vector<std::string> options;

    bool operator==(const LinkSettings&) const = default;
};

/// One translation unit: a source and the object it compiles to (relative to the configuration's IntDir).
struct Unit {
    std::string source;
    std::string object;
    ClSettings cl;
    bool pch_create = false;

    bool operator==(const Unit&) const = default;
};

/// Everything one configuration of the project needs, serialized to `<dir>/natpy/<name>.json` so the project
/// file can be rendered again from every configuration generated into the same directory.
struct Configuration {
    std::string name;
    std::string platform = "x64";
    std::string toolset = "v143";
    std::string configuration_type = "Application";    // Application | DynamicLibrary | StaticLibrary
    std::string output;                                 // absolute path of the artifact
    std::string int_dir;                                // absolute, with a trailing separator
    std::string generated_root;                         // the emitted C++ tree (filters are relative to it)
    std::string pch_header;                             // empty = no precompiled header
    ClSettings base;
    std::vector<Unit> units;
    LinkSettings link;
    std::vector<std::string> headers;                   // the emitted headers
    std::vector<std::pair<std::string, std::string>> python_sources;   // absolute path, filter-relative path
    std::string debug_dir;
    std::string debug_args;
    std::vector<std::string> debug_env;                 // NAME=VALUE
    std::vector<std::string> include_path;              // prepended to $(IncludePath)
    std::vector<std::string> library_path;              // prepended to $(LibraryPath)
    std::vector<std::string> executable_path;           // prepended to $(ExecutablePath)
    std::string game_config;
    std::string gdk_edition;
    std::vector<std::string> regen_argv;                // natpy's own argv (natpy executable first)
    std::string regen_dir;                              // its working directory

    bool operator==(const Configuration&) const = default;
};

/// The PlatformToolset of a `--windows-toolchain clang-cl` project: Visual Studio's clang-cl, lld-link and llvm-lib.
inline constexpr const char* kClangClToolset = "ClangCL";

/// The ClCompile settings of an MSVC compile request (an object compile or the PCH compile). With `clang_cl` the
/// request's own flags are those of a clang-cl variant, spelled for Clang's GNU-style driver: each one without a
/// property reaches clang-cl through `/clang:`, and LTO is Clang's (`-flto=thin`), which the ClangCL toolset has no
/// property for.
ClSettings classify_compile(const CxxInvokeRequest& req, bool clang_cl = false);

/// The Link settings of an MSVC link request. `compiled` are the objects of the translation units the project
/// compiles itself (left out of the dependencies). With `clang_cl` the GNU-style link flags of a clang-cl variant
/// (`-Wl,`/`-Xlinker`, `-L`, `-l`) are read as the lld-link options they stand for, and the driver-only ones dropped.
LinkSettings classify_link(const CxxInvokeRequest& req, const std::vector<std::string>& compiled,
                           bool clang_cl = false);

/// MSBuild platform for a natpy `--target` label: the GDK's own platforms for the GDK targets (the consoles' MSVC
/// templates and the clang-cl desktop GDK twin included), x64 otherwise.
std::string platform_for_target(const std::string& target);

/// PlatformToolset for `--vs-version` (2022 -> v143, 2026 -> v145); `auto` asks vswhere, where there is one, and falls
/// back to v143. `note` receives a sentence when the fallback was taken.
std::string toolset_for_version(const std::string& version, std::string& note, const ToolchainHost& host = this_host());

/// Whether the configuration compiles with Edit and Continue (/ZI) rather than a plain program database (/Zi).
bool edit_and_continue(const Configuration& config);

std::string to_json(const Configuration& config);
std::optional<Configuration> from_json(const std::string& text);

/// The project files for `configs` (sorted by name). `stamp` is filled with the content stamp the project
/// carries and that the regeneration step compares (visual-studio.md §6).
std::string render_vcxproj(const std::string& name, const std::vector<Configuration>& configs, std::string& stamp);
std::string render_filters(const std::vector<Configuration>& configs);
std::string render_solution(const std::string& name, const std::vector<Configuration>& configs);

/// Records `config` in `<dir>/natpy/` and renders `<dir>/<name>.vcxproj`, `.vcxproj.filters` and `.sln` from
/// every configuration recorded there. Content-compared writes only. Returns an error message, or empty.
std::string write_project(const std::string& dir, const std::string& name, const Configuration& config);

/// Renders the project files of `dir` again from the configurations recorded in it, dropping the recorded
/// configurations not named in `keep` (when `keep` is non-empty).
std::string render_project_dir(const std::string& dir, const std::string& name, const std::vector<std::string>& keep);

}  // namespace natpy::backend::vs
