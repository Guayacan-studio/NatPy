// pyproject.h -- the model of a NatPy project: `pyproject.toml` with `[project]` (PEP 621) for metadata and
// `[tool.natpy]` / `[tool.natpy.variants.<name>]` for the build recipes (docs/04-compiler-internals/project-config.md).
//
// Three layers, each with one job:
//   * `load_project` reads and validates the file. Everything it returns is exactly what was written -- no
//     `${...}` expansion, no merging -- and every value keeps the line:column it was written at, so any later
//     error can still point into the file. Unknown keys, wrong types, keys in the wrong scope, bad variant names
//     and `inherits` cycles are reported here.
//   * `resolve_variant` turns one variant into a `ResolvedVariant`: the merged recipe (defaults < `[tool.natpy]` <
//     the `inherits` chain < the variant < the command line), `${...}` interpolated, paths made absolute and globs
//     expanded, with the child `natpy` argument set ready to be rendered by `cli::to_argv`.
//   * `resolve_all_variants` resolves every variant without interpolation for `--list-variants` and the umbrella
//     wheel, and checks the rules that span variants.
// Every problem is a `Stage::Config` diagnostic (exit code 2) whose span is `<pyproject.toml>:line:column`.
#pragma once

#include <cstdint>
#include <functional>
#include <optional>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

#include "../cli/args.h"
#include "../diagnostics/diagnostic.h"
#include "../package/wheel.h"

namespace natpy::project {

// ---------------------------------------------------------------------------------------------------------------
// Positions and located values
// ---------------------------------------------------------------------------------------------------------------

/// A position in a file of the project, 1-based as the TOML parser reports it. `line == 0` means unknown. `source`
/// indexes ProjectFile::sources: 0 is the pyproject.toml, any other value a recipe file read from the environment.
struct Pos {
    int line = 0;
    int column = 0;
    int source = 0;
    bool operator==(const Pos&) const = default;
};

/// A string value as written (before interpolation) and where it starts.
struct Text {
    std::string value;
    Pos pos;
    bool operator==(const Text&) const = default;
};

/// An optional setting: `value` is set iff the key was written; `pos` is where its value starts.
template <typename T>
struct Setting {
    std::optional<T> value;
    Pos pos;
    bool has() const { return value.has_value(); }
    bool operator==(const Setting&) const = default;
};

/// A `Stage::Config` diagnostic at `pos` in `file` (a span without line and column when `pos.line == 0`).
diagnostics::Diagnostic config_diagnostic(diagnostics::Severity severity, const std::string& file, Pos pos,
                                          std::string message);

// ---------------------------------------------------------------------------------------------------------------
// The file as written
// ---------------------------------------------------------------------------------------------------------------

/// `NAME = value` of the `defines` table: a string or integer defines `NAME=value`, `true` defines `NAME`, `false`
/// removes a definition made by an earlier layer.
struct DefineEntry {
    enum class Kind { Value, Defined, Removed };
    std::string name;
    Pos pos;                      // the key
    Kind kind = Kind::Defined;
    Text value;                   // Kind::Value only; an integer is held as its decimal text
    bool operator==(const DefineEntry&) const = default;
};

/// `NAME = "text"` of the `env` table and of the table form of `lib-flavor`.
struct NamedText {
    std::string name;
    Pos pos;                      // the key
    Text value;
    bool operator==(const NamedText&) const = default;
};

/// A path, or `false` to switch the feature off (`lto-cache`).
struct PathOrOff {
    bool off = false;
    std::string path;
    bool operator==(const PathOrOff&) const = default;
};

/// The keys valid both in `[tool.natpy]` and in a variant table, each with the merge rule that applies when
/// several layers set it: scalars *replace*, lists *append* (layer order), tables merge *per key*. Nothing is
/// interpolated or defaulted here.
struct BuildSettings {
    // --- replace ---
    Setting<std::string> emit;                   // binary | library | static | shared
    Setting<std::string> main_module;            // `main`: the dotted entry module
    Setting<std::string> entry_name;             // `entry-name`: the C symbol of the entry function ("" = `main`);
                                                 // validated at load, never interpolated
    Setting<std::string> output;                 // path; see ResolvedVariant::output
    Setting<std::string> target;                 // label [A-Za-z0-9._-]+ or "host"
    Setting<std::string> windows_toolchain;      // mingw | msvc
    Setting<std::string> linkage;                // static | shared (shared-libraries.md)
    Setting<bool> deploy;                        // false: --no-deploy
    Setting<std::string> bundle_id;              // `bundle-id`: --lib-bundle-id (an iOS-family framework's)
    Setting<std::string> cxx, cc, ar;            // paths/names of the toolchain
    Setting<std::string> optimize;               // "0".."3" | "s" | "z" (an integer 0-3 is held as its text)
    Setting<bool> lto, debug, embed_source, no_stdlib, refcount_opt, store_effect_pins, native_numbers, noexcept_inference, forward_decl_imports, rtti, line_directives, pch,
        section_gc;
    Setting<bool> strict_exports;                // an absolute path in an exported setting is an error
    Setting<std::vector<Text>> sanitize;         // address | undefined | thread
    Setting<std::vector<Text>> backends;         // gc | no_gc
    Setting<std::string> stdlib_flavor;
    Setting<PathOrOff> lto_cache;
    Setting<std::int64_t> jobs;
    Setting<std::vector<Text>> env_script;       // [script, args...]: its resulting environment is imported
    Setting<std::string> vcvars;                 // Visual Studio arch (x64, x64_arm64, ...)
    // `visual-studio = { ... }`: the project `--emit-vcxproj` writes (visual-studio.md); each entry replaces
    Setting<std::string> vs_version, vs_platform, vs_working_dir, vs_args, vs_game_config, vs_gdk_edition;

