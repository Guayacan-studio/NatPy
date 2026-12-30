// project_mode.cpp -- see project_mode.h and docs/04-compiler-internals/project-config.md.
//
//   * select_project: which invocations are project-mode ones (project-config.md section 2).
//   * ProjectRun: everything `run` does. `--list-variants` (section 8); a variant build (section 6.2): the virtual
//     environment and its dependency checks (section 9), the build environment (section 5.4), one child natpy per
//     memory-model backend, the merge of a library's backends; and the wheels (wheel-distribution.md): the payload
//     wheel of a built library variant and the metadata-only umbrella wheel.

#include "project_mode.h"

#include <algorithm>
#include <cerrno>
#include <filesystem>
#include <fstream>
#include <functional>
#include <iostream>
#include <map>
#include <optional>
#include <set>
#include <string>
#include <string_view>
#include <system_error>
#include <utility>
#include <vector>

#include "../backend/process.h"
#include "../backend/vcxproj.h"
#include "../cli/terminal.h"
#include "../diagnostics/diagnostic.h"
#include "../diagnostics/render.h"
#include "../driver/atomic_file.h"
#include "../driver/bundle_search.h"
#include "../driver/flavor.h"
#include "../driver/long_path.h"
#include "../driver/native_build.h"
#include "../frontend/json.h"
#include "../package/pep.h"
#include "../package/wheel.h"
#include "build_environment.h"
#include "files.h"
#include "git_version.h"
#include "installed_docs.h"
#include "project_wheels.h"
#include "pyproject.h"
#include "umbrella_marker.h"

