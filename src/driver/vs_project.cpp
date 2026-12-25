// vs_project.cpp -- see vs_project.h.
#include "vs_project.h"

#include <algorithm>
#include <cctype>
#include <filesystem>
#include <sstream>

#include "../cli/args.h"
#include "../codegen/type_mapping.h"
#include "atomic_file.h"

namespace natpy::driver {

using diagnostics::DiagnosticSink;
using diagnostics::Severity;
using diagnostics::Stage;

namespace fs = std::filesystem;
namespace vs = natpy::backend::vs;

namespace {

std::vector<std::string> absolute_strings(const std::vector<std::string>& paths) {
    std::vector<std::string> out;
    for (const std::string& path : paths) out.push_back(absolute_string(path));
    return out;
}

// The object of a translation unit inside the project's IntDir: its path below out_dir, as natpy names it, with
// cl.exe's extension; two modules named `__init__` in different packages never share one.
std::string object_in_int_dir(const std::string& object, const std::string& out_dir) {
    return fs::path(object).lexically_relative(out_dir).replace_extension(".obj").string();
}

// What the configuration builds, and where.
void set_output(vs::Configuration& c, const VsProjectInputs& in) {
    const cli::Config& config = in.config;
    if (in.emit_kind == backend::EmitKind::Static) {
        // A library variant compiles and archives its modules; the bundle itself is natpy's own build's to make.
        c.configuration_type = "StaticLibrary";
        const std::string output = absolute_string(config.output);
        const std::string dir = output.empty() ? c.int_dir : output;
        c.output = config.emit == "static" && !output.empty()
                       ? output
                       : (fs::path(dir) / (vs_project_name(config) + ".lib")).lexically_normal().string();
        return;
    }
    const bool dll = in.emit_kind == backend::EmitKind::Shared;
    c.configuration_type = dll ? "DynamicLibrary" : "Application";
    c.output = absolute_string(in.link.output);
    // cl.exe's /Fe adds the extension a name lacks (an `-o` for a console target has none); MSBuild needs it spelled.
    if (fs::path(c.output).extension().empty()) c.output += dll ? ".dll" : ".exe";
}

// The environment of the debugged program, whose compiler and linker search paths become MSBuild's own; PATH serves both
// the tools and the program being debugged.
void set_environment(vs::Configuration& c, const std::vector<std::string>& entries) {
    for (const std::string& entry : entries) {
        const std::size_t eq = std::min(entry.find('='), entry.size());
        std::string name = entry.substr(0, eq);
        std::transform(name.begin(), name.end(), name.begin(), [](unsigned char ch) { return std::toupper(ch); });
        std::vector<std::string>* search_path = name == "INCLUDE" ? &c.include_path
                                                : name == "LIB"   ? &c.library_path
                                                : name == "PATH"  ? &c.executable_path
                                                                  : nullptr;
        if (search_path != nullptr) {
            std::istringstream dirs(entry.substr(std::min(eq + 1, entry.size())));
            for (std::string dir; std::getline(dirs, dir, ';');) {
                if (!dir.empty()) search_path->push_back(dir);
            }
        }
        if (search_path == nullptr || name == "PATH") c.debug_env.push_back(entry);
    }
}

}  // namespace

std::string absolute_string(const std::string& path) {
    std::error_code ec;
    return path.empty() ? path : fs::absolute(fs::path(path), ec).lexically_normal().string();
}

std::string absolute_line_resets(const std::string& text, const std::string& relative, const std::string& absolute) {
    const auto quoted = [](const std::string& path) {
        return " \"" + codegen::escape_line_directive_path(path) + "\"";
    };
    const std::string from = quoted(relative);
    const std::string to = quoted(absolute_string(absolute));
    std::istringstream lines(text);
    std::string out;
    for (std::string line; std::getline(lines, line);) {
        if (line.starts_with("#line ") && line.ends_with(from)) line.replace(line.size() - from.size(), from.size(), to);
        out += line + "\n";
    }
    return out;
}

std::string vs_project_name(const cli::Config& config) {
    if (!config.vs_project_name.empty()) return config.vs_project_name;
    if (!config.lib_name.empty()) return config.lib_name;
    if (config.main_module.empty()) return "natpy";
    return config.main_module.substr(config.main_module.rfind('.') + 1);  // the whole name when it has no dot
}

vs::Configuration vs_configuration(const VsProjectInputs& in, DiagnosticSink& diagnostics) {
    const cli::Config& config = in.config;
    const std::string out_dir = absolute_string(in.out_dir);
    vs::Configuration c;
    c.name = config.vs_config_name.empty() ? "natpy" : config.vs_config_name;
    c.platform = config.vs_platform.empty() ? vs::platform_for_target(config.target) : config.vs_platform;
    // clang-cl projects build with the ClangCL toolset of whichever Visual Studio opens them; --vs-version still picks
    // the solution's format.
    const bool clang_cl = config.windows_toolchain == "clang-cl";
    std::string toolset_note;
    c.toolset = clang_cl ? vs::kClangClToolset : vs::toolset_for_version(config.vs_version, toolset_note);
    if (!toolset_note.empty()) diagnostics.emplace_back(Severity::Note, Stage::Backend, toolset_note);
    c.int_dir = (fs::path(out_dir) / "__msbuild__" / c.name).string() + "/";
    c.generated_root = out_dir;
    set_output(c, in);

    backend::CxxInvokeRequest base = in.base;
    base.emit_kind = backend::EmitKind::Object;
    base.include_dirs = absolute_strings(base.include_dirs);
    c.base = vs::classify_compile(base, clang_cl);
    c.pch_header = base.msvc_pch_header;
    if (!c.pch_header.empty()) {
        vs::Unit pch;
        pch.source = absolute_string(in.pch_header_path + ".cpp");
        pch.object = "natpy_pch.obj";
        pch.cl = c.base;
        pch.pch_create = true;
        c.units.push_back(std::move(pch));
    }
    std::vector<std::string> objects;
    for (backend::CxxInvokeRequest compile : in.compiles) {
        objects.push_back(compile.output);
        compile.include_dirs = absolute_strings(compile.include_dirs);
        vs::Unit unit;
        unit.source = absolute_string(compile.source_files.front());
        unit.object = object_in_int_dir(absolute_string(compile.output), out_dir);
        unit.cl = vs::classify_compile(compile, clang_cl);
        c.units.push_back(std::move(unit));
    }
    c.link = vs::classify_link(in.link, objects, clang_cl);
    // A bare library name (`kernel32.lib`) is searched for on the library path, a path names a file.
    for (std::string& dependency : c.link.dependencies) {
        if (dependency.find_first_of("/\\") != std::string::npos) dependency = absolute_string(dependency);
    }
    c.link.library_dirs = absolute_strings(c.link.library_dirs);

    for (const std::string& dotted_name : in.emitted_modules) {
        c.headers.push_back((fs::path(out_dir) / codegen::module_header_relpath(dotted_name)).string());
        const std::string source = in.modules.at(dotted_name).file_path;
        std::string shown = dotted_name;
        std::replace(shown.begin(), shown.end(), '.', '/');
        if (fs::path(source).filename() == "__init__.py") shown += "/__init__";
        c.python_sources.emplace_back(absolute_string(source), shown + ".py");
    }

    c.debug_dir = config.vs_debug_dir.empty() ? fs::current_path().string() : absolute_string(config.vs_debug_dir);
    c.debug_args = config.vs_debug_args;
    set_environment(c, config.vs_debug_env);
    c.game_config = absolute_string(config.vs_game_config);
    if (!c.game_config.empty() && !c.platform.starts_with("Gaming.")) {
        diagnostics.emplace_back(Severity::Warning, Stage::Backend,
                                 "--vs-game-config applies to the GDK's Gaming.* platforms, not '" + c.platform + "'");
    }
    if (c.game_config.empty() && c.platform.starts_with("Gaming.Xbox.") && in.emit_kind == backend::EmitKind::Binary) {
        diagnostics.emplace_back(Severity::Warning, Stage::Backend,
                                 "configuration '" + c.name + "' (" + c.platform +
                                     ") has no MicrosoftGame.config (--vs-game-config): it builds, but cannot deploy "
                                     "to a console");
    }
    c.gdk_edition = config.vs_gdk_edition;
    c.regen_dir = fs::current_path().string();
    return c;
}

std::vector<std::string> vs_regeneration_arguments(const std::vector<std::string>& invocation) {
    std::vector<std::string> arguments = {"--error-format", "msvc"};
    for (std::size_t i = 0; i < invocation.size(); ++i) {
        if (invocation[i] == "--error-format" || invocation[i] == "--color") {
            ++i;  // and its value
        } else {
            arguments.push_back(invocation[i]);
        }
    }
    return arguments;
}

std::string write_visual_studio_project(const VsProjectInputs& in, DiagnosticSink& diagnostics,
                                        std::string& project_path) {
    const cli::Config& config = in.config;
    const std::string dir = absolute_string(config.emit_vcxproj);
    const std::string name = vs_project_name(config);
    vs::Configuration c = vs_configuration(in, diagnostics);
    // Project mode names its own regeneration command; a classic run reruns itself.
    std::string regen = absolute_string(config.vs_regen);
    if (regen.empty()) {
        regen = (fs::path(dir) / "natpy" / (c.name + ".rsp")).string();
        if (!update_file(regen, cli::format_response_file(vs_regeneration_arguments(config.invocation)))) {
            return "cannot write the regeneration command '" + regen + "'";
        }
    }
    c.regen_argv = {absolute_string(in.executable_path), "@" + regen};
    project_path = (fs::path(dir) / (name + ".vcxproj")).string();
    return vs::write_project(dir, name, c);
}

}  // namespace natpy::driver