    // --- append ---
    std::vector<Text> source_paths, inputs, libs, include_dirs, link_inputs, lib_search, sources;
    std::vector<Text> cflags, cxxflags, ccflags, objcflags, ldflags, extra_args;
    std::vector<Text> runtime_files;             // `runtime-files`: --runtime-file
    std::vector<Text> binary_ldflags;            // `binary-ldflags`: ldflags of a binary's link only
    std::vector<Text> export_ldflags;            // never interpolated at load: expanded at the consumer's link
    std::vector<Text> export_ccflags;            // likewise: expanded at the consumer's compiles
    std::vector<Text> export_include_dirs;       // likewise, and never made absolute: the value is the consumer's

    // --- merge per key (declaration order kept) ---
    std::vector<DefineEntry> defines;
    std::vector<DefineEntry> export_defines;     // `export-defines`: the same table form; stored unexpanded
    std::vector<NamedText> env;
    std::vector<NamedText> vs_env;               // `visual-studio.env`: the debugger's environment
    Setting<std::string> lib_flavor;             // `lib-flavor = "o3-lto"`: every searched bundle
    std::vector<NamedText> lib_flavors;          // `lib-flavor = { otherlib = "o0" }`: per bundle name
};

/// One `[[tool.natpy.variants.<name>.file-groups]]` entry: build settings for the source files its globs select
/// (project-config.md, "File groups"). A group lives in a variant only; a variant that `inherits` another also gets
/// the groups of the chain, root first.
struct FileGroupDecl {
    Pos pos;                                     // the entry's table
    std::vector<Text> globs;                     // relative to the project root, `**` allowed; never empty
    Setting<std::string> optimize;               // "0".."3" | "s" | "z" (an integer 0-3 is held as its text)
    Setting<bool> lto;
    std::vector<Text> flags;                     // added to the group's compiles after the variant's flags
    Setting<std::vector<Text>> override_flags;   // set: the variant's cflags/cxxflags/ccflags/objcflags do not apply
                                                 // to the group's files (the entries above are added to its own)
};

/// One entry of `docs` or `assets` (project-config.md §4.10): a pattern string, or the table form
/// `{ from, include, exclude, to }`. A string is held as `include = [it]` with `from` and `to` empty.
struct AssetEntry {
    Pos pos;                                     // the entry
    bool table_form = false;                     // a string's literal leading directories are stripped from its files
    Text from;                                   // base directory relative to the project root; "" = the root
    std::vector<Text> include, exclude;          // patterns relative to `from`
    Text to;                                     // destination prefix; "" = none
};

/// One file a `docs`/`assets` list selects: where it is read and where it lands below the distribution's directory.
struct AssetFile {
    std::string source;                          // absolute path
    std::string dest;                            // relative, `/`-separated
    bool operator==(const AssetFile&) const = default;
};

/// The files of `docs` and `assets`, each list sorted by `dest`.
struct AssetFiles {
    std::vector<AssetFile> docs, assets;
    bool empty() const { return docs.empty() && assets.empty(); }
    bool operator==(const AssetFiles&) const = default;
};

/// One `[tool.natpy.variants.<name>]` table.
struct VariantDecl {
    std::string name;
    Pos pos;                                     // the `[tool.natpy.variants.<name>]` header
    BuildSettings settings;
    std::vector<FileGroupDecl> file_groups;      // `file-groups`, declaration order
    Setting<std::string> inherits;               // another variant's name
    Setting<std::string> recipe;                 // `recipe = "<recipe>"` or `"<dist>:<recipe>"`, as written; "" clears
    Setting<std::string> ci_label;               // Jenkins label
    Setting<bool> publish;                       // default true
    Setting<std::string> wheel_group;            // `wheel-group`: the payload wheel shared with other variants
    std::vector<AssetEntry> docs, assets;        // shipped in this variant's payload wheel, never in the umbrella
    AssetFiles files;                            // the `docs`/`assets` of the `inherits` chain, expanded at load
};

/// One target recipe: `[tool.natpy.recipes.<name>]` of this project, or a table of a recipe file another
/// distribution published (project-config.md §4.9, §12). It holds the build keys of the recipe allowlist plus the
/// producer-local `export-*` keys; the settings are merged below the `inherits` chain of the variants that name it.
struct RecipeDecl {
    std::string name;
    Pos pos;                                     // the table's header
    BuildSettings settings;
    Setting<std::string> inherits;               // a recipe of the same origin ("name") or "<dist>:<name>"; one parent
    Setting<bool> publish;                       // default true; false = a helper that is only flattened into others
                                                 // (a project with no library variant publishes nothing either way)
    std::string dist;                            // the distribution that published it; "" = this project
    std::string version;                         // that distribution's version; "" for this project
};

/// `[tool.natpy.ci]`.
struct CiSettings {
    Setting<std::string> default_label;
    Setting<std::string> natpy_group;            // dependency group holding the compiler pin (default "natpy")
    Setting<std::string> index_url;
    Setting<std::string> publish_url;
};

/// `[project].optional-dependencies.<extra>` as written.
struct OptionalDependencyGroup {
    std::string extra;                           // as written; compare through package::normalize_extra
    Pos pos;
    std::vector<Text> requirements;              // PEP 508 strings, verbatim
};

/// The requirement an entry of a loaded project's `dependencies` or `optional-dependencies` holds: load_project refused
/// the ones that do not parse.
package::Requirement requirement_of(const Text& entry);

/// The accepted `[project]` keys. `scripts`, `gui-scripts` and `entry-points` are errors; `requires-python` is
/// recorded but never copied into wheels.
struct ProjectMetadata {
    Pos pos;                                     // the [project] table
    Text name;
    Setting<std::string> version;                // absent when version is dynamic
    bool dynamic_version = false;                // dynamic = ["version"]
    std::string description;
    std::string readme_file;                     // relative to the project root; empty = none
    std::string readme_content_type;             // text/markdown, text/x-rst or text/plain
    std::string license_expression;              // `license = "MIT"` (SPDX)
    std::string license_text;                    // `license = { text = "..." }`
    std::vector<std::string> license_files;      // relative to the project root, globs expanded
    std::vector<package::Person> authors, maintainers;
    std::vector<std::string> keywords, classifiers;
    std::vector<std::pair<std::string, std::string>> urls;   // label, url
    std::string requires_python;
    std::vector<Text> dependencies;              // PEP 508 strings, verbatim
    std::vector<OptionalDependencyGroup> optional_dependencies;   // declaration order
};

/// A loaded `pyproject.toml` that has a `[tool.natpy]` table.
struct ProjectFile {
    std::string file;                            // absolute path of the pyproject.toml
    std::string root;                            // its directory: the base of every relative path
    ProjectMetadata project;

