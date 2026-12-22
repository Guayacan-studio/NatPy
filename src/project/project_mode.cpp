// project_mode.cpp -- see project_mode.h and docs/04-compiler-internals/project-config.md.
//
//   * select_project: which invocations are project-mode ones (project-config.md section 2).
//   * ProjectRun: everything `run` does. `--list-variants` (section 8); a variant build (section 6.2): the virtual
//     environment and its dependency checks (section 9), the build environment (section 5.4), one child natpy per
//     memory-model backend, the merge of a library's backends; and the wheels (wheel-distribution.md): the payload
//     wheel of a built library variant and the metadata-only umbrella wheel.

#include "project_mode.h"

#include <algorithm>
#include <cctype>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <functional>
#include <iostream>
#include <map>
#include <set>
#include <sstream>
#include <string>
#include <string_view>
#include <system_error>
#include <utility>
#include <vector>

#include "../backend/process.h"
#include "../backend/vcxproj.h"
#include "../cli/terminal.h"
#include "../codegen/writer.h"
#include "../diagnostics/diagnostic.h"
#include "../diagnostics/render.h"
#include "../driver/bundle_search.h"
#include "../driver/flavor.h"
#include "../driver/long_path.h"
#include "../driver/native_build.h"
#include "../frontend/json.h"
#include "../package/pep.h"
#include "../package/wheel.h"
#include "git_version.h"
#include "installed_docs.h"
#include "pyproject.h"
#include "recipe_file.h"

