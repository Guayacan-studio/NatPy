// vs_project.h -- `--emit-vcxproj` (docs/04-compiler-internals/visual-studio.md): what S7 would have run, as one
// configuration of a Visual Studio project.
#pragma once

#include <map>
#include <string>
#include <vector>

#include "../backend/cxx_invoke.h"
#include "../backend/vcxproj.h"
#include "../cli/config.h"
#include "../diagnostics/diagnostic.h"
#include "../discovery/module_map.h"

namespace natpy::driver {

// The requests S7 would have spawned cl.exe with.
struct VsProjectInputs {
    const cli::Config& config;
    const std::string& executable_path;
    const std::string& out_dir;
    backend::EmitKind emit_kind;
    const backend::CxxInvokeRequest& base;                   // the build's C++ compile settings
    const std::vector<backend::CxxInvokeRequest>& compiles;  // one per translation unit
    const backend::CxxInvokeRequest& link;                   // its source_files begin with the objects compiled
    const std::string& pch_header_path;
    const std::vector<std::string>& emitted_modules;
    const std::map<std::string, discovery::ModuleEntry>& modules;
};

// `path` absolute and normalized, or empty: MSBuild resolves a relative path against the project's directory, not natpy's
// working directory.
std::string absolute_string(const std::string& path);

// The `#line` directives that return to the generated file after a function body name it by `relative`
// (resolve_line_directive_resets); a Visual Studio build needs the absolute path its debugger can open.
std::string absolute_line_resets(const std::string& text, const std::string& relative, const std::string& absolute);

// --vs-project-name, else the library's name, the entry module's last component, or "natpy".
std::string vs_project_name(const cli::Config& config);

// The configuration `inputs` describe, except how natpy is run again (vs_regeneration_arguments). Notes and warnings go
// to `diagnostics`.
backend::vs::Configuration vs_configuration(const VsProjectInputs& inputs, diagnostics::DiagnosticSink& diagnostics);

// The arguments that rerun a classic invocation before each MSBuild build (visual-studio.md §6). MSBuild lists
// diagnostics in its canonical form only, and its output window shows plain text.
std::vector<std::string> vs_regeneration_arguments(const std::vector<std::string>& invocation);

// Records this build as one configuration of the project in --emit-vcxproj's directory and renders the project files from
// every configuration recorded there (visual-studio.md §4). Returns why it failed, or empty.
std::string write_visual_studio_project(const VsProjectInputs& inputs, diagnostics::DiagnosticSink& diagnostics,
                                        std::string& project_path);

}  // namespace natpy::driver