    // [tool.natpy] keys that only exist at the base level.
    Setting<std::string> lib_name;               // default: normalized project name with '-' -> '_'
    Setting<std::string> version_source;         // "project" (default) | "compiler" | "git"
    Setting<std::string> out_dir, wheel_dir, venv;
    Setting<std::string> default_variant;
    Setting<std::vector<Text>> plain_dependencies;   // dependencies that get no per-target extra
    CiSettings ci;
    std::vector<AssetEntry> docs, assets;        // shipped in the umbrella wheel; never merged into a variant
    AssetFiles files;                            // `docs` (the readme included) and `assets`, expanded at load

    BuildSettings base;                          // the base recipe
    std::vector<VariantDecl> variants;           // declaration order
    std::vector<RecipeDecl> recipes;             // `[tool.natpy.recipes.<name>]`, declaration order
    std::vector<RecipeDecl> external_recipes;    // the recipes of other distributions, once attached
    std::vector<Text> group_requirements;        // the PEP 508 strings of `[dependency-groups]` (other tables of that
                                                 // file are uv's; `{include-group = ...}` entries are skipped)

    /// The files positions point into: `[0]` is `file`; a recipe file read from the environment is appended.
    std::vector<std::string> sources;
    /// The file a position belongs to.
    const std::string& file_of(Pos pos) const {
        return pos.source > 0 && static_cast<std::size_t>(pos.source) < sources.size()
                   ? sources[static_cast<std::size_t>(pos.source)]
                   : file;
    }