namespace natpy::project_mode {

namespace fs = std::filesystem;
namespace json = natpy::frontend::json;

using diagnostics::Severity;
using diagnostics::Stage;

namespace {

// The no_gc build of a shared variant: both backends' libraries may be deployed into one directory, so the no_gc one
// carries `_no_gc` before its extension, as natpy names it by default (shared-libraries.md §3b).
std::string no_gc_shared_output(const std::string& output) {
    const fs::path path(output);
    return (path.parent_path() / (path.stem().string() + "_no_gc" + path.extension().string())).string();
}

/// Variables set (or replaced) in the child processes of a variant: the imported `env-script`/`vcvars` environment,
/// then the `env` table.
using EnvList = std::vector<std::pair<std::string, std::string>>;

// ---------------------------------------------------------------------------------------------------------------
// Small helpers
// ---------------------------------------------------------------------------------------------------------------

std::string utf8(const fs::path& path) {
    const std::u8string text = path.u8string();
    return std::string(reinterpret_cast<const char*>(text.data()), text.size());
}

// The project model keeps paths in the spelling `fs::path::string()` gives; JSON documents and messages carry UTF-8.
std::string display(const std::string& path) { return utf8(fs::path(path)); }

bool dir_exists(const fs::path& path) {
    std::error_code ec;
    return fs::is_directory(driver::extended_path(path), ec);
}

bool file_exists(const fs::path& path) {
    std::error_code ec;
    return fs::is_regular_file(driver::extended_path(path), ec);
}

std::optional<std::string> read_file(const fs::path& path) {
    std::ifstream in(driver::extended_path(path), std::ios::binary);
    if (!in) return std::nullopt;
    std::ostringstream text;
    text << in.rdbuf();
    return in.bad() ? std::nullopt : std::optional<std::string>(text.str());
}

std::string join(const std::vector<std::string>& items, std::string_view separator) {
    std::string out;
    for (std::size_t i = 0; i < items.size(); ++i) {
        if (i != 0) out += separator;
        out += items[i];
    }
    return out;
}

std::string squote(std::string_view text) { return "'" + std::string(text) + "'"; }

std::string trimmed(std::string_view text) {
    std::size_t first = 0;
    std::size_t last = text.size();
    while (first < last && std::isspace(static_cast<unsigned char>(text[first])) != 0) ++first;
    while (last > first && std::isspace(static_cast<unsigned char>(text[last - 1])) != 0) --last;
    return std::string(text.substr(first, last - first));
}

std::string current_directory() {
    std::error_code ec;
    const fs::path cwd = fs::current_path(ec);
    return ec ? std::string(".") : cwd.string();
}

std::string env_text(const char* name) {
    const char* value = std::getenv(name);
    return value != nullptr ? std::string(value) : std::string();
}

std::string json_array(const std::vector<std::string>& items) {
    std::string out = "[";
    for (std::size_t i = 0; i < items.size(); ++i) {
        if (i != 0) out += ',';
        out += json::json_quote(items[i]);
    }
    return out + "]";
}

std::string json_optional(const project::Setting<std::string>& setting) {
    return setting.has() ? json::json_quote(*setting.value) : std::string("null");
}

const project::VariantDecl* find_variant(const project::ProjectFile& model, const std::string& name) {
    for (const project::VariantDecl& variant : model.variants) {
        if (variant.name == name) return &variant;
    }
    return nullptr;
}

std::string variant_names(const project::ProjectFile& model) {
    std::vector<std::string> names;
    for (const project::VariantDecl& variant : model.variants) names.push_back(variant.name);
    return join(names, ", ");
}

// ---------------------------------------------------------------------------------------------------------------
// Selection (project-config.md section 2)
// ---------------------------------------------------------------------------------------------------------------

// The pyproject.toml `--project` names: the file itself, or the one inside a directory. Empty when neither exists.
std::string explicit_project_file(const std::string& argument) {
    std::error_code ec;
    fs::path path(argument);
    if (dir_exists(path)) path /= "pyproject.toml";
    if (!file_exists(path)) return {};
    const fs::path absolute = fs::absolute(path, ec).lexically_normal();
    return (ec ? path : absolute).string();
}

}  // namespace

std::optional<std::string> select_project(const cli::ParsedArgs& args, std::string& usage_error) {
    usage_error.clear();
    const auto has = [&args](const char* name) { return args.given.count(name) != 0; };

    // The options that only exist in project mode: one of them selects it (and in an invocation that cannot be a
    // project one, such as with --bundle-merge, makes it a usage error).
    std::vector<std::string> project_options;
    if (has("project")) project_options.push_back("--project");
    if (has("variant")) project_options.push_back("--variant");
    if (args.list_variants) project_options.push_back("--list-variants");
    if (args.emit == "wheel" || args.emit == "umbrella-wheel") project_options.push_back("--emit " + args.emit);

    if (project_options.empty()) {
        // Discovery applies to an invocation that names no input at all. The first pyproject.toml above the working
        // directory decides, whatever it contains.
        if (!args.inputs.empty() || args.bundle_merge) return std::nullopt;
        const std::string file = project::find_project_file(current_directory());
        if (file.empty()) return std::nullopt;
        std::string syntax_error;
        if (!project::declares_tool_natpy(file, &syntax_error)) {
            std::cerr << cli::status_line("note: " + file +
                                              (syntax_error.empty() ? " declares no [tool.natpy] table"
                                                                    : " is not valid TOML (" + syntax_error + ")") +
                                              ", so it is not a NatPy project; pass the modules to compile, or add a "
                                              "[tool.natpy] table",
                                          cli::Tone::Note, cli::terminal_style())
                      << "\n";
            return std::nullopt;
        }
        return file;
    }

    const std::string selected_by = join(project_options, ", ");
    if (args.bundle_merge) {
        usage_error = "--bundle-merge cannot be combined with project mode (" + selected_by + ")";
        return std::nullopt;
    }
    if (!args.inputs.empty()) {
        usage_error = "project mode (" + selected_by + ") takes no input modules, found " + squote(args.inputs.front()) +
                      "; the project's 'inputs' key names the modules to compile";
        return std::nullopt;
    }
    if (has("variant") && args.variant.empty()) {
        usage_error = "--variant needs the name of a variant";
        return std::nullopt;
    }

    if (has("project")) {
        const std::string file = args.project.empty() ? std::string() : explicit_project_file(args.project);
        if (file.empty()) {
            usage_error = "--project " + squote(args.project) + " is neither a pyproject.toml nor a directory holding one";
            return std::nullopt;
        }
        // A file without [tool.natpy] or with a TOML syntax error is reported by `run`, at its position.
        return file;
    }

    const std::string cwd = current_directory();
    const std::string file = project::find_project_file(cwd);
    if (file.empty()) {
        usage_error = selected_by + " needs a NatPy project, but there is no pyproject.toml at or above " + cwd;
        return std::nullopt;
    }
    std::string syntax_error;
    if (!project::declares_tool_natpy(file, &syntax_error)) {
        usage_error = selected_by + " needs a NatPy project, but " + file +
                      (syntax_error.empty() ? " declares no [tool.natpy] table" : " is not valid TOML (" + syntax_error + ")");
        return std::nullopt;
    }
    return file;
}

namespace {

// ---------------------------------------------------------------------------------------------------------------
// The build environment (project-config.md section 5.4)
// ---------------------------------------------------------------------------------------------------------------

bool env_names_equal(const std::string& a, const std::string& b) {
#if defined(_WIN32)
    if (a.size() != b.size()) return false;
    for (std::size_t i = 0; i < a.size(); ++i) {
        if (std::tolower(static_cast<unsigned char>(a[i])) != std::tolower(static_cast<unsigned char>(b[i]))) return false;
    }
    return true;
#else
    return a == b;
#endif
}

void set_variable(EnvList& env, const std::string& name, const std::string& value) {
    for (auto& entry : env) {
        if (env_names_equal(entry.first, name)) {
            entry.second = value;
            return;
        }
    }
    env.emplace_back(name, value);
}

// Whether `name` can be the name of an environment variable in the output of `set`/`env`. Anything else on such a
// line is text a script printed.
bool plausible_variable_name(const std::string& name) {
    if (name.empty() || name.front() == '=') return false;  // cmd keeps per-drive working directories as "=C:"
    for (const char c : name) {
        const auto byte = static_cast<unsigned char>(c);
        if (std::isspace(byte) != 0 || byte < 0x20 || c == '"') return false;
#if !defined(_WIN32)
        if (std::isalnum(byte) == 0 && c != '_') return false;
#endif
    }
#if !defined(_WIN32)
    if (std::isdigit(static_cast<unsigned char>(name.front())) != 0) return false;
#endif
    return true;
}

// The `NAME=VALUE` lines of `set`/`env` output, in order.
EnvList parse_environment(const std::string& text) {
    EnvList vars;
    std::size_t start = 0;
    while (start <= text.size()) {
        std::size_t end = text.find('\n', start);
        if (end == std::string::npos) end = text.size();
        std::string line = text.substr(start, end - start);
        start = end + 1;
        if (!line.empty() && line.back() == '\r') line.pop_back();
        const std::size_t equals = line.find('=', 1);
        if (equals == std::string::npos) continue;
        std::string name = line.substr(0, equals);
        if (!plausible_variable_name(name)) continue;
        vars.emplace_back(std::move(name), line.substr(equals + 1));
    }
    return vars;
}

#if defined(_WIN32)
// A token in the payload of `cmd /s /c`: quoted when it holds a character cmd would act on. A double quote inside a
// token cannot be expressed there.
std::optional<std::string> cmd_quote(const std::string& token) {
    if (token.find('"') != std::string::npos) return std::nullopt;
    if (!token.empty() && token.find_first_of(" \t&|<>^()%!,;=") == std::string::npos) return token;
    return "\"" + token + "\"";
}
#endif

// The command that runs `script_and_args` and prints the environment it leaves. Windows: `cmd /d /s /c "call <script>
// <args> >nul && set"` (chcp first, so the text of `set` is UTF-8 whatever the system's OEM code page is); POSIX:
// `sh -c 'script=$1; shift; . "$script" >/dev/null && env' natpy-env <script> <args...>`. The arguments are the shell's
// positional parameters, which the sourced script sees as $1..$n in dash and in bash alike: a POSIX `.` takes the
// script as its only operand (dash drops any other), so they cannot ride on the `.` itself, and passing them as
// separate argv entries needs no quoting. nullopt, with `error` set, when a token cannot be quoted.
std::optional<std::vector<std::string>> capture_command(const std::vector<std::string>& script_and_args,
                                                        std::string& error) {
#if defined(_WIN32)
    std::string payload = "chcp 65001 >nul & call";
    for (const std::string& token : script_and_args) {
        const std::optional<std::string> quoted = cmd_quote(token);
        if (!quoted.has_value()) {
            error = squote(token) + " contains a double quote, which cmd.exe cannot be given here";
            return std::nullopt;
        }
        payload += " " + *quoted;
    }
    payload += " >nul && set";
    const std::string comspec = env_text("COMSPEC");
    return std::vector<std::string>{comspec.empty() ? std::string("cmd") : comspec, "/d", "/s", "/c", payload};
#else
    (void)error;
    std::vector<std::string> argv{"sh", "-c", "script=$1; shift; . \"$script\" >/dev/null && env", "natpy-env"};
    argv.insert(argv.end(), script_and_args.begin(), script_and_args.end());
    return argv;
#endif
}

// Runs `script_and_args` with `base` applied and returns the variables it leaves that differ from natpy's own
// environment (the script's changes, plus whatever `base` already set). nullopt, with `error` set, when it cannot run
// or exits non-zero.
std::optional<EnvList> capture_environment(const std::vector<std::string>& script_and_args, const EnvList& base,
                                           const std::string& cwd, bool verbose, std::string& error) {
    const std::optional<std::vector<std::string>> argv = capture_command(script_and_args, error);
    if (!argv.has_value()) return std::nullopt;
    backend::ProcessOptions options;
    options.verbose = verbose;
    options.capture_output = true;
    options.env = base;
    options.cwd = cwd;
    const backend::ProcessResult ran = backend::run_process(*argv, options);
    if (!ran.spawn_error.empty()) {
        error = "cannot run " + squote(script_and_args.front()) + ": " + ran.spawn_error;
        return std::nullopt;
    }
    if (ran.exit_code != 0) {
        // run_process appends a "command failed; full command" trailer to the output of a failed captured command.
        std::string output = ran.output.substr(0, ran.output.find("\n[natpy backend] command failed"));
        output = trimmed(output);
        if (output.size() > 1500) output = "..." + output.substr(output.size() - 1500);
        error = squote(script_and_args.front()) + " exited with code " + std::to_string(ran.exit_code) +
                (output.empty() ? std::string() : ":\n" + output);
        return std::nullopt;
    }
    EnvList captured = parse_environment(ran.output);
    if (captured.empty()) {
        error = squote(script_and_args.front()) + " printed no environment (expected the NAME=VALUE lines of `set`)";
        return std::nullopt;
    }
    EnvList changed;
    for (auto& [name, value] : captured) {
        const char* current = std::getenv(name.c_str());
        if (current == nullptr || value != current) changed.emplace_back(std::move(name), std::move(value));
    }
    return changed;
}

#if defined(_WIN32)
// `vcvarsall.bat` of the newest Visual Studio with the C++ x86/x64 tools, found through vswhere.
std::optional<std::string> find_vcvarsall(bool verbose, std::string& error) {
    std::string program_files = env_text("ProgramFiles(x86)");
    if (program_files.empty()) program_files = "C:\\Program Files (x86)";
    const fs::path vswhere = fs::path(program_files) / "Microsoft Visual Studio" / "Installer" / "vswhere.exe";
    if (!file_exists(vswhere)) {
        error = "vswhere.exe was not found at " + vswhere.string() + ": install Visual Studio with the C++ tools";
        return std::nullopt;
    }
    backend::ProcessOptions options;
    options.verbose = verbose;
    const backend::ProcessResult ran = backend::run_process(
        {vswhere.string(), "-latest", "-products", "*", "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
         "-property", "installationPath"},
        options);
    std::string installation;
    {
        std::istringstream lines(ran.output);
        std::string line;
        while (std::getline(lines, line)) {
            line = trimmed(line);
            if (!line.empty()) {
                installation = line;
                break;
            }
        }
    }
    if (!ran.spawn_error.empty() || ran.exit_code != 0 || installation.empty()) {
        error = "vswhere found no Visual Studio installation with the C++ x86/x64 tools" +
                (ran.spawn_error.empty() ? std::string() : " (" + ran.spawn_error + ")");
        return std::nullopt;
    }
    const fs::path script = fs::path(installation) / "VC" / "Auxiliary" / "Build" / "vcvarsall.bat";
    if (!file_exists(script)) {
        error = "the Visual Studio installation " + squote(installation) + " has no VC\\Auxiliary\\Build\\vcvarsall.bat";
        return std::nullopt;
    }
    return script.string();
}
#endif

// ---------------------------------------------------------------------------------------------------------------
// Installed libraries (project-config.md section 9)
// ---------------------------------------------------------------------------------------------------------------

/// What an umbrella wheel's marker (`<venv>/lib/natpy/dists/<dist>.json`) says.
struct DistMarker {
    std::string version;
    std::string lib_name;
    std::vector<std::string> recipes;   // the recipes its umbrella publishes
    std::vector<std::string> targets;   // the raw target labels the library publishes
    std::map<std::string, std::vector<std::string>> flavors;   // target label -> the flavor ids published for it
};

std::optional<DistMarker> read_marker(const fs::path& file, std::string& error) {
    const std::optional<std::string> text = read_file(file);
    if (!text.has_value()) {
        error = "cannot read " + squote(utf8(file));
        return std::nullopt;
    }
    try {
        const json::JsonValue document = json::parse(*text);
        DistMarker marker;
        if (const json::JsonValue* version = document.find("version")) marker.version = version->as_string();
        if (const json::JsonValue* lib_name = document.find("lib_name")) marker.lib_name = lib_name->as_string();
        if (const json::JsonValue* recipes = document.find("recipes")) {
            for (const json::JsonValue& recipe : recipes->as_array()) marker.recipes.push_back(recipe.as_string());
        }
        if (const json::JsonValue* targets = document.find("targets")) {
            for (const json::JsonValue& entry : targets->as_array()) {
                const json::JsonValue* target = entry.find("target");
                if (target == nullptr) continue;
                marker.targets.push_back(target->as_string());
                if (const json::JsonValue* flavors = entry.find("flavors")) {
                    std::vector<std::string>& published = marker.flavors[target->as_string()];
                    for (const json::JsonValue& flavor : flavors->as_array()) published.push_back(flavor.as_string());
                }
            }
        }
        return marker;
    } catch (const json::JsonParseError& failure) {
        error = squote(utf8(file)) + " is not a valid marker: " + failure.what();
        return std::nullopt;
    }
}

// ---------------------------------------------------------------------------------------------------------------
// --list-variants (project-config.md section 8)
// ---------------------------------------------------------------------------------------------------------------

std::string list_variants_document(const project::ProjectFile& model,
                                   const std::vector<project::ResolvedVariant>& variants,
                                   const std::string& natpy_version) {
    std::string version;
    std::string lib_name = model.derived.lib_name;
    bool has_library = false;
    std::set<std::string> extras;
    std::set<std::string> flavor_extras;
    for (const project::ResolvedVariant& variant : variants) {
        if (version.empty()) version = variant.version;
        if (variant.emit == "library") {
            has_library = true;
            if (variant.publish) {
                extras.insert(variant.extra);
                flavor_extras.insert(variant.flavor_extra);
            }
        }
    }
    if (!variants.empty()) lib_name = variants.front().lib_name;
    const std::string base_emit = model.base.emit.has()          ? *model.base.emit.value
                                  : model.base.main_module.has() ? std::string("binary")
                                                                 : std::string("library");
    // Without variants the base recipe is the one build, named "default".
    const std::string default_variant = model.variants.empty() ? "default" : model.derived.default_variant;
    const std::string umbrella_wheel =
        has_library && !version.empty() ? package::wheel_escape(model.derived.dist) + "-" + version + "-py3-none-any.whl"
                                        : std::string();

    std::string out = "{\"schema_version\":1,\"natpy_version\":" + json::json_quote(natpy_version);
    out += ",\"project\":{\"root\":" + json::json_quote(display(model.root));
    out += ",\"file\":" + json::json_quote(display(model.file));
    out += ",\"name\":" + json::json_quote(model.project.name.value);
    out += ",\"dist\":" + json::json_quote(model.derived.dist);
    out += ",\"version\":" + json::json_quote(version);
    out += ",\"emit\":" + json::json_quote(base_emit);
    out += ",\"lib_name\":" + json::json_quote(lib_name);
    out += ",\"default_variant\":" + (default_variant.empty() ? std::string("null") : json::json_quote(default_variant));
    out += ",\"umbrella_wheel\":" + json::json_quote(umbrella_wheel);
    out += ",\"extras\":" + json_array(std::vector<std::string>(extras.begin(), extras.end()));
    out += ",\"flavor_extras\":" + json_array(std::vector<std::string>(flavor_extras.begin(), flavor_extras.end()));
    std::vector<std::string> recipe_names;
    for (const project::PublishedRecipe& recipe : project::published_recipes(model)) recipe_names.push_back(recipe.name);
    out += ",\"recipes\":" + json_array(recipe_names) + "}";

    out += ",\"ci\":{\"default_label\":" + json::json_quote(model.ci.default_label.value.value_or(""));
    out += ",\"natpy_group\":" + json::json_quote(model.ci.natpy_group.value.value_or("natpy"));
    out += ",\"index_url\":" + json_optional(model.ci.index_url);
    out += ",\"publish_url\":" + json_optional(model.ci.publish_url) + "}";

    out += ",\"variants\":[";
    for (std::size_t i = 0; i < variants.size(); ++i) {
        const project::ResolvedVariant& variant = variants[i];
        const bool library = variant.emit == "library";
        if (i != 0) out += ',';
        out += "{\"name\":" + json::json_quote(variant.name);
        out += ",\"target\":" + json::json_quote(variant.target);
        out += ",\"extra\":" + json::json_quote(variant.extra);
        out += ",\"flavor_extra\":" + json::json_quote(library ? variant.flavor_extra : std::string());
        out += ",\"emit\":" + json::json_quote(variant.emit);
        out += ",\"flavor\":" + json::json_quote(variant.flavor);
        const std::string linkage = variant.emit == "shared" ? std::string("shared") : variant.child.linkage;
        out += ",\"linkage\":" + json::json_quote(linkage);
        out += ",\"backends\":" + json_array(variant.backends);
        out += ",\"ci_label\":" + json::json_quote(variant.ci_label);
        out += std::string(",\"publish\":") + (variant.publish ? "true" : "false");
        out += std::string(",\"default\":") + (variant.is_default ? "true" : "false");
        out += ",\"dist\":" + json::json_quote(library ? variant.payload_dist : std::string());
        out += ",\"wheel\":" + json::json_quote(library ? variant.payload_wheel : std::string());
        out += ",\"output\":" + json::json_quote(display(variant.output_rel));
        out += ",\"uv_sync_args\":" + json_array(variant.uv_sync_args);
        out += ",\"recipe\":" + json::json_quote(variant.recipe) + ",\"recipes\":[";
        for (std::size_t r = 0; r < variant.recipes.size(); ++r) {
            const project::RecipeUse& use = variant.recipes[r];
            if (r != 0) out += ',';
            out += "{\"dist\":" + json::json_quote(use.dist) + ",\"name\":" + json::json_quote(use.name) +
                   ",\"version\":" + json::json_quote(use.version) + "}";
        }
        out += "]}";
    }
    return out + "]}";
}

// ---------------------------------------------------------------------------------------------------------------
// Everything `run` does
// ---------------------------------------------------------------------------------------------------------------

class ProjectRun {
public:
    ProjectRun(const std::string& pyproject, const cli::ParsedArgs& args, const cli::Config& config,
               const std::string& self_exe)
        : pyproject_(pyproject),
          args_(args),
          config_(config),
          self_exe_(self_exe),
          json_(config.error_format == "json"),
          verbose_(config.verbose) {}