namespace natpy::project_mode {

namespace fs = std::filesystem;
namespace json = natpy::frontend::json;

using diagnostics::Severity;
using diagnostics::Stage;
using project::dir_exists;
using project::EnvList;
using project::file_exists;
using project::find_variant;
using project::json_array;
using project::utf8;

namespace {

// The no_gc build of a shared variant: both backends' libraries may be deployed into one directory, so the no_gc one
// carries `_no_gc` before its extension, as natpy names it by default (shared-libraries.md §3b).
std::string no_gc_shared_output(const std::string& output) {
    const fs::path path(output);
    return (path.parent_path() / (path.stem().string() + "_no_gc" + path.extension().string())).string();
}

// ---------------------------------------------------------------------------------------------------------------
// Small helpers
// ---------------------------------------------------------------------------------------------------------------

// The project model keeps paths in the spelling `fs::path::string()` gives; JSON documents and messages carry UTF-8.
std::string display(const std::string& path) { return utf8(fs::path(path)); }

std::string join(const std::vector<std::string>& items, std::string_view separator) {
    std::string out;
    for (std::size_t i = 0; i < items.size(); ++i) {
        if (i != 0) out += separator;
        out += items[i];
    }
    return out;
}

std::string squote(std::string_view text) { return "'" + std::string(text) + "'"; }

std::string json_optional(const project::Setting<std::string>& setting) {
    return setting.has() ? json::json_quote(*setting.value) : std::string("null");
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
    fs::path path(argument);
    if (dir_exists(path)) path /= "pyproject.toml";
    return file_exists(path) ? fs::absolute(path).lexically_normal().string() : std::string();
}

// What is wrong with a pyproject.toml that declares_tool_natpy turned down.
std::string not_a_project(const std::string& syntax_error) {
    return syntax_error.empty() ? " declares no [tool.natpy] table" : " is not valid TOML (" + syntax_error + ")";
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
        const std::string file = project::find_project_file(project::current_directory());
        if (file.empty()) return std::nullopt;
        std::string syntax_error;
        if (!project::declares_tool_natpy(file, syntax_error)) {
            std::cerr << cli::status_line("note: " + file + not_a_project(syntax_error) +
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
        const std::string file = explicit_project_file(args.project);
        if (file.empty()) {
            usage_error = "--project " + squote(args.project) + " is neither a pyproject.toml nor a directory holding one";
            return std::nullopt;
        }
        // A file without [tool.natpy] or with a TOML syntax error is reported by `run`, at its position.
        return file;
    }

    const std::string cwd = project::current_directory();
    const std::string file = project::find_project_file(cwd);
    if (file.empty()) {
        usage_error = selected_by + " needs a NatPy project, but there is no pyproject.toml at or above " + cwd;
        return std::nullopt;
    }
    std::string syntax_error;
    if (!project::declares_tool_natpy(file, syntax_error)) {
        usage_error = selected_by + " needs a NatPy project, but " + file + not_a_project(syntax_error);
        return std::nullopt;
    }
    return file;
}

namespace {

// ---------------------------------------------------------------------------------------------------------------
// --list-variants (project-config.md section 8)
// ---------------------------------------------------------------------------------------------------------------

std::string list_variants_document(const project::ProjectFile& model,
                                   const std::vector<project::ResolvedVariant>& variants,
                                   const std::string& natpy_version) {
    std::string version;
    const std::string& lib_name = variants.front().lib_name;   // there is always one: the base recipe without variants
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
        const std::string linkage = variant.emit == "shared" && !cli::self_contained_shared_library(variant.target)
                                        ? std::string("shared")
                                        : variant.child.linkage;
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
        result_.exit_code = run_all();
        return std::move(result_);
    }

private:
    // --- diagnostics -----------------------------------------------------------------------------------------
    // A problem in the project file: exit 2, pointing at `pos` in pyproject.toml.
    int config_error(project::Pos pos, std::string message) {
        result_.diagnostics.push_back(
            project::config_diagnostic(Severity::Error, model_->file_of(pos), pos, std::move(message)));
        return 2;
    }
    // A problem in what the project needs rather than in what it says (a library that is not installed): exit 1.
    int resolve_error(project::Pos pos, std::string message) {
        result_.diagnostics.push_back(
            project::config_diagnostic(Severity::Error, model_->file_of(pos), pos, std::move(message)));
        result_.diagnostics.back().stage = Stage::Resolve;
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
    void warn_local_version(const std::string& version, const std::string& advice);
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
    int spawn(const std::vector<std::string>& argv, const EnvList& env, const std::string& cwd);
    // Appends the --color the user gave, if any, to a child natpy's command line.
    void append_color(std::vector<std::string>& argv) const;
    int pack_payload_wheel(const project::ResolvedVariant& variant, const std::string& flavors,
                           const std::vector<fs::path>& bundles);
    int write_wheel(const std::string& directory, const package::WheelSpec& spec);
    void report_artifact(const char* kind, const fs::path& path);
    void report_failure(const std::string& message);

    std::vector<std::string> wheel_candidates(const std::string& variant_name) const;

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

// The variants that can share the payload wheel of `variant_name`: the published ones of its `wheel-group`, whatever
// their target; just itself when it is in none.
std::vector<std::string> ProjectRun::wheel_candidates(const std::string& variant_name) const {
    const auto group_of = [this](const std::string& name) {
        std::optional<std::string> group;
        bool publish = true;
        for (const project::VariantDecl* link : project::inheritance_chain(*model_, find_variant(*model_, name))) {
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
// `inherits` chain and the variant. The base recipe's own build has no variant layers.
template <typename Value>
project::Pos ProjectRun::key_position(const std::string& variant_name,
                                      project::Setting<Value> project::BuildSettings::*member) const {
    project::Pos pos = (model_->base.*member).pos;
    for (const project::RecipeDecl* recipe : project::variant_recipes(*model_, variant_name)) {
        if ((recipe->settings.*member).has()) pos = (recipe->settings.*member).pos;
    }
    for (const project::VariantDecl* layer : project::inheritance_chain(*model_, find_variant(*model_, variant_name))) {
        if ((layer->settings.*member).has()) pos = (layer->settings.*member).pos;
    }
    return pos;
}

// After an error inside a recipe file: a note at the reference in the project that brought the recipe into the variant.
void ProjectRun::note_recipe_source(project::Pos pos, const std::string& variant_name) {
    if (pos.source == 0) return;
    const project::Setting<std::string>& recipe = *project::effective_recipe(*model_, find_variant(*model_, variant_name));
    result_.diagnostics.push_back(project::config_diagnostic(
        Severity::Note, model_->file_of(recipe.pos), recipe.pos,
        "the recipe " + squote(*recipe.value) + " is inherited by variant " + squote(variant_name)));
}

// The environment every child of the variant is started with (build_environment.h).
bool ProjectRun::prepare_environment(const project::ResolvedVariant& variant, EnvList& env) {
    const std::map<std::string, project::Pos> positions = {
        {"vcvars", key_position(variant.name, &project::BuildSettings::vcvars)},
        {"env-script", key_position(variant.name, &project::BuildSettings::env_script)}};
    project::BuildEnvironment built = project::build_environment(variant, backend::this_host(), verbose_);
    if (!built.warning.empty()) warn(positions.at("vcvars"), built.warning);
    if (!built.failed_key.empty()) {
        const project::Pos at = positions.at(built.failed_key);
        config_error(at, built.failed_key + ": " + built.error);
        note_recipe_source(at, variant.name);
        return false;
    }
    env = std::move(built.variables);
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
        const std::optional<project::UmbrellaMarker> marker = project::read_marker(marker_file, error);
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
    std::set<std::string> skipped;   // the plain dependencies, then every one already listed
    for (const project::Text& entry : model_->plain_dependencies.value.value_or(std::vector<project::Text>())) {
        skipped.insert(package::normalize_name(entry.value));
    }
    struct Wanted {
        std::string dist;
        project::Pos pos;
        bool stdlib = false;
    };
    std::vector<Wanted> wanted;
    for (const project::Text& entry : model_->project.dependencies) {
        const std::string dist = package::normalize_name(project::requirement_of(entry).name);
        if (skipped.insert(dist).second) wanted.push_back({dist, entry.pos});
    }
    if (venv.empty()) {
        for (const Wanted& item : wanted) {
            resolve_error(item.pos, item.dist + " is not installed (or not a NatPy library): no virtual environment was found "
                                               "(--venv, the 'venv' key, UV_PROJECT_ENVIRONMENT, <project>/.venv, VIRTUAL_ENV); "
                                               "run `uv sync`, or list it in `plain-dependencies`");
        }
        return wanted.empty();
    }

    const fs::path natpy_dir = fs::path(venv) / "lib" / "natpy";
    const fs::path bundles_dir = natpy_dir / "bundles" / variant.target;
    diagnostics::DiagnosticSink ignored;   // an unreadable bundle is for the child to report
    const std::vector<driver::BundleCandidate> installed = driver::scan_bundle_dir(bundles_dir.string(), ignored);
    const auto holds_stdlib = [](const std::vector<driver::BundleCandidate>& bundles) {
        return std::any_of(bundles.begin(), bundles.end(),
                           [](const driver::BundleCandidate& bundle) { return bundle.name == "natpy_stdlib"; });
    };
    const bool host_target =
        variant.target == driver::host_triple(backend::windows_toolchain_from_name(variant.child.windows_toolchain));
    if (!variant.child.no_stdlib && !host_target && file_exists(natpy_dir / "dists" / "natpy-stdlib.json") &&
        !holds_stdlib(installed) &&
        std::none_of(variant.child.lib_search.begin(), variant.child.lib_search.end(),
                     [&](const std::string& dir) { return holds_stdlib(driver::scan_bundle_dir(dir, ignored)); })) {
        wanted.push_back({"natpy-stdlib", project::Pos{}, true});
    }

    // Why `item` cannot serve the variant; "" when it can.
    const auto problem_of = [&](const Wanted& item) -> std::string {
        const std::string& dist = item.dist;
        const fs::path marker_file = natpy_dir / "dists" / (dist + ".json");
        if (!file_exists(marker_file)) {
            return dist + " is not installed (or not a NatPy library): run `uv sync`, or list it in `plain-dependencies`";
        }
        std::string error;
        const std::optional<project::UmbrellaMarker> marker = project::read_marker(marker_file, error);
        if (!marker.has_value()) {
            return dist + ": " + error + "; reinstall it (run `uv sync --reinstall-package " + dist + "`)";
        }
        // The requirement that would install the library for this target; the stdlib's extra is reached through
        // natpy-compiler.
        const std::string spelled = (item.stdlib ? "natpy-compiler" : dist) + "[" + variant.extra + "]";
        const std::string publisher = dist + (marker->version.empty() ? "" : " " + marker->version) + " publishes ";
        const project::UmbrellaMarker::Target* target = marker->find_target(variant.target);
        if (target == nullptr) {
            std::vector<std::string> targets;
            for (const project::UmbrellaMarker::Target& published : marker->targets) targets.push_back(published.target);
            return spelled + " is not available: " + publisher + (targets.empty() ? "no target" : join(targets, ", ")) +
                   " but not " + squote(variant.target) + "; build a target it publishes, or use a release that publishes " +
                   squote(variant.target);
        }
        // The flavor this build links from the dependency: the consumer's own unless `--stdlib-flavor` (the stdlib) or
        // a `lib-flavor` entry (a library, by bundle name, else every searched bundle) says otherwise.
        std::string flavor = variant.flavor;
        if (item.stdlib) {
            if (!variant.child.stdlib_flavor.empty()) flavor = variant.child.stdlib_flavor;
        } else {
            for (const cli::LibFlavor& choice : variant.child.lib_flavors) {
                if (choice.lib.empty() || choice.lib == marker->lib_name) flavor = choice.flavor;
            }
        }
        if (!target->flavors.empty() &&
            std::find(target->flavors.begin(), target->flavors.end(), flavor) == target->flavors.end()) {
            return spelled + " is not available at flavor " + squote(flavor) + ": " + publisher + squote(variant.target) +
                   " at " + join(target->flavors, ", ") + ", but not " + flavor +
                   "; build with a flavor it publishes (-O, lto, sanitize), or use a release that publishes " + flavor;
        }
        if (std::any_of(installed.begin(), installed.end(), [&](const driver::BundleCandidate& bundle) {
                return package::normalize_name(bundle.distribution) == dist || bundle.name == marker->lib_name;
            })) {
            return {};
        }
        return spelled + " is not installed: " + publisher + squote(variant.target) + " but no bundle of it is in " +
               utf8(bundles_dir) + "; " +
               (variant.uv_sync_args.empty() ? "add " + spelled + " to your dependencies and run `uv sync`"
                                             : "run `uv sync --extra " + variant.uv_sync_args.back() + "`");
    };
    bool ok = true;
    for (const Wanted& item : wanted) {
        const std::string problem = problem_of(item);
        if (problem.empty()) continue;
        resolve_error(item.pos, problem);
        ok = false;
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

// Runs a child natpy and returns the exit code the run ends with when it fails.
int ProjectRun::spawn(const std::vector<std::string>& argv, const EnvList& env, const std::string& cwd) {
    if (verbose_) {
        const cli::Style& style = cli::terminal_style();
        std::cerr << cli::decorate_log_line("running: " + backend::format_command_line(argv), style) << "\n";
        std::cerr << cli::decorate_log_line("  in " + cwd, style) << "\n";
        for (const auto& [name, value] : env) {
            std::cerr << cli::decorate_log_line("  env " + name + "=" + value, style) << "\n";
        }
    }
    backend::ProcessOptions options;
    options.capture_output = false;   // the child's diagnostics and progress reach the user as they are printed
    options.env = env;
    options.cwd = cwd;
    const backend::ProcessResult ran = backend::run_process(argv, options);
    if (ran.spawn_error.empty()) return ran.exit_code;
    return internal_error("cannot start the child natpy " + squote(self_exe_) + ": " + ran.spawn_error);
}

// What failed, after a child that reported why.
void ProjectRun::report_failure(const std::string& message) {
    if (json_) {
        result_.diagnostics.emplace_back(Severity::Note, Stage::Internal, message);
    } else {
        std::cerr << cli::status_line(message, cli::Tone::Error, cli::terminal_style()) << "\n";
    }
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
    std::vector<std::string> backends = variant.backends;
    if (single_child) backends.resize(1);

    for (const std::string& backend : backends) {
        if (customize && !args_.vs_backend.empty() && backend != args_.vs_backend) continue;
        const fs::path dir = fs::path(variant.build_dir) / backend;
        std::error_code ec;
        fs::create_directories(driver::extended_path(dir), ec);
        if (ec) return internal_error("cannot create " + utf8(dir) + ": " + ec.message(), 1);

        // A bundle left by an earlier build must never be mistaken for this one's.
        const std::vector<fs::directory_entry> earlier = driver::directory_entries(dir, ec);
        if (ec) return internal_error("cannot read " + utf8(dir) + ": " + ec.message(), 1);
        for (const fs::directory_entry& entry : earlier) {
            if (entry.path().extension() != ".natpylib") continue;
            fs::remove_all(entry.path(), ec);
            if (ec) return internal_error("cannot remove the stale bundle " + utf8(entry.path()) + ": " + ec.message(), 1);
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
        if (!library) fs::create_directories(driver::extended_path(fs::path(variant.output).parent_path()), ec);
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
        if (const int code = spawn(child_argv, env, variant.work_dir); code != 0) {
            const std::string replay = "variant " + variant.name + " backend " + backend + " failed (exit " +
                                       std::to_string(code) + "); replay: natpy @" + rsp.string();
            report_failure(replay);
            return code;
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
            if (!dir_exists(bundle)) {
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
    const int code = spawn(argv, env, variant.work_dir);
    if (code != 0) {
        report_failure("variant " + variant.name + " failed to merge its backends (exit " + std::to_string(code) + ")");
    }
    return code;
}

// ---------------------------------------------------------------------------------------------------------------
// Wheels
// ---------------------------------------------------------------------------------------------------------------

int ProjectRun::write_wheel(const std::string& directory, const package::WheelSpec& spec) {
    const package::WheelResult wheel = package::write_wheel(fs::path(directory), spec);
    if (!wheel.ok) return internal_error(wheel.error, 1);
    report_artifact("wheel", wheel.path);
    return 0;
}

// `variant` is the one the bundle was built from, or any of the group whose `flavors` the bundles are.
int ProjectRun::pack_payload_wheel(const project::ResolvedVariant& variant, const std::string& flavors,
                                   const std::vector<fs::path>& bundles) {
    std::string error;
    const package::WheelSpec spec = project::payload_wheel(*model_, variant, flavors, bundles, compiler_version_, error);
    return error.empty() ? write_wheel(variant.wheel_dir, spec) : internal_error(error, 1);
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

void ProjectRun::warn_local_version(const std::string& version, const std::string& advice) {
    if (package::parse_version(version)->is_public()) return;   // a resolved version is a valid one
    warn({}, "the version " + squote(version) + " has a local segment ('+...'), which a package index rejects; publish a "
                 "release version (a tag)" + advice);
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

    const bool wheel = args_.emit == "wheel";   // so -c was not given
    if (wheel && variant.emit != "library") {
        const project::VariantDecl* decl = find_variant(*model_, name);
        return config_error(decl != nullptr ? decl->pos : project::Pos{},
                            "--emit wheel needs a library variant, but variant " + squote(variant.name) + " is a " + variant.emit +
                                " (set emit = \"library\")");
    }
    if (wheel && variant.publish && !variant.child.check) {
        warn_local_version(variant.version, ", or set publish = false on this variant");
    }

    if (wheel && variant.wheel_group.has_value()) return build_wheel_group(variant);
    fs::path bundle;
    if (const int code = build_resolved(variant, &bundle); code != 0) return code;
    return wheel && !variant.child.check ? pack_payload_wheel(variant, variant.flavor, {bundle}) : 0;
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
    if (variant.child.check) return 0;
    return pack_payload_wheel(variant, join(flavors, ", "), bundles);
}

// Runs the children of one variant and merges a library's backends; `*bundle` is then the merged bundle.
int ProjectRun::build_resolved(const project::ResolvedVariant& variant, fs::path* bundle) {
    const bool builds_bundle = !(variant.child.check || variant.child.compile_only);
    // --- the world the children run in; the key that names the environment was expanded when the variant was resolved,
    // so finding it cannot fail here
    ensure_venv();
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
        // A Windows linker adds the suffix an `output` lacks.
        const bool suffixed = !file_exists(variant.output) && file_exists(variant.output + ".exe");
        report_artifact("binary", variant.output + (suffixed ? ".exe" : ""));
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
    const fs::path dir = fs::absolute(fs::path(args_.emit_vcxproj)).lexically_normal();
    const std::string project_name = model_->derived.lib_name;

    std::vector<std::string> names;
    if (!args_.variant.empty()) {
        names.push_back(variant_to_build());
    } else if (model_->variants.empty()) {
        names.push_back("");
    } else {
        for (const project::VariantDecl& decl : model_->variants) names.push_back(decl.name);
    }

    std::vector<std::string> configurations;
    std::string failure;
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
        ensure_venv();
        if (!check_dependencies(variant, venv_)) return 1;
        // vcvars is the compiler environment of a build natpy runs itself; MSBuild sets up its own toolset.
        variant.vcvars.clear();
        EnvList env;
        if (!prepare_environment(variant, env)) return 2;

        const project::ResolvedVariant::VisualStudio& vs = variant.visual_studio;
        const auto customize = [&](cli::ParsedArgs& child, const std::string& backend) {
            const std::string config = variant.backends.size() > 1 ? variant.name + "-" + backend : variant.name;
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
            if (!driver::update_file(regen_rsp, cli::format_response_file(cli::to_argv(regen)))) {
                failure = "cannot write " + utf8(regen_rsp) + ": " + std::generic_category().message(errno);
            }

            const auto set = [&child](const char* option) { child.given.insert(option); };
            // The command line's value, else the project key's; an empty one leaves the child's default.
            const auto pick = [&](const char* option, std::string cli::ParsedArgs::*member, const std::string& key_value) {
                const std::string& value = args_.given.count(option) != 0 ? args_.*member : key_value;
                if (value.empty()) return;
                child.*member = value;
                set(option);
            };
            child.emit_vcxproj = dir.string();
            set("emit_vcxproj");
            child.vs_config_name = config;
            set("vs_config_name");
            child.vs_project_name = project_name;
            set("vs_project_name");
            child.vs_regen = regen_rsp.string();
            set("vs_regen");
            pick("vs_version", &cli::ParsedArgs::vs_version, vs.version);
            pick("vs_platform", &cli::ParsedArgs::vs_platform, vs.platform);
            pick("vs_debug_dir", &cli::ParsedArgs::vs_debug_dir, vs.working_dir.empty() ? variant.work_dir : vs.working_dir);
            pick("vs_debug_args", &cli::ParsedArgs::vs_debug_args, vs.args);
            pick("vs_game_config", &cli::ParsedArgs::vs_game_config, vs.game_config);
            pick("vs_gdk_edition", &cli::ParsedArgs::vs_gdk_edition, vs.gdk_edition);
            child.vs_debug_env.clear();
            for (const auto& [var, value] : env) child.vs_debug_env.push_back(var + "=" + value);
            for (const auto& [var, value] : vs.env) child.vs_debug_env.push_back(var + "=" + value);
            child.vs_debug_env.insert(child.vs_debug_env.end(), args_.vs_debug_env.begin(), args_.vs_debug_env.end());
            if (!child.vs_debug_env.empty()) set("vs_debug_env");
        };
        std::vector<std::string> unused_bundles;
        if (const int code = run_children(variant, venv_, env, unused_bundles, customize); code != 0) return code;
    }
    if (configurations.empty()) {
        return config_error({}, "--emit-vcxproj writes an MSVC project, but no variant builds with MSVC or clang-cl "
                                "(set windows-toolchain = \"msvc\" or \"clang-cl\")");
    }
    // A full generation also forgets the configurations of variants that are gone.
    if (failure.empty() && args_.variant.empty() && args_.vs_backend.empty()) {
        failure = backend::vs::render_project_dir(dir.string(), project_name, configurations);
    }
    if (!failure.empty()) return internal_error(failure, 1);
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

    std::vector<project::ResolvedVariant> libraries;
    std::copy_if(all->begin(), all->end(), std::back_inserter(libraries),
                 [](const project::ResolvedVariant& variant) { return variant.emit == "library"; });
    if (libraries.empty()) {
        return config_error({}, "--emit umbrella-wheel needs a library project: no variant has emit = \"library\"");
    }
    if (args_.check) return 0;   // nothing is built for an umbrella, so there is nothing more to check

    if (std::any_of(libraries.begin(), libraries.end(), [](const auto& variant) { return variant.publish; })) {
        warn_local_version(libraries.front().version, "");
    }
    std::string readme;
    if (const std::string& file = model_->project.readme_file; !file.empty()) {
        const std::optional<std::string> text = project::read_file(fs::path(model_->root) / fs::path(file));
        if (!text.has_value()) return config_error(model_->project.pos, "cannot read the readme " + squote(file));
        readme = *text;
    }
    return write_wheel(libraries.front().wheel_dir, project::umbrella_wheel(*model_, libraries, compiler_version_, readme));
}

}  // namespace

driver::RunResult run(const std::string& pyproject, const cli::ParsedArgs& args, const cli::Config& config,
                      const std::string& self_exe) {
    return ProjectRun(pyproject, args, config, self_exe).execute();
}

}  // namespace natpy::project_mode