    /// Values `load_project` derives from the settings above; none of them involves interpolation.
    struct Derived {
        std::string dist;                        // package::normalize_name(project.name.value): the umbrella dist
        std::string lib_name;                    // `lib-name`, else `dist` with '-' replaced by '_'
        std::string default_variant;             // `default-variant`, else the only variant's name, else empty
    } derived;
};

/// The variant called `name`; nullptr when there is none.
const VariantDecl* find_variant(const ProjectFile& project, std::string_view name);

/// The variants `decl` builds on, root first and ending with `decl`; empty for the base recipe (`decl == nullptr`).
std::vector<const VariantDecl*> inheritance_chain(const ProjectFile& project, const VariantDecl* decl);

/// The `recipe` setting a variant ends up with along its `inherits` chain (the nearest one wins); nullptr when none
/// is set or the nearest is the empty string that clears it.
const Setting<std::string>* effective_recipe(const ProjectFile& project, const VariantDecl* decl);

// ---------------------------------------------------------------------------------------------------------------
// Finding and loading
// ---------------------------------------------------------------------------------------------------------------

/// Walks up from `start_dir` for the first `pyproject.toml` and returns its absolute path; empty when none exists
/// between `start_dir` and the filesystem root. The first file found decides, whatever it contains.
std::string find_project_file(const std::string& start_dir);

/// Whether `file` is valid TOML with a `[tool.natpy]` table -- the test that makes an implicitly discovered
/// pyproject.toml a NatPy project rather than some other tool's. A file that does not parse reports false and sets
/// `syntax_error` to the parser's message with line and column.
bool declares_tool_natpy(const std::string& file, std::string& syntax_error);

/// Reads and validates `file`. Warnings (a `[build-system]` table, a library dependency that names one of its own
/// target extras) go to `diagnostics` too; the result is nullopt iff an error was reported.
std::optional<ProjectFile> load_project(const std::string& file, diagnostics::DiagnosticSink& diagnostics);

// ---------------------------------------------------------------------------------------------------------------
// Resolving variants
// ---------------------------------------------------------------------------------------------------------------

struct ResolveOptions {
    /// Expand `${NAME}`, `${NAME:-default}` and `$$` in strings. false keeps every string verbatim, so a variant
    /// whose paths come from SDK variables this machine lacks can still be listed (`--list-variants`).
    bool interpolate = true;

    /// natpy's own PEP 440 version: the project version when `version-source = "compiler"`.
    std::string compiler_version;

    /// The PEP 440 version of the git work tree in `dir`, for `--lib-version git` and `version-source = "git"`
    /// (git_version.h). A hook rather than a call so that resolving stays free of processes: nullopt after setting
    /// `error`, which the resolver reports as the version's error; a non-empty `warning` is reported as a warning
    /// whether or not a version comes back. Unset, a library whose version comes from git cannot be resolved.
    std::function<std::optional<std::string>(const std::string& dir, std::string& error, std::string& warning)>
        git_describe;