    driver::RunResult execute() {
        int code = 0;
        try {
            code = run_all();
        } catch (const std::exception& failure) {
            result_.diagnostics.emplace_back(Severity::Error, Stage::Internal,
                                             std::string("project mode failed unexpectedly: ") + failure.what());
            code = 4;
        }
        result_.exit_code = code;
        return std::move(result_);
    }

private:
    // --- diagnostics -----------------------------------------------------------------------------------------
    // A problem in the project file: exit 2, pointing at `pos` in pyproject.toml.
    int config_error(project::Pos pos, std::string message) {
        result_.diagnostics.push_back(
            project::config_diagnostic(Severity::Error, model_.has_value() ? model_->file_of(pos) : pyproject_, pos,
                                       std::move(message)));
        return 2;
    }
    // A problem in what the project needs rather than in what it says (a library that is not installed): exit 1.
    int resolve_error(project::Pos pos, std::string message) {
        diagnostics::SourceSpan span(model_->file_of(pos));
        if (pos.line > 0) {
            span.line = pos.line;
            if (pos.column > 0) span.column = pos.column;
        }
        result_.diagnostics.emplace_back(Severity::Error, Stage::Resolve, std::move(message), std::move(span));
        return 1;
    }
    int internal_error(std::string message, int exit_code = 4) {
        result_.diagnostics.emplace_back(Severity::Error, Stage::Internal, std::move(message));
        return exit_code;
    }
    void warn(project::Pos pos, std::string message) {
        result_.diagnostics.push_back(
            project::config_diagnostic(Severity::Warning, model_->file_of(pos), pos, std::move(message)));
    }

    // --- flow ------------------------------------------------------------------------------------------------
    int run_all();
    int list_variants();
    int emit_umbrella();
    int build_variant();
    int emit_visual_studio();
    int build_wheel_group(const project::ResolvedVariant& variant);
    int build_resolved(const project::ResolvedVariant& variant, fs::path* bundle);

    // --- pieces of a variant build -----------------------------------------------------------------------------
    bool ensure_venv();
    std::string discover_venv();
    std::string variant_to_build() const;
    int attach_external_recipes(const std::vector<std::string>* variants);
    void note_recipe_source(project::Pos pos, const std::string& variant_name);
    bool check_dependencies(const project::ResolvedVariant& variant, const std::string& venv);
    bool prepare_environment(const project::ResolvedVariant& variant, EnvList& env);
    template <typename Value>
    project::Pos key_position(const std::string& variant_name, project::Setting<Value> project::BuildSettings::*member) const;
    int run_children(const project::ResolvedVariant& variant, const std::string& venv, const EnvList& env,
                     std::vector<std::string>& backend_bundles,
                     const std::function<void(cli::ParsedArgs&, const std::string&)>& customize = {});
    int merge_bundles(const project::ResolvedVariant& variant, const std::vector<std::string>& backend_bundles,
                      const EnvList& env, fs::path& merged);
    backend::ProcessResult spawn(const std::vector<std::string>& argv, const EnvList& env, const std::string& cwd);
    // Appends the --color the user gave, if any, to a child natpy's command line.
    void append_color(std::vector<std::string>& argv) const;
    int pack_payload_wheel(const project::ResolvedVariant& variant, const std::string& flavors,
                           const std::vector<fs::path>& bundles);
    void report_artifact(const char* kind, const fs::path& path);

    // The layers that set a key, root of the `inherits` chain first and the variant last.
    std::vector<const project::VariantDecl*> layers_of(const std::string& variant_name) const;
    std::vector<std::string> wheel_candidates(const std::string& variant_name) const;

    std::vector<package::WheelFile> license_files(const std::string& dist_info) const;

    const std::string& pyproject_;
    const cli::ParsedArgs& args_;
    const cli::Config& config_;
    const std::string& self_exe_;
    const bool json_;
    const bool verbose_;

    // The options every resolution shares: natpy's own version, the git hook (one `git describe` per directory per
    // run, its warning delivered once) and the release gate of `--require-tag`.
    project::ResolveOptions resolve_options(bool interpolate);

    struct GitAnswer {
        std::optional<std::string> version;
        std::string error;
        std::string warning;
        bool warned = false;
    };