    /// `--require-tag`: when non-empty, a library's version (from any source) must be the release this tag names
    /// (package::release_tag_mismatch), or its resolution fails. Only a library that produces a bundle has a version
    /// to check.
    std::string require_tag;
};

/// One recipe a variant was built on, as `--list-variants` and `-v` report it.
struct RecipeUse {
    std::string dist;                   // the distribution that published it; "" = a recipe of this project
    std::string name;
    std::string version;                // that distribution's version; "" for this project
    std::string file;                   // the file it was read from (the pyproject.toml for this project's own)
    bool operator==(const RecipeUse&) const = default;
};

/// One variant (or the base recipe) fully merged and resolved. Paths are absolute unless a field says otherwise.
struct ResolvedVariant {
    // --- identity ---
    std::string name;                   // the variant's name; "default" for the base recipe
    std::string target;                 // the `--target` label; "host" already replaced by the host triple
    std::string extra;                  // package::normalize_extra(target)
    std::string emit;                   // binary | library | static | shared
    std::string flavor;                 // library-bundles.md §4a id of the merged flags (o3-lto, ...)
    std::vector<std::string> backends;  // gc | no_gc, build order
    std::string ci_label;               // the variant's, else [tool.natpy.ci] default-label; may be empty
    bool publish = true;
    bool is_default = false;            // the project's default variant
    std::string recipe;                 // the recipe reference the variant settled on, dist normalized; "" = none
    std::vector<RecipeUse> recipes;     // the recipe chain that was merged, root first

    // --- naming ---
    std::string lib_name;               // the bundle name (`--lib-name`)
    std::string dist;                   // the umbrella distribution (package::normalize_name of the project)
    std::string version;                // canonical, public PEP 440 version of the library
    std::optional<std::string> wheel_group;   // `wheel-group` of a published variant; unset = a payload of its own
    std::string payload_dist;           // package::normalize_name(dist-extra-flavor), or dist-extra[-group][-shared] for
                                        // a variant with a `wheel_group`; libraries only
    std::string flavor_extra;           // package::normalize_name(extra-flavor): the umbrella extra that selects this one
                                        // payload (`ps5-o3-lto`); libraries only
    std::string payload_wheel;          // payload_dist's wheel file name; libraries only
    AssetFiles files;                   // the variant's own `docs`/`assets`, for its payload wheel; libraries only

    // --- build recipe ---
    cli::ParsedArgs child;              // the merged arguments of the child natpy: the recipe, with every build option
                                        // named in `cli.given` overriding it (so -v, --error-format, -j, --ast-bridge,
                                        // --no-pch, --rebuild-pch, --check, -c, -f[no-]refcount-opt and the like pass
                                        // through untouched); the project-only options never reach it. It lacks the
                                        // per-backend options (--no-gc, --out-dir, --cache-dir, -o, --venv), which the
                                        // caller adds. `child.given` names every option the recipe sets, so
                                        // cli::to_argv renders them all.
    std::vector<std::string> extra_args;   // `extra-args`: appended verbatim after the rendered `child`
    std::vector<std::pair<std::string, std::string>> env;   // `env` table, interpolated, declaration order
    std::vector<std::string> env_script;   // [script, args...] with the script made absolute; empty = none
    std::string vcvars;                 // Visual Studio arch; empty = none
    struct VisualStudio {               // the `visual-studio` table, interpolated; paths absolute
        std::string version, platform, working_dir, args, game_config, gdk_edition;
        std::vector<std::pair<std::string, std::string>> env;
        bool operator==(const VisualStudio&) const = default;
    } visual_studio;
    std::string work_dir;               // the project root: the child's working directory

    // --- paths ---
    std::string out_dir;                // `out-dir` (default <root>/build/natpy)
    std::string build_dir;              // <out-dir>/<name>: where this variant's backend trees live
    std::string output;                 // what `-o` receives: a file for binary/static/shared, a directory for a library
    std::string output_rel;             // `output` relative to the project root, as --list-variants prints it
    std::string wheel_dir;              // `-o` of a wheel emit, else `wheel-dir` (default <root>/dist)
    std::string venv;                   // `--venv`, else `venv`; empty = discover the project's virtual environment