    driver::RunResult result_;
    std::optional<project::ProjectFile> model_;
    bool venv_ready_ = false;
    std::string named_venv_;   // --venv, else the `venv` key, expanded; "" = neither
    std::string venv_;         // the environment in use (discover_venv); "" = none
    std::string compiler_version_;   // natpy's PEP 440 version
    std::map<std::string, GitAnswer> git_answers_;
};

project::ResolveOptions ProjectRun::resolve_options(bool interpolate) {
    project::ResolveOptions options;
    options.interpolate = interpolate;
    options.compiler_version = compiler_version_;
    if (args_.given.count("require_tag") != 0) options.require_tag = args_.require_tag;
    options.git_describe = [this](const std::string& dir, std::string& error, std::string& warning) {
        auto found = git_answers_.find(dir);
        if (found == git_answers_.end()) {
            GitAnswer answer;
            answer.version = project::git_describe_version(dir, verbose_, answer.error, answer.warning);
            found = git_answers_.emplace(dir, std::move(answer)).first;
        }
        GitAnswer& answer = found->second;
        error = answer.error;
        if (!answer.warned) warning = answer.warning;
        answer.warned = true;
        return answer.version;
    };
    return options;
}

int ProjectRun::run_all() {
    model_ = project::load_project(pyproject_, result_.diagnostics);
    if (!model_.has_value()) return 2;
    compiler_version_ = package::version_from_git_describe(config_.version).value_or(config_.version);
    // A listing and an umbrella need every recipe; a build only the ones its variant uses.
    const bool whole_project = args_.list_variants || args_.emit == "umbrella-wheel" ||
                               (!args_.emit_vcxproj.empty() && args_.variant.empty());
    std::vector<std::string> built = {variant_to_build()};
    if (args_.emit == "wheel") built = wheel_candidates(built.front());
    if (const int code = attach_external_recipes(whole_project ? nullptr : &built); code != 0) return code;

    if (args_.list_variants) return list_variants();
    if (args_.emit == "umbrella-wheel") return emit_umbrella();
    if (!args_.emit_vcxproj.empty()) return emit_visual_studio();
    return build_variant();
}

// ---------------------------------------------------------------------------------------------------------------
// --list-variants
// ---------------------------------------------------------------------------------------------------------------

int ProjectRun::list_variants() {
    // The listing must work on a machine without the SDKs the variants name, so nothing is interpolated.
    const project::ResolveOptions options = resolve_options(false);
    const std::optional<std::vector<project::ResolvedVariant>> variants =
        project::resolve_all_variants(*model_, args_, options, result_.diagnostics);
    if (!variants.has_value()) return 2;

    std::cout << list_variants_document(*model_, *variants, compiler_version_) << '\n' << std::flush;
    // The document is the only thing on stdout, whatever the diagnostic format: what was reported on the way
    // (warnings) goes to stderr.
    diagnostics::render_human(result_.diagnostics, std::cerr, cli::terminal_style(), false);
    result_.diagnostics.clear();
    return 0;
}

// ---------------------------------------------------------------------------------------------------------------
// The environment of a variant's children
// ---------------------------------------------------------------------------------------------------------------

std::vector<const project::VariantDecl*> ProjectRun::layers_of(const std::string& variant_name) const {
    std::vector<const project::VariantDecl*> chain;
    const project::VariantDecl* decl = find_variant(*model_, variant_name);
    while (decl != nullptr && chain.size() <= model_->variants.size()) {
        chain.push_back(decl);
        decl = decl->inherits.has() ? find_variant(*model_, *decl->inherits.value) : nullptr;
    }
    std::reverse(chain.begin(), chain.end());
    return chain;
}

// The variants that can share the payload wheel of `variant_name`: the published ones of its `wheel-group`, whatever
// their target; just itself when it is in none.
std::vector<std::string> ProjectRun::wheel_candidates(const std::string& variant_name) const {
    const auto group_of = [this](const std::string& name) {
        std::optional<std::string> group;
        bool publish = true;
        for (const project::VariantDecl* link : layers_of(name)) {
            if (link->wheel_group.has()) group = link->wheel_group.value;
            if (link->publish.has()) publish = *link->publish.value;
        }
        return publish ? group : std::nullopt;
    };
    const std::optional<std::string> group = group_of(variant_name);
    if (!group.has_value()) return {variant_name};
    std::vector<std::string> names;
    for (const project::VariantDecl& decl : model_->variants) {
        if (group_of(decl.name) == group) names.push_back(decl.name);
    }
    return names;
}

// Where the layer that decided `member` wrote it: the nearest setter along the base recipe, the variant's recipes, the
// `inherits` chain and the variant. The base recipe's own build (an empty `variant_name`) has no variant layers.
template <typename Value>
project::Pos ProjectRun::key_position(const std::string& variant_name,
                                      project::Setting<Value> project::BuildSettings::*member) const {
    project::Pos pos = (model_->base.*member).pos;
    for (const project::RecipeDecl* recipe : project::variant_recipes(*model_, variant_name)) {
        if ((recipe->settings.*member).has()) pos = (recipe->settings.*member).pos;
    }
    for (const project::VariantDecl* layer : layers_of(variant_name)) {
        if ((layer->settings.*member).has()) pos = (layer->settings.*member).pos;
    }
    return pos;
}

// After an error inside a recipe file: a note at the reference in the project that brought the recipe into the variant.
void ProjectRun::note_recipe_source(project::Pos pos, const std::string& variant_name) {
    if (pos.source == 0) return;
    const std::vector<const project::VariantDecl*> layers = layers_of(variant_name);
    for (auto layer = layers.rbegin(); layer != layers.rend(); ++layer) {
        if (!(*layer)->recipe.has() || (*layer)->recipe.value->empty()) continue;
        result_.diagnostics.push_back(project::config_diagnostic(
            Severity::Note, model_->file_of((*layer)->recipe.pos), (*layer)->recipe.pos,
            "the recipe " + squote(*(*layer)->recipe.value) + " is inherited by " +
                (variant_name.empty() ? std::string("the project") : "variant " + squote(variant_name))));
        return;
    }
}

// `vcvars` / `env-script` first (each leaves its environment, which natpy imports), then the `env` table on top.
// natpy's own environment is never touched: the result is what every child of the variant is started with.
bool ProjectRun::prepare_environment(const project::ResolvedVariant& variant, EnvList& env) {
    env.clear();
    const std::string name = variant.name == "default" && find_variant(*model_, "default") == nullptr
                                 ? std::string()
                                 : variant.name;
    if (!variant.vcvars.empty()) {
#if defined(_WIN32)
        std::string error;
        const std::optional<std::string> script = find_vcvarsall(verbose_, error);
        std::optional<EnvList> captured;
        if (script.has_value()) captured = capture_environment({*script, variant.vcvars}, env, variant.work_dir, verbose_, error);
        if (!captured.has_value()) {
            const project::Pos at = key_position(name, &project::BuildSettings::vcvars);
            config_error(at, "vcvars = " + squote(variant.vcvars) + ": " + error);
            note_recipe_source(at, name);
            return false;
        }
        for (const auto& [var, value] : *captured) set_variable(env, var, value);
#else
        warn(key_position(name, &project::BuildSettings::vcvars),
             "'vcvars' only applies on Windows (Visual Studio's vcvarsall.bat); it is ignored here");
#endif
    }
    if (!variant.env_script.empty()) {
        std::string error;
        const std::optional<EnvList> captured = capture_environment(variant.env_script, env, variant.work_dir, verbose_, error);
        if (!captured.has_value()) {
            const project::Pos at = key_position(name, &project::BuildSettings::env_script);
            config_error(at, "env-script: " + error);
            note_recipe_source(at, name);
            return false;
        }
        for (const auto& [var, value] : *captured) set_variable(env, var, value);
    }
    for (const auto& [var, value] : variant.env) set_variable(env, var, value);
    return true;
}

// ---------------------------------------------------------------------------------------------------------------
// The virtual environment and the libraries installed in it
// ---------------------------------------------------------------------------------------------------------------

// The virtual environment is looked up once per run, before any variant is resolved: the recipes of other distributions
// live in it. The `venv` key is expanded there (project::resolve_venv_setting). False after an error.
bool ProjectRun::ensure_venv() {
    if (venv_ready_) return true;
    const std::optional<std::string> named = project::resolve_venv_setting(*model_, args_, result_.diagnostics);
    if (!named.has_value()) return false;
    named_venv_ = *named;
    venv_ = discover_venv();
    venv_ready_ = true;
    return true;
}

// --venv, the 'venv' key, UV_PROJECT_ENVIRONMENT, <root>/.venv, VIRTUAL_ENV, then the environment natpy itself is
// installed in: the first that is a directory. Empty when none is.
std::string ProjectRun::discover_venv() {
    project::EnvironmentQuery query;
    query.named = named_venv_;
    query.named_source = args_.given.count("venv") != 0 ? "--venv" : "the 'venv' key";
    query.root = model_->root;
    query.self_exe = self_exe_;
    return project::find_environment(query, [this](const std::string& message) { warn({}, message); });
}

// Reads the recipe files of the distributions that `variants` need (every variant when null) from the virtual
// environment: the umbrella's marker (`dists/<dist>.json`) lists the recipes, `recipes/<dist>.toml` holds them.
int ProjectRun::attach_external_recipes(const std::vector<std::string>* variants) {
    const std::vector<project::ExternalRecipeRef> needed = variants != nullptr
                                                               ? project::external_recipe_references(*model_, *variants)
                                                               : project::external_recipe_references(*model_);
    if (needed.empty()) return 0;
    if (!ensure_venv()) return 2;
    const fs::path prefix = fs::path(venv_);
    const project::RecipeLocator locator = [&](const std::string& dist) {
        project::RecipeLocation location;
        using Status = project::RecipeLocation::Status;
        if (venv_.empty()) {
            location.status = Status::NoEnvironment;
            return location;
        }
        const fs::path marker_file = prefix / "lib" / "natpy" / "dists" / (dist + ".json");
        if (!file_exists(marker_file)) {
            location.status = Status::NotInstalled;
            return location;
        }
        const fs::path recipe_file = prefix / "lib" / "natpy" / "recipes" / (dist + ".toml");
        std::string error;
        const std::optional<DistMarker> marker = read_marker(marker_file, error);
        if (!marker.has_value()) {
            location.status = Status::Unreadable;
            location.error = error;
            return location;
        }
        location.version = marker->version;
        location.names = marker->recipes;
        if (marker->recipes.empty()) {
            location.status = Status::NoRecipes;
        } else if (!file_exists(recipe_file)) {
            location.status = Status::Unreadable;
            location.error = squote(utf8(recipe_file)) + " is missing";
        } else {
            location.file = recipe_file.string();
        }
        return location;
    };
    return project::attach_recipes(*model_, locator, compiler_version_, result_.diagnostics, variants);
}

// The libraries of `[project].dependencies` that are NatPy libraries must be installed for this variant's target:
// their umbrella wheel's marker says so, and a bundle of the library must sit in the target's directory. The stdlib is
// checked the same way once the environment holds its marker -- unless some stdlib bundle already serves the target
// (the installed payload, a `lib-search` directory), or the target is the host's, which the stdlib shipped with the
// compiler serves.
bool ProjectRun::check_dependencies(const project::ResolvedVariant& variant, const std::string& venv) {
    std::set<std::string> plain;
    if (model_->plain_dependencies.has()) {
        for (const project::Text& entry : *model_->plain_dependencies.value) plain.insert(package::normalize_name(entry.value));
    }

    struct Wanted {
        std::string dist;
        project::Pos pos;
        bool stdlib = false;
    };
    std::vector<Wanted> wanted;
    std::set<std::string> listed;
    for (const project::Text& entry : model_->project.dependencies) {
        const std::optional<package::Requirement> requirement = package::parse_requirement(entry.value);
        if (!requirement.has_value()) continue;
        const std::string dist = package::normalize_name(requirement->name);
        if (plain.count(dist) != 0 || !listed.insert(dist).second) continue;
        wanted.push_back({dist, entry.pos, false});
    }

    const fs::path bundles_dir = venv.empty() ? fs::path() : fs::path(venv) / "lib" / "natpy" / "bundles" / variant.target;
    diagnostics::DiagnosticSink ignored;   // an unreadable bundle is for the child to report
    const std::vector<driver::BundleCandidate> installed =
        venv.empty() ? std::vector<driver::BundleCandidate>() : driver::scan_bundle_dir(bundles_dir.string(), ignored);
    const auto holds_stdlib = [](const std::vector<driver::BundleCandidate>& bundles) {
        return std::any_of(bundles.begin(), bundles.end(),
                           [](const driver::BundleCandidate& bundle) { return bundle.name == "natpy_stdlib"; });
    };

    const fs::path dists = venv.empty() ? fs::path() : fs::path(venv) / "lib" / "natpy" / "dists";
    const bool host_target =
        variant.target == driver::host_triple(backend::windows_toolchain_from_name(variant.child.windows_toolchain));
    if (!venv.empty() && !variant.child.no_stdlib && !host_target && file_exists(dists / "natpy-stdlib.json") &&
        !holds_stdlib(installed)) {
        bool served = false;
        for (const std::string& dir : variant.child.lib_search) {
            if (!served && holds_stdlib(driver::scan_bundle_dir(dir, ignored))) served = true;
        }
        if (!served) wanted.push_back({"natpy-stdlib", project::Pos{}, true});
    }

    bool ok = true;
    for (const Wanted& item : wanted) {
        const std::string& dist = item.dist;
        // The requirement that would install the library for this target; the stdlib's extra is reached through natpy-compiler.
        const std::string spelled = (item.stdlib ? std::string("natpy-compiler") : dist) + "[" + variant.extra + "]";
        const std::string install_hint =
            variant.uv_sync_args.empty() ? "add " + spelled + " to your dependencies and run `uv sync`"
                                         : "run `uv sync --extra " + variant.uv_sync_args.back() + "`";
        if (venv.empty()) {
            resolve_error(item.pos, dist + " is not installed (or not a NatPy library): no virtual environment was found "
                                          "(--venv, the 'venv' key, UV_PROJECT_ENVIRONMENT, <project>/.venv, VIRTUAL_ENV); "
                                          "run `uv sync`, or list it in `plain-dependencies`");
            ok = false;
            continue;
        }
        const fs::path marker_file = dists / (dist + ".json");
        if (!file_exists(marker_file)) {
            resolve_error(item.pos, dist + " is not installed (or not a NatPy library): run `uv sync`, or list it in "
                                          "`plain-dependencies`");
            ok = false;
            continue;
        }
        std::string error;
        const std::optional<DistMarker> marker = read_marker(marker_file, error);
        if (!marker.has_value()) {
            resolve_error(item.pos, dist + ": " + error + "; reinstall it (run `uv sync --reinstall-package " + dist + "`)");
            ok = false;
            continue;
        }
        // The flavor this build links from the dependency: the consumer's own unless `--stdlib-flavor` (the stdlib) or
        // a `lib-flavor` entry (a library, by bundle name, else every searched bundle) says otherwise.
        std::string wanted_flavor = variant.flavor;
        if (item.stdlib) {
            if (!variant.child.stdlib_flavor.empty()) wanted_flavor = variant.child.stdlib_flavor;
        } else {
            for (const cli::LibFlavor& choice : variant.child.lib_flavors) {
                if (choice.lib.empty() || choice.lib == marker->lib_name) wanted_flavor = choice.flavor;
            }
        }
        if (std::find(marker->targets.begin(), marker->targets.end(), variant.target) == marker->targets.end()) {
            resolve_error(item.pos, spelled + " is not available: " + dist + (marker->version.empty() ? "" : " " + marker->version) +
                                        " publishes " +
                                        (marker->targets.empty() ? std::string("no target") : join(marker->targets, ", ")) +
                                        " but not " + squote(variant.target) +
                                        "; build a target it publishes, or use a release that publishes " +
                                        squote(variant.target));
            ok = false;
            continue;
        }
        const auto published = marker->flavors.find(variant.target);
        if (published != marker->flavors.end() && !published->second.empty() &&
            std::find(published->second.begin(), published->second.end(), wanted_flavor) == published->second.end()) {
            resolve_error(item.pos, spelled + " is not available at flavor " + squote(wanted_flavor) + ": " + dist +
                                        (marker->version.empty() ? "" : " " + marker->version) + " publishes " +
                                        squote(variant.target) + " at " + join(published->second, ", ") + ", but not " +
                                        wanted_flavor + "; build with a flavor it publishes (-O, lto, sanitize), or "
                                        "use a release that publishes " + wanted_flavor);
            ok = false;
            continue;
        }
        const bool present = std::any_of(installed.begin(), installed.end(), [&](const driver::BundleCandidate& bundle) {
            if (item.stdlib) return bundle.name == "natpy_stdlib";
            return (!bundle.distribution.empty() && package::normalize_name(bundle.distribution) == dist) ||
                   (!marker->lib_name.empty() && bundle.name == marker->lib_name);
        });
        if (!present) {
            resolve_error(item.pos, spelled + " is not installed: " + dist + " publishes " + squote(variant.target) +
                                        " but no bundle of it is in " + utf8(bundles_dir) + "; " + install_hint);
            ok = false;
        }
    }
    return ok;
}

// ---------------------------------------------------------------------------------------------------------------
// Running the children
// ---------------------------------------------------------------------------------------------------------------

void ProjectRun::append_color(std::vector<std::string>& argv) const {
    if (args_.given.count("color") == 0) return;
    argv.push_back("--color");
    argv.push_back(args_.color);
}

backend::ProcessResult ProjectRun::spawn(const std::vector<std::string>& argv, const EnvList& env, const std::string& cwd) {
    if (verbose_) {
        const cli::Style& style = cli::terminal_style();
        std::cerr << cli::decorate_log_line("running: " + backend::format_command_line(argv), style) << "\n";
        if (!cwd.empty()) std::cerr << cli::decorate_log_line("  in " + cwd, style) << "\n";
        for (const auto& [name, value] : env) {
            std::cerr << cli::decorate_log_line("  env " + name + "=" + value, style) << "\n";
        }
    }
    backend::ProcessOptions options;
    options.capture_output = false;   // the child's diagnostics and progress reach the user as they are printed
    options.env = env;
    options.cwd = cwd;
    return backend::run_process(argv, options);
}

void ProjectRun::report_artifact(const char* kind, const fs::path& path) {
    if (json_) {
        std::cout << "{\"type\":\"artifact\",\"kind\":" << json::json_quote(kind) << ",\"path\":"
                  << json::json_quote(utf8(path)) << "}\n"
                  << std::flush;
    } else {
        std::cerr << cli::status_line("wrote " + utf8(path), cli::Tone::Ok, cli::terminal_style()) << "\n";
    }
}

// One child natpy per backend. On success a library's bundle of each backend is appended to `backend_bundles`.
// Returns 0, or the exit code the run ends with.
int ProjectRun::run_children(const project::ResolvedVariant& variant, const std::string& venv, const EnvList& env,
                             std::vector<std::string>& backend_bundles,
                             const std::function<void(cli::ParsedArgs&, const std::string&)>& customize) {
    const bool library = variant.emit == "library";
    const bool single_child = variant.child.check || variant.child.compile_only;
    std::vector<std::string> backends = variant.backends.empty() ? std::vector<std::string>{"gc"} : variant.backends;
    if (single_child) backends.resize(1);

    for (const std::string& backend : backends) {
        if (customize && !args_.vs_backend.empty() && backend != args_.vs_backend) continue;
        const fs::path dir = fs::path(variant.build_dir) / backend;
        std::error_code ec;
        fs::create_directories(driver::extended_path(dir), ec);
        if (ec) return internal_error("cannot create " + utf8(dir) + ": " + ec.message(), 1);

        // A bundle left by an earlier build must never be mistaken for this one's.
        for (fs::directory_iterator it(driver::extended_path(dir), ec), end; !ec && it != end; it.increment(ec)) {
            if (it->path().extension() == ".natpylib") {
                std::error_code removed;
                fs::remove_all(it->path(), removed);
                if (removed) return internal_error("cannot remove the stale bundle " + utf8(it->path()) + ": " + removed.message(), 1);
            }
        }

        cli::ParsedArgs child = variant.child;
        const auto set_option = [&child](const char* name) { child.given.insert(name); };
        if (backend == "no_gc") {
            child.no_gc = true;
            set_option("no_gc");
        }
        child.out_dir = (dir / "out").string();
        set_option("out_dir");
        child.cache_dir = (dir / "cache").string();
        set_option("cache_dir");
        child.output = library ? dir.string() : variant.output;
        if (variant.emit == "shared" && backend == "no_gc") child.output = no_gc_shared_output(variant.output);
        set_option("output");
        if (!venv.empty()) {
            child.venv = venv;
            set_option("venv");
        }
        if (!library) {
            const fs::path parent = fs::path(variant.output).parent_path();
            if (!parent.empty()) fs::create_directories(driver::extended_path(parent), ec);
        }
        if (customize) customize(child, backend);

        std::vector<std::string> tokens = cli::to_argv(child);
        tokens.insert(tokens.end(), variant.extra_args.begin(), variant.extra_args.end());
        const fs::path rsp = dir / "natpy.rsp";
        {
            // Binary mode: the file is the same bytes on every platform, so a failed build replays anywhere.
            std::ofstream out(driver::extended_path(rsp), std::ios::binary | std::ios::trunc);
            out << cli::format_response_file(tokens);
            if (!out) return internal_error("cannot write " + utf8(rsp), 1);
        }

        // An explicit --color reaches the child on its command line, so the replayable natpy.rsp stays without it.
        std::vector<std::string> child_argv{self_exe_};
        append_color(child_argv);
        child_argv.push_back("@" + rsp.string());
        const backend::ProcessResult ran = spawn(child_argv, env, variant.work_dir);
        if (!ran.spawn_error.empty()) {
            return internal_error("cannot start the child natpy " + squote(self_exe_) + ": " + ran.spawn_error);
        }
        if (ran.exit_code != 0) {
            const std::string replay = "variant " + variant.name + " backend " + backend + " failed (exit " +
                                       std::to_string(ran.exit_code) + "); replay: natpy @" + rsp.string();
            if (json_) {
                result_.diagnostics.emplace_back(Severity::Note, Stage::Internal, replay);
            } else {
                std::cerr << cli::status_line(replay, cli::Tone::Error, cli::terminal_style()) << "\n";
            }
            return ran.exit_code;
        }

        if (library && !single_child && child.emit_vcxproj.empty()) {
            // The child's bundle is named from its own arguments (extra-args included), never found by listing `dir`:
            // another natpy still running there (the child of an aborted build) may add a bundle of its own.
            std::vector<std::string> words{self_exe_};
            words.insert(words.end(), tokens.begin(), tokens.end());
            std::vector<char*> child_args;
            for (std::string& word : words) child_args.push_back(word.data());
            const cli::ArgsResult parsed = cli::parse_args(static_cast<int>(child_args.size()), child_args.data());
            const fs::path bundle = dir / driver::library_bundle_dir(cli::build_config(parsed.args)).filename();
            std::error_code kind;
            if (!parsed.ok || !fs::is_directory(driver::extended_path(bundle), kind)) {
                return internal_error("backend " + backend + " of variant " + variant.name + " did not produce " +
                                          utf8(bundle),
                                      1);
            }
            backend_bundles.push_back(bundle.string());
        }
    }
    return 0;
}

// Merges the backends' bundles into the variant's output directory: `natpy --bundle-merge <bundles...> -o <output>`.
int ProjectRun::merge_bundles(const project::ResolvedVariant& variant, const std::vector<std::string>& backend_bundles,
                              const EnvList& env, fs::path& merged) {
    const fs::path leaf = fs::path(backend_bundles.front()).filename();
    merged = fs::path(variant.output) / leaf;
    std::error_code ec;
    fs::remove_all(driver::extended_path(merged), ec);   // a merge unions into what is there
    if (ec) return internal_error("cannot remove the stale bundle " + utf8(merged) + ": " + ec.message(), 1);
    fs::create_directories(driver::extended_path(fs::path(variant.output)), ec);

    std::vector<std::string> argv{self_exe_, "--bundle-merge"};
    append_color(argv);
    argv.insert(argv.end(), backend_bundles.begin(), backend_bundles.end());
    argv.push_back("-o");
    argv.push_back(variant.output);
    if (json_) {
        argv.push_back("--error-format");
        argv.push_back("json");
    }
    if (verbose_) argv.push_back("-v");
    const backend::ProcessResult ran = spawn(argv, env, variant.work_dir);
    if (!ran.spawn_error.empty()) {
        return internal_error("cannot start the child natpy " + squote(self_exe_) + ": " + ran.spawn_error);
    }
    if (ran.exit_code != 0) {
        if (!json_) {
            std::cerr << cli::status_line("variant " + variant.name + " failed to merge its backends (exit " +
                                              std::to_string(ran.exit_code) + ")",
                                          cli::Tone::Error, cli::terminal_style())
                      << "\n";
        }
        return ran.exit_code;
    }
    return 0;
}

// ---------------------------------------------------------------------------------------------------------------
// Wheels
// ---------------------------------------------------------------------------------------------------------------

// The `docs` and `assets` of a wheel, under <name>.data/data/lib/natpy/{docs,assets}/<dist>/
// (wheel-distribution.md §3): `dist` is the wheel's own distribution, so no two installed wheels share a file.
void add_asset_files(package::WheelSpec& spec, const std::string& dist, const project::AssetFiles& files) {
    const std::string prefix = package::data_dirname(spec) + "/data/lib/natpy/";
    for (const auto& [kind, list] : {std::pair{"docs", &files.docs}, std::pair{"assets", &files.assets}}) {
        for (const project::AssetFile& asset : *list) {
            package::WheelFile file;
            file.archive_path = prefix + kind + "/" + dist + "/" + asset.dest;
            file.source = fs::path(asset.source);
            spec.files.push_back(std::move(file));
        }
    }
}

// The files `[project].license-files` lists, as they go into a wheel's `<dist-info>/licenses/`.
std::vector<package::WheelFile> ProjectRun::license_files(const std::string& dist_info) const {
    std::vector<package::WheelFile> files;
    for (const std::string& relative : model_->project.license_files) {
        package::WheelFile file;
        file.archive_path = dist_info + "/licenses/" + relative;
        file.source = fs::path(model_->root) / fs::path(relative);
        files.push_back(std::move(file));
    }
    return files;
}

// A payload wheel: the merged bundles under <name>.data/data/lib/natpy/bundles/<target>/, metadata that names the
// payload distribution and carries the license, and no dependencies (the umbrella's extra pulls it in). `variant` is
// the one the bundle was built from, or any of the group whose `flavors` the bundles are.
int ProjectRun::pack_payload_wheel(const project::ResolvedVariant& variant, const std::string& flavors,
                                   const std::vector<fs::path>& bundles) {
    package::WheelSpec spec;
    spec.generator = "natpy " + compiler_version_;
    spec.root_is_purelib = true;
    spec.tag = "py3-none-any";

    package::CoreMetadata& metadata = spec.metadata;
    metadata.name = variant.payload_dist;
    metadata.version = variant.version;
    metadata.summary = model_->project.description.empty()
                           ? "NatPy bundle of " + variant.dist + " for " + variant.target + " (" + flavors + ")"
                           : model_->project.description;
    metadata.license_expression = model_->project.license_expression;
    metadata.license = model_->project.license_text;
    metadata.license_files = model_->project.license_files;

    for (const fs::path& bundle : bundles) {
        const std::string data_prefix =
            package::data_dirname(spec) + "/data/lib/natpy/bundles/" + variant.target + "/" + utf8(bundle.filename()) + "/";
        // The walk goes through the extended-length spelling (an installed bundle is deep); every file is handed on by
        // its plain path, because the packaging code extends the paths it opens itself.
        const fs::path base = driver::extended_path(bundle);
        std::error_code ec;
        std::size_t count = 0;
        for (fs::recursive_directory_iterator it(base, ec), end; !ec && it != end; it.increment(ec)) {
            std::error_code kind;
            if (!it->is_regular_file(kind)) continue;
            const fs::path relative = it->path().lexically_relative(base);
            const std::u8string archive_relative = relative.generic_u8string();
            package::WheelFile file;
            file.archive_path =
                data_prefix + std::string(reinterpret_cast<const char*>(archive_relative.data()), archive_relative.size());
            file.source = bundle / relative;
            spec.files.push_back(std::move(file));
            ++count;
        }
        if (ec) return internal_error("cannot read the bundle " + utf8(bundle) + ": " + ec.message(), 1);
        if (count == 0) return internal_error("the bundle " + utf8(bundle) + " holds no files", 1);
    }
    add_asset_files(spec, variant.payload_dist, variant.files);
    for (package::WheelFile& file : license_files(package::dist_info_dirname(spec))) spec.files.push_back(std::move(file));

    const package::WheelResult wheel = package::write_wheel(fs::path(variant.wheel_dir), spec);
    if (!wheel.ok) return internal_error(wheel.error, 1);
    report_artifact("wheel", wheel.path);
    return 0;
}

// ---------------------------------------------------------------------------------------------------------------
// Building one variant
// ---------------------------------------------------------------------------------------------------------------

// The variant a build runs: --variant, else the default one. Empty for the base recipe of a project without variants
// (the listing calls that one build "default"), and also when several variants leave no default to pick.
std::string ProjectRun::variant_to_build() const {
    std::string name = !args_.variant.empty() ? args_.variant : model_->derived.default_variant;
    if (model_->variants.empty() && name == "default") name.clear();
    return name;
}

int ProjectRun::build_variant() {
    // --- which variant
    const std::string name = variant_to_build();
    if (name.empty() && !model_->variants.empty()) {
        return config_error({}, "the project defines several variants (" + variant_names(*model_) +
                                    ") but no 'default-variant': pass --variant <name>");
    }

    const project::ResolveOptions options = resolve_options(true);
    std::optional<project::ResolvedVariant> resolved =
        project::resolve_variant(*model_, name, args_, options, result_.diagnostics);
    if (!resolved.has_value()) return 2;
    const project::ResolvedVariant& variant = *resolved;

    const bool wheel = args_.emit == "wheel";
    const bool builds_bundle = !(variant.child.check || variant.child.compile_only);
    if (wheel && variant.emit != "library") {
        const project::VariantDecl* decl = find_variant(*model_, name);
        return config_error(decl != nullptr ? decl->pos : project::Pos{},
                            "--emit wheel needs a library variant, but variant " + squote(variant.name) + " is a " + variant.emit +
                                " (set emit = \"library\")");
    }
    if (self_exe_.empty()) {
        return internal_error("project mode starts a child natpy, but the path of the running natpy is unknown");
    }
    if (wheel && variant.publish && builds_bundle) {
        const std::optional<package::Version> version = package::parse_version(variant.version);
        if (version.has_value() && !version->is_public()) {
            warn({}, "the version " + squote(variant.version) + " has a local segment ('+...'), which a package index rejects; "
                         "publish a release version (a tag), or set publish = false on this variant");
        }
    }

    if (wheel && variant.wheel_group.has_value()) return build_wheel_group(variant);
    fs::path bundle;
    if (const int code = build_resolved(variant, &bundle); code != 0) return code;
    return wheel && builds_bundle ? pack_payload_wheel(variant, variant.flavor, {bundle}) : 0;
}

// Every variant that shares the payload wheel of `variant`, then the wheel: one that lacked a flavor its umbrella
// extras promise would install without it.
int ProjectRun::build_wheel_group(const project::ResolvedVariant& variant) {
    // Which variants those are is settled without reading a variable: a variant of another target may name an SDK this
    // machine lacks. Then all of them are resolved before the first is built.
    std::map<std::string, std::string> by_flavor;   // flavor -> variant
    for (const std::string& name : wheel_candidates(variant.name)) {
        const std::optional<project::ResolvedVariant> other =
            project::resolve_variant(*model_, name, args_, resolve_options(false), result_.diagnostics);
        if (!other.has_value()) return 2;
        if (other->emit != "library" || other->payload_dist != variant.payload_dist) continue;
        const auto [same, inserted] = by_flavor.emplace(other->flavor, other->name);
        if (!inserted) {
            return config_error(find_variant(*model_, other->name)->pos,
                                "variants " + squote(same->second) + " and " + squote(other->name) + " of the wheel " +
                                    squote(variant.payload_dist) + " both build flavor " + squote(other->flavor) +
                                    " (a flavor or target option of the command line applies to the whole "
                                    "'wheel-group'; --emit library builds one variant)");
        }
    }
    std::vector<project::ResolvedVariant> members;
    std::vector<std::string> flavors;
    for (const auto& [flavor, name] : by_flavor) {
        std::optional<project::ResolvedVariant> member =
            project::resolve_variant(*model_, name, args_, resolve_options(true), result_.diagnostics);
        if (!member.has_value()) return 2;
        members.push_back(std::move(*member));
        flavors.push_back(flavor);
    }

    std::vector<fs::path> bundles;
    for (const project::ResolvedVariant& member : members) {
        if (const int code = build_resolved(member, &bundles.emplace_back()); code != 0) return code;
    }
    if (variant.child.check || variant.child.compile_only) return 0;
    return pack_payload_wheel(variant, join(flavors, ", "), bundles);
}

// Runs the children of one variant and merges a library's backends; `*bundle` is then the merged bundle.
int ProjectRun::build_resolved(const project::ResolvedVariant& variant, fs::path* bundle) {
    const bool builds_bundle = !(variant.child.check || variant.child.compile_only);
    // --- the world the children run in
    if (!ensure_venv()) return 2;
    const std::string& venv = venv_;
    if (verbose_) {
        for (const project::RecipeUse& use : variant.recipes) {
            std::cerr << cli::decorate_log_line("recipe " + (use.dist.empty() ? use.name : use.dist + ":" + use.name) +
                                                    (use.version.empty() ? std::string() : " " + use.version) +
                                                    " from " + display(use.file),
                                                cli::terminal_style())
                      << "\n";
        }
    }
    if (!check_dependencies(variant, venv)) return 1;
    EnvList env;
    if (!prepare_environment(variant, env)) return 2;

    // --- the children
    std::vector<std::string> backend_bundles;
    if (const int code = run_children(variant, venv, env, backend_bundles); code != 0) return code;
    if (!builds_bundle) return 0;   // --check and -c write nothing to report

    if (variant.emit == "shared") {
        for (const std::string& backend : variant.backends) {
            report_artifact("shared", backend == "no_gc" ? no_gc_shared_output(variant.output) : variant.output);
        }
        return 0;
    }
    if (variant.emit != "library") {
        fs::path binary(variant.output);
        std::error_code ec;
        if (!fs::exists(driver::extended_path(binary), ec) && fs::exists(driver::extended_path(fs::path(variant.output + ".exe")), ec)) {
            binary = fs::path(variant.output + ".exe");
        }
        report_artifact("binary", binary);
        return 0;
    }

    if (const int code = merge_bundles(variant, backend_bundles, env, *bundle); code != 0) return code;
    report_artifact("bundle", *bundle);
    return 0;
}

// ---------------------------------------------------------------------------------------------------------------
// --emit-vcxproj: one Visual Studio configuration per MSVC variant and backend (visual-studio.md §4)
// ---------------------------------------------------------------------------------------------------------------

int ProjectRun::emit_visual_studio() {
    if (args_.emit == "wheel") return config_error({}, "--emit-vcxproj cannot be combined with --emit wheel");
    if (self_exe_.empty()) {
        return internal_error("project mode starts a child natpy, but the path of the running natpy is unknown");
    }
    std::error_code ec;
    const fs::path dir = fs::absolute(fs::path(args_.emit_vcxproj), ec).lexically_normal();
    const std::string project_name = model_->derived.lib_name;

    std::vector<std::string> names;
    if (!args_.variant.empty()) {
        names.push_back(args_.variant);
    } else if (model_->variants.empty()) {
        names.push_back("");
    } else {
        for (const project::VariantDecl& decl : model_->variants) names.push_back(decl.name);
    }

    std::vector<std::string> configurations;
    for (const std::string& name : names) {
        std::optional<project::ResolvedVariant> resolved =
            project::resolve_variant(*model_, name, args_, resolve_options(true), result_.diagnostics);
        if (!resolved.has_value()) return 2;
        project::ResolvedVariant& variant = *resolved;
        if (variant.child.windows_toolchain != "msvc" && variant.child.windows_toolchain != "clang-cl") {
            // Only the MSVC and clang-cl variants have a Visual Studio configuration.
            if (args_.variant.empty()) continue;
            const project::VariantDecl* decl = find_variant(*model_, name);
            return config_error(decl != nullptr ? decl->pos : project::Pos{},
                                "--emit-vcxproj writes an MSVC project, but variant " + squote(variant.name) +
                                    " does not build with MSVC or clang-cl (set windows-toolchain = \"msvc\" or "
                                    "\"clang-cl\")");
        }
        if (!ensure_venv()) return 2;
        if (!check_dependencies(variant, venv_)) return 1;
        // vcvars is the compiler environment of a build natpy runs itself; MSBuild sets up its own toolset.
        variant.vcvars.clear();
        EnvList env;
        if (!prepare_environment(variant, env)) return 2;

        const project::ResolvedVariant::VisualStudio& vs = variant.visual_studio;
        const std::size_t backend_count = variant.backends.empty() ? 1 : variant.backends.size();
        std::string failure;
        const auto customize = [&](cli::ParsedArgs& child, const std::string& backend) {
            const std::string config = backend_count > 1 ? variant.name + "-" + backend : variant.name;
            configurations.push_back(config);

            // The command the project's build reruns: this one, narrowed to the configuration being built.
            cli::ParsedArgs regen = args_;
            const auto regen_set = [&regen](const char* option) { regen.given.insert(option); };
            regen.project = pyproject_;
            regen_set("project");
            if (!name.empty()) {
                regen.variant = name;
                regen_set("variant");
            }
            regen.vs_backend = backend;
            regen_set("vs_backend");
            regen.emit_vcxproj = dir.string();
            regen_set("emit_vcxproj");
            regen.error_format = "msvc";
            regen_set("error_format");
            regen.color = cli::ParsedArgs().color;  // the Visual Studio output window shows plain text
            regen.given.erase("color");
            const fs::path regen_rsp = dir / "natpy" / (config + ".regen.rsp");
            try {
                codegen::write_if_changed(regen_rsp.string(), cli::format_response_file(cli::to_argv(regen)));
            } catch (const std::exception& e) {
                failure = std::string("cannot write ") + utf8(regen_rsp) + ": " + e.what();
            }

            const auto set = [&child](const char* option) { child.given.insert(option); };
            const auto pick = [&](const char* option, const std::string& cli_value, const std::string& key_value) {
                return args_.given.count(option) != 0 ? cli_value : key_value;
            };
            child.emit_vcxproj = dir.string();
            set("emit_vcxproj");
            child.vs_config_name = config;
            set("vs_config_name");
            child.vs_project_name = project_name;
            set("vs_project_name");
            child.vs_regen = regen_rsp.string();
            set("vs_regen");
            child.vs_version = pick("vs_version", args_.vs_version, vs.version.empty() ? "auto" : vs.version);
            set("vs_version");
            if (const std::string platform = pick("vs_platform", args_.vs_platform, vs.platform); !platform.empty()) {
                child.vs_platform = platform;
                set("vs_platform");
            }
            child.vs_debug_dir = pick("vs_debug_dir", args_.vs_debug_dir,
                                      vs.working_dir.empty() ? variant.work_dir : vs.working_dir);
            set("vs_debug_dir");
            if (const std::string debug_args = pick("vs_debug_args", args_.vs_debug_args, vs.args); !debug_args.empty()) {
                child.vs_debug_args = debug_args;
                set("vs_debug_args");
            }
            child.vs_debug_env.clear();
            for (const auto& [var, value] : env) child.vs_debug_env.push_back(var + "=" + value);
            for (const auto& [var, value] : vs.env) child.vs_debug_env.push_back(var + "=" + value);
            child.vs_debug_env.insert(child.vs_debug_env.end(), args_.vs_debug_env.begin(), args_.vs_debug_env.end());
            if (!child.vs_debug_env.empty()) set("vs_debug_env");
            if (const std::string game = pick("vs_game_config", args_.vs_game_config, vs.game_config); !game.empty()) {
                child.vs_game_config = game;
                set("vs_game_config");
            }
            if (const std::string edition = pick("vs_gdk_edition", args_.vs_gdk_edition, vs.gdk_edition);
                !edition.empty()) {
                child.vs_gdk_edition = edition;
                set("vs_gdk_edition");
            }
        };
        std::vector<std::string> unused_bundles;
        if (const int code = run_children(variant, venv_, env, unused_bundles, customize); code != 0) return code;
        if (!failure.empty()) return internal_error(failure, 1);
    }
    if (configurations.empty()) {
        return config_error({}, "--emit-vcxproj writes an MSVC project, but no variant builds with MSVC or clang-cl "
                                "(set windows-toolchain = \"msvc\" or \"clang-cl\")");
    }
    // A full generation also forgets the configurations of variants that are gone.
    if (args_.variant.empty() && args_.vs_backend.empty()) {
        const std::string error = backend::vs::render_project_dir(dir.string(), project_name, configurations);
        if (!error.empty()) return internal_error(error, 1);
    }
    report_artifact("project", dir / (project_name + ".vcxproj"));
    return 0;
}

// ---------------------------------------------------------------------------------------------------------------
// The umbrella wheel
// ---------------------------------------------------------------------------------------------------------------

int ProjectRun::emit_umbrella() {
    const project::ResolveOptions options = resolve_options(false);   // metadata only: no SDKs needed
    const std::optional<std::vector<project::ResolvedVariant>> all =
        project::resolve_all_variants(*model_, args_, options, result_.diagnostics);
    if (!all.has_value()) return 2;

    std::vector<const project::ResolvedVariant*> libraries;
    std::vector<const project::ResolvedVariant*> published;
    for (const project::ResolvedVariant& variant : *all) {
        if (variant.emit != "library") continue;
        libraries.push_back(&variant);
        if (variant.publish) published.push_back(&variant);
    }
    if (libraries.empty()) {
        return config_error({}, "--emit umbrella-wheel needs a library project: no variant has emit = \"library\"");
    }
    if (args_.check) return 0;   // nothing is built for an umbrella, so there is nothing more to check

    const project::ResolvedVariant& first = *libraries.front();
    if (first.version.empty()) {
        return config_error(model_->project.pos, "the library has no version: set 'version' in [project], or pass --lib-version");
    }
    const std::optional<package::Version> parsed_version = package::parse_version(first.version);
    if (!published.empty() && parsed_version.has_value() && !parsed_version->is_public()) {
        warn({}, "the version " + squote(first.version) + " has a local segment ('+...'), which a package index rejects; "
                     "publish a release version (a tag)");
    }

    // The stdlib is a dependency unless every library variant builds without it.
    const auto uses_stdlib = [](const project::ResolvedVariant& variant) { return !variant.child.no_stdlib; };
    const std::vector<const project::ResolvedVariant*>& judged = published.empty() ? libraries : published;
    const bool needs_stdlib = std::any_of(judged.begin(), judged.end(), [&](const auto* variant) { return uses_stdlib(*variant); });

    package::WheelSpec spec;
    spec.generator = "natpy " + compiler_version_;
    spec.root_is_purelib = true;
    spec.tag = "py3-none-any";
    const project::ProjectMetadata& meta = model_->project;
    package::CoreMetadata& metadata = spec.metadata;
    metadata.name = first.dist;
    metadata.version = first.version;
    metadata.summary = meta.description;
    metadata.keywords = meta.keywords;
    metadata.authors = meta.authors;
    metadata.maintainers = meta.maintainers;
    metadata.license_expression = meta.license_expression;
    metadata.license = meta.license_text;
    metadata.license_files = meta.license_files;
    metadata.classifiers = meta.classifiers;
    metadata.project_urls = meta.urls;
    if (!meta.readme_file.empty()) {
        const std::optional<std::string> readme = read_file(fs::path(model_->root) / fs::path(meta.readme_file));
        if (!readme.has_value()) return config_error(meta.pos, "cannot read the readme " + squote(meta.readme_file));
        metadata.description = *readme;
        metadata.description_content_type = meta.readme_content_type;
    }

    const auto parse_all = [&](const std::vector<project::Text>& texts, std::vector<package::Requirement>& out) {
        bool ok = true;
        for (const project::Text& text : texts) {
            std::string error;
            if (std::optional<package::Requirement> requirement = package::parse_requirement(text.value, &error)) {
                out.push_back(std::move(*requirement));
            } else {
                config_error(text.pos, error);
                ok = false;
            }
        }
        return ok;
    };

    // Unconditional: the project's own dependencies as written, and the stdlib at natpy's version.
    std::vector<package::Requirement> dependencies;
    if (!parse_all(meta.dependencies, dependencies)) return 2;
    metadata.requires_dist = dependencies;
    if (needs_stdlib) {
        package::Requirement stdlib;
        stdlib.name = "natpy-stdlib";
        stdlib.specifier = "==" + compiler_version_;
        metadata.requires_dist.push_back(std::move(stdlib));
    }

    std::set<std::string> plain;
    if (model_->plain_dependencies.has()) {
        for (const project::Text& entry : *model_->plain_dependencies.value) plain.insert(package::normalize_name(entry.value));
    }

    // One extra per target of the published library variants: its payloads, the stdlib's extra, the same extra of
    // every NatPy dependency, then whatever the project itself lists under that extra. Then one extra per variant,
    // `<extra>-<flavor>`, that selects a single flavor: its payload, the stdlib's extra of the same name and the
    // same-named extra of every NatPy dependency (a dependency must publish that flavor for that target; the project's
    // own optional-dependencies are not merged into it).
    std::map<std::string, std::vector<const project::ResolvedVariant*>> by_extra;
    for (const project::ResolvedVariant* variant : published) by_extra[variant->extra].push_back(variant);

    struct MarkerTarget {
        std::string target, extra;
        std::vector<std::string> flavors, dists;
    };
    std::vector<MarkerTarget> marker_targets;
    for (auto& [extra, variants] : by_extra) {
        std::sort(variants.begin(), variants.end(), [](const auto* a, const auto* b) { return a->flavor < b->flavor; });
        package::CoreMetadata::ExtraGroup group;
        group.extra = extra;
        MarkerTarget marker_target{variants.front()->target, extra, {}, {}};
        bool group_uses_stdlib = false;
        for (const project::ResolvedVariant* variant : variants) {
            if (std::find(marker_target.dists.begin(), marker_target.dists.end(), variant->payload_dist) ==
                marker_target.dists.end()) {
                package::Requirement payload;
                payload.name = variant->payload_dist;
                payload.specifier = "==" + variant->version;
                group.requires_dist.push_back(std::move(payload));
            }
            marker_target.flavors.push_back(variant->flavor);
            marker_target.dists.push_back(variant->payload_dist);
            group_uses_stdlib = group_uses_stdlib || uses_stdlib(*variant);
        }
        if (group_uses_stdlib) {
            package::Requirement stdlib;
            stdlib.name = "natpy-stdlib";
            stdlib.extras = {extra};
            stdlib.specifier = "==" + compiler_version_;
            group.requires_dist.push_back(std::move(stdlib));
        }
        for (const package::Requirement& dependency : dependencies) {
            if (plain.count(package::normalize_name(dependency.name)) == 0) {
                group.requires_dist.push_back(package::add_extra(dependency, extra));
            }
        }
        for (const project::OptionalDependencyGroup& own : meta.optional_dependencies) {
            if (package::normalize_extra(own.extra) == extra && !parse_all(own.requirements, group.requires_dist)) return 2;
        }
        metadata.extras.push_back(std::move(group));
        marker_targets.push_back(std::move(marker_target));

        for (const project::ResolvedVariant* variant : variants) {
            package::CoreMetadata::ExtraGroup flavor_group;
            flavor_group.extra = variant->flavor_extra;
            package::Requirement payload;
            payload.name = variant->payload_dist;
            payload.specifier = "==" + variant->version;
            flavor_group.requires_dist.push_back(std::move(payload));
            if (uses_stdlib(*variant)) {
                package::Requirement stdlib;
                stdlib.name = "natpy-stdlib";
                stdlib.extras = {variant->flavor_extra};
                stdlib.specifier = "==" + compiler_version_;
                flavor_group.requires_dist.push_back(std::move(stdlib));
            }
            for (const package::Requirement& dependency : dependencies) {
                if (plain.count(package::normalize_name(dependency.name)) == 0) {
                    flavor_group.requires_dist.push_back(package::add_extra(dependency, variant->flavor_extra));
                }
            }
            metadata.extras.push_back(std::move(flavor_group));
        }
    }
    for (const project::OptionalDependencyGroup& own : meta.optional_dependencies) {
        if (by_extra.count(package::normalize_extra(own.extra)) != 0) continue;
        package::CoreMetadata::ExtraGroup group;
        group.extra = package::normalize_extra(own.extra);
        if (!parse_all(own.requirements, group.requires_dist)) return 2;
        metadata.extras.push_back(std::move(group));
    }

    // The marker tells a build in an environment that this library is a NatPy library, for which targets, and which
    // recipes it publishes (the recipe file holds them).
    const std::vector<project::PublishedRecipe> published_recipes = project::published_recipes(*model_);
    std::vector<std::string> recipe_names;
    for (const project::PublishedRecipe& recipe : published_recipes) recipe_names.push_back(recipe.name);
    std::string marker = "{\"schema_version\":1,\"dist\":" + json::json_quote(first.dist) + ",\"version\":" +
                         json::json_quote(first.version) + ",\"lib_name\":" + json::json_quote(first.lib_name) +
                         ",\"natpy_version\":" + json::json_quote(compiler_version_) + ",\"targets\":[";
    for (std::size_t i = 0; i < marker_targets.size(); ++i) {
        if (i != 0) marker += ',';
        marker += "{\"target\":" + json::json_quote(marker_targets[i].target) + ",\"extra\":" +
                  json::json_quote(marker_targets[i].extra) + ",\"flavors\":" + json_array(marker_targets[i].flavors) +
                  ",\"dists\":" + json_array(marker_targets[i].dists) + "}";
    }
    marker += "],\"recipes\":" + json_array(recipe_names) + "}";
    package::WheelFile marker_file;
    marker_file.archive_path = package::data_dirname(spec) + "/data/lib/natpy/dists/" + first.dist + ".json";
    marker_file.contents = marker + "\n";
    spec.files.push_back(std::move(marker_file));
    if (!published_recipes.empty()) {
        package::WheelFile recipe_file;
        recipe_file.archive_path = package::data_dirname(spec) + "/data/lib/natpy/recipes/" + first.dist + ".toml";
        recipe_file.contents =
            project::render_recipe_file({first.dist, first.version, compiler_version_}, published_recipes);
        spec.files.push_back(std::move(recipe_file));
    }
    add_asset_files(spec, first.dist, model_->files);
    for (package::WheelFile& file : license_files(package::dist_info_dirname(spec))) spec.files.push_back(std::move(file));

    const package::WheelResult wheel = package::write_wheel(fs::path(first.wheel_dir), spec);
    if (!wheel.ok) return internal_error(wheel.error, 1);
    report_artifact("wheel", wheel.path);
    return 0;
}

}  // namespace

driver::RunResult run(const std::string& pyproject, const cli::ParsedArgs& args, const cli::Config& config,
                      const std::string& self_exe) {
    return ProjectRun(pyproject, args, config, self_exe).execute();
}

}  // namespace natpy::project_mode