    // --- uv ---
    std::vector<std::string> uv_sync_args;   // ["--extra", <extra>-<flavor>] when that is a key of
                                              // [project.optional-dependencies], else ["--extra", <extra>] when the
                                              // target extra is, else empty
};

/// Resolves `variant` (empty = the base recipe, named "default"). `cli` is the highest-priority layer: only options
/// named in `cli.given` override the file. Returns nullopt iff an error was reported.
std::optional<ResolvedVariant> resolve_variant(const ProjectFile& project, const std::string& variant,
                                               const cli::ParsedArgs& cli, const ResolveOptions& options,
                                               diagnostics::DiagnosticSink& diagnostics);

/// The recipes variant `variant` (empty = the base recipe) builds on, root first, as resolve_variant merges them below
/// the variant's own `inherits` chain. A recipe that is not available (an external one not attached) ends the list.
std::vector<const RecipeDecl*> variant_recipes(const ProjectFile& project, const std::string& variant);

/// The virtual environment the project names -- `--venv`, else the `venv` key -- as an absolute path; "" when it names
/// none; nullopt after an error. The key is expanded from the process environment and PROJECT_ROOT alone (no `env`
/// table, VARIANT or TARGET): the recipes of other distributions are read from this environment before any variant is
/// resolved.
std::optional<std::string> resolve_venv_setting(const ProjectFile& project, const cli::ParsedArgs& cli,
                                                diagnostics::DiagnosticSink& diagnostics);

/// A reference to a recipe another distribution published, and where the project wrote it.
struct ExternalRecipeRef {
    std::string dist;   // PEP 503 normalized
    std::string name;
    Pos pos;            // the value: a variant's `recipe` or a recipe's `inherits`
};

/// Every such reference of the project (variants first, then recipes, declaration order).
std::vector<ExternalRecipeRef> external_recipe_references(const ProjectFile& project);

/// The references that building `variants` reads (an empty name is the base recipe): for each, the nearest `recipe`
/// along its `inherits` chain if it names another distribution, else the external parent where the chain of that local
/// recipe's `inherits` ends. A variant that is not defined contributes nothing. The recipes the external recipes
/// themselves build on are followed by attach_recipes.
std::vector<ExternalRecipeRef> external_recipe_references(const ProjectFile& project,
                                                          const std::vector<std::string>& variants);

/// What a RecipeLocator learned about one distribution's recipes in the virtual environment.
struct RecipeLocation {
    enum class Status {
        Found,          // `file` is the recipe file, `version` and `names` come from the umbrella's marker
        NoEnvironment,  // no virtual environment was found
        NotInstalled,   // the environment has no marker for the distribution
        NoRecipes,      // the marker lists no recipes
        Unreadable,     // the marker or the recipe file is missing or damaged; `error` says how
    };
    Status status = Status::Found;
    std::string file;
    std::string version;
    std::vector<std::string> names;
    std::string error;
};
using RecipeLocator = std::function<RecipeLocation(const std::string& dist)>;

/// Reads the recipe files of the distributions that building `variants` needs -- every variant when null -- into
/// `project.external_recipes`, appending each file to `project.sources`: those named by the references of
/// external_recipe_references(project, *variants), and those the recipes in use build on in turn. `locator` finds a
/// distribution in the virtual environment; `compiler_version` is natpy's own, compared with the version that wrote a
/// file. Returns 0, 1 when an installation problem was reported (`Stage::Resolve`: no environment, not installed, a
/// damaged file, a natpy-stdlib written by another natpy) or 2 when the project's configuration is at fault (a name the
/// distribution does not publish), the latter winning when both occur. After a clean attach of every reference the
/// warnings that need the recipes' targets are reported too.
int attach_recipes(ProjectFile& project, const RecipeLocator& locator, const std::string& compiler_version,
                   diagnostics::DiagnosticSink& diagnostics, const std::vector<std::string>* variants = nullptr);

/// A recipe as it is published (project-config.md section 12): flattened along its local `inherits` chain, so it
/// holds only the settings of the recipe allowlist, plus `inherits` when the chain ends at another distribution.
struct PublishedRecipe {
    std::string name;
    std::vector<std::string> chain;   // the local recipes it was flattened from, itself first
    BuildSettings settings;
    std::string inherits;             // "<dist>:<name>" of the external parent; "" = none
};

/// The recipes the project publishes (`publish` not false), sorted by name and flattened; none when no variant emits
/// a library, because no umbrella carries them. The project was validated at load, so this cannot fail.
std::vector<PublishedRecipe> published_recipes(const ProjectFile& project);

/// The build keys a published recipe may carry, in the order a recipe file lists them.
const std::vector<std::string_view>& recipe_file_keys();

/// Resolves every variant (the base recipe when there are none) sorted by name and checks the rules that span
/// variants: `(target, flavor)` unique among published library variants, normalized extras unique across targets,
/// `"host"` never as the target of a published library variant. Returns nullopt iff an error was reported.
std::optional<std::vector<ResolvedVariant>> resolve_all_variants(const ProjectFile& project,
                                                                 const cli::ParsedArgs& cli,
                                                                 const ResolveOptions& options,
                                                                 diagnostics::DiagnosticSink& diagnostics);

}  // namespace natpy::project
