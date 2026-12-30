// pyproject_test.cpp -- unit tests of src/project/pyproject.{h,cpp}: locating and reading a pyproject.toml, the
// project model, and variant resolution.
//
// Registered directly as its own SCons-built/run executable (builder/scons_main.py, test_cpp), like the other
// unit tests; not part of tests/harness/run_tests.py, which drives whole `natpy` invocations over .py fixtures.
// Every project lives in a directory of its own under one per-run temporary root.

#include <algorithm>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <initializer_list>
#include <map>
#include <optional>
#include <random>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

#include "../../src/backend/cxx_invoke.h"
#include "../../src/driver/flavor.h"
#include "../../src/project/pyproject.h"
#include "../../src/project/recipe_file.h"
#include "test_check.h"

namespace fs = std::filesystem;
namespace diag = natpy::diagnostics;
namespace cli = natpy::cli;
using namespace natpy::project;

namespace {

// ---------------------------------------------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------------------------------------------

fs::path g_root;  // the per-run temporary root

void write_file(const fs::path& path, const std::string& contents) {
    fs::create_directories(path.parent_path());
    std::ofstream(path, std::ios::binary) << contents;
}

void set_env(const char* name, const char* value) {
#if defined(_WIN32)
    _putenv_s(name, value);
#else
    setenv(name, value, 1);
#endif
}

void unset_env(const char* name) {
#if defined(_WIN32)
    _putenv_s(name, "");  // an empty value removes the variable
#else
    unsetenv(name);
#endif
}

// A fresh project directory with the `src` directory the default `source-paths` names.
fs::path new_project(const std::string& name) {
    const fs::path dir = g_root / name;
    fs::create_directories(dir / "src");
    return dir;
}

std::string norm(const fs::path& path) { return path.lexically_normal().string(); }

std::string join(const std::vector<std::string>& items, const char* separator = "|") {
    std::string out;
    for (const std::string& item : items) {
        if (!out.empty()) out += separator;
        out += item;
    }
    return out;
}

std::string describe_all(const diag::DiagnosticSink& sink) {
    std::string out;
    for (const diag::Diagnostic& d : sink) {
        out += std::string(diag::severity_name(d.severity)) + " ";
        if (d.span.has_value()) {
            out += fs::path(d.span->file).filename().string() + ":" + std::to_string(d.span->line.value_or(0)) + ":" +
                   std::to_string(d.span->column.value_or(0)) + " ";
        }
        out += d.message + "\n";
    }
    return out;
}

std::string only(const diag::DiagnosticSink& sink, diag::Severity severity) {
    std::string out;
    for (const diag::Diagnostic& d : sink) {
        if (d.severity != severity) continue;
        out += (d.span.has_value() ? std::to_string(d.span->line.value_or(0)) + ":" +
                                         std::to_string(d.span->column.value_or(0)) + " "
                                   : std::string()) +
               d.message + "\n";
    }
    return out;
}
std::string errors_of(const diag::DiagnosticSink& sink) { return only(sink, diag::Severity::Error); }
std::string warnings_of(const diag::DiagnosticSink& sink) { return only(sink, diag::Severity::Warning); }

// Whether a diagnostic of `severity` whose message contains `needle` was reported at line:column (0 = any).
bool reported(const diag::DiagnosticSink& sink, diag::Severity severity, int line, int column,
              std::string_view needle) {
    for (const diag::Diagnostic& d : sink) {
        if (d.severity != severity || d.stage != diag::Stage::Config) continue;
        if (d.message.find(needle) == std::string::npos) continue;
        if (line != 0) {
            if (!d.span.has_value() || d.span->line.value_or(0) != line || d.span->column.value_or(0) != column) {
                continue;
            }
        }
        return true;
    }
    return false;
}

void expect_diagnostic(const char* file, int test_line, const diag::DiagnosticSink& sink, diag::Severity severity,
                       int line, int column, std::string_view needle) {
    if (!reported(sink, severity, line, column, needle)) {
        natpy::test::report_failure(file, test_line,
                                    std::string("expected ") + diag::severity_name(severity) + " at " +
                                        std::to_string(line) + ":" + std::to_string(column) + " containing \"" +
                                        std::string(needle) + "\"; got:\n" + describe_all(sink));
    }
}
#define EXPECT_ERROR_AT(sink, line, column, needle) \
    expect_diagnostic(__FILE__, __LINE__, (sink), diag::Severity::Error, (line), (column), (needle))
#define EXPECT_WARNING_AT(sink, line, column, needle) \
    expect_diagnostic(__FILE__, __LINE__, (sink), diag::Severity::Warning, (line), (column), (needle))
#define EXPECT_ERROR(sink, needle) \
    expect_diagnostic(__FILE__, __LINE__, (sink), diag::Severity::Error, 0, 0, (needle))

// 1-based line and column of the first occurrence of `needle` in `text`.
std::pair<int, int> position_of(const std::string& text, std::string_view needle) {
    const std::size_t at = text.find(needle);
    NATPY_REQUIRE(at != std::string::npos);
    int line = 1;
    std::size_t line_start = 0;
    for (std::size_t i = 0; i < at; ++i) {
        if (text[i] == '\n') {
            ++line;
            line_start = i + 1;
        }
    }
    return {line, static_cast<int>(at - line_start) + 1};
}
#define EXPECT_ERROR_AT_TEXT(sink, toml, anchor, needle)                                    \
    do {                                                                                    \
        const auto where_ = position_of((toml), (anchor));                                  \
        expect_diagnostic(__FILE__, __LINE__, (sink), diag::Severity::Error, where_.first, \
                          where_.second, (needle));                                         \
    } while (0)

struct Loaded {
    std::optional<ProjectFile> project;
    diag::DiagnosticSink diagnostics;
};

Loaded load(const fs::path& dir, const std::string& toml) {
    write_file(dir / "pyproject.toml", toml);
    Loaded loaded;
    loaded.project = load_project((dir / "pyproject.toml").string(), loaded.diagnostics);
    return loaded;
}

// A project that must load without errors or warnings.
ProjectFile load_clean(const fs::path& dir, const std::string& toml) {
    Loaded loaded = load(dir, toml);
    NATPY_CHECK_EQ(describe_all(loaded.diagnostics), "");
    NATPY_REQUIRE(loaded.project.has_value());
    return std::move(*loaded.project);
}

struct Resolved {
    std::optional<ResolvedVariant> variant;
    diag::DiagnosticSink diagnostics;
};

Resolved resolve(const ProjectFile& project, const std::string& variant, const cli::ParsedArgs& args = {},
                 const ResolveOptions& options = {}) {
    Resolved resolved;
    resolved.variant = resolve_variant(project, variant, args, options, resolved.diagnostics);
    return resolved;
}

// A variant that must resolve without errors.
ResolvedVariant resolve_ok(const ProjectFile& project, const std::string& variant, const cli::ParsedArgs& args = {},
                           const ResolveOptions& options = {}) {
    Resolved resolved = resolve(project, variant, args, options);
    NATPY_CHECK_EQ(errors_of(resolved.diagnostics), "");
    NATPY_REQUIRE(resolved.variant.has_value());
    return std::move(*resolved.variant);
}

void give(cli::ParsedArgs& args, std::initializer_list<const char*> names) {
    for (const char* name : names) args.given.insert(name);
}

bool given(const cli::ParsedArgs& args, const char* name) { return args.given.count(name) != 0; }

// The child's options reach a child natpy as the argument list cli::to_argv renders, so that list has to parse back
// into the same options -- `given` included, which is what makes every option the recipe sets render. Compared once
// the command-line module renders anything at all.
void expect_round_trip(const char* file, int line, const cli::ParsedArgs& child) {
    const std::vector<std::string> tokens = cli::to_argv(child);
    if (tokens.empty()) return;
    std::vector<std::string> storage = tokens;
    std::string program = "natpy";
    std::vector<char*> argv = {program.data()};
    for (std::string& token : storage) argv.push_back(token.data());
    const cli::ArgsResult parsed = cli::parse_args(static_cast<int>(argv.size()), argv.data());
    if (!parsed.ok || !(parsed.args == child)) {
        std::string rendered;
        for (const std::string& token : tokens) rendered += " [" + token + "]";
        natpy::test::report_failure(file, line,
                                    "the rendered options do not parse back into the child's options" +
                                        (parsed.ok ? std::string() : " (" + parsed.error_message + ")") + ":" +
                                        rendered);
    }
}
#define EXPECT_ROUND_TRIP(child) expect_round_trip(__FILE__, __LINE__, (child))

// The minimal valid prefix most tests share.
const std::string kProjectTable = "[project]\nname = \"demo\"\nversion = \"1.0\"\n\n";

// ---------------------------------------------------------------------------------------------------------------
// Discovery (the part of the model that never needed a parser)
// ---------------------------------------------------------------------------------------------------------------

void test_discovery() {
    // find_project_file walks up from the start directory; the first pyproject.toml found decides.
    write_file(g_root / "outer" / "pyproject.toml", "[project]\nname = \"outer\"\n");
    write_file(g_root / "outer" / "inner" / "pyproject.toml", "[tool.natpy]\n");
    fs::create_directories(g_root / "outer" / "inner" / "src" / "deep");
    fs::create_directories(g_root / "outer" / "plain");

    const std::string from_deep = find_project_file((g_root / "outer" / "inner" / "src" / "deep").string());
    NATPY_CHECK_EQ(fs::path(from_deep), (g_root / "outer" / "inner" / "pyproject.toml"));
    const std::string from_plain = find_project_file((g_root / "outer" / "plain").string());
    NATPY_CHECK_EQ(fs::path(from_plain), (g_root / "outer" / "pyproject.toml"));

    // declares_tool_natpy tells a NatPy project from another tool's pyproject.toml, and reports syntax errors.
    const fs::path with = g_root / "with.toml";
    const fs::path without = g_root / "without.toml";
    const fs::path broken = g_root / "broken.toml";
    write_file(with, "[project]\nname = \"x\"\n\n[tool.natpy]\nmain = \"app.main\"\n");
    write_file(without, "[project]\nname = \"x\"\n\n[tool.other]\nkey = 1\n");
    write_file(broken, "[project\nname = \"x\"\n");

    std::string error;
    NATPY_CHECK(declares_tool_natpy(with.string(), error));
    NATPY_CHECK(!declares_tool_natpy(without.string(), error));
    NATPY_CHECK_EQ(error, "");

    NATPY_CHECK(!declares_tool_natpy(broken.string(), error));
    NATPY_CHECK(error.find("line 1") != std::string::npos);

    // Configuration diagnostics carry the config stage and their position.
    const diag::Diagnostic diagnostic =
        config_diagnostic(diag::Severity::Error, "pyproject.toml", {2, 1}, "unknown key 'targt'");
    NATPY_CHECK(diagnostic.stage == diag::Stage::Config);
    NATPY_CHECK_EQ(std::string(diag::stage_name(diagnostic.stage)), "config");
    NATPY_REQUIRE(diagnostic.span.has_value());
    NATPY_CHECK_EQ(diagnostic.span->file, "pyproject.toml");
    NATPY_CHECK_EQ(diagnostic.span->line.value_or(0), 2);
    NATPY_CHECK_EQ(diagnostic.span->column.value_or(0), 1);
    const diag::Diagnostic unlocated = config_diagnostic(diag::Severity::Warning, "pyproject.toml", {}, "no position");
    NATPY_REQUIRE(unlocated.span.has_value());
    NATPY_CHECK(!unlocated.span->line.has_value());
}

// ---------------------------------------------------------------------------------------------------------------
// The documented example projects
// ---------------------------------------------------------------------------------------------------------------

// The consumer pyproject.toml of the project-mode design: one application variant for the PS5.
const char* kConsumerExample = R"toml([project]
name = "my-game"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = ["mylib>=1.2"]
[project.optional-dependencies]          # per-target selection: `uv sync --extra ps5`
ps5 = ["mylib[ps5]", "natpy-stdlib[ps5]"]
windows-x86-64-msvc = ["mylib[windows-x86-64-msvc]", "natpy-stdlib[windows-x86-64-msvc]"]
[dependency-groups]
natpy = ["natpy-compiler==0.9.0"]                 # compiler pin; group name is the Jenkins convention
[tool.uv]
package = false
required-version = ">=0.6"
environments = ["sys_platform == 'win32'", "sys_platform == 'darwin'"]
[[tool.uv.index]]
name = "myregistry"
url = "https://forgejo.example.org/api/packages/my-org/pypi/simple"
publish-url = "https://forgejo.example.org/api/packages/my-org/pypi"
[tool.natpy]
main = "game.main"
[tool.natpy.variants.ps5-release]
target = "ps5"
cxx = "${SCE_PROSPERO_SDK_DIR}/host_tools/bin/prospero-clang.exe"
optimize = 3
lto = true
ci-label = "ps5"
)toml";

void test_consumer_example() {
    const fs::path dir = new_project("consumer");
    const std::string toml = kConsumerExample;
    const ProjectFile project = load_clean(dir, toml);

    NATPY_CHECK_EQ(project.project.name.value, "my-game");
    NATPY_CHECK_EQ(project.derived.dist, "my-game");
    NATPY_CHECK_EQ(project.derived.lib_name, "my_game");
    NATPY_CHECK_EQ(project.derived.default_variant, "ps5-release");  // the only variant
    NATPY_CHECK_EQ(project.project.requires_python, ">=3.12");
    NATPY_REQUIRE(project.project.dependencies.size() == 1);
    NATPY_CHECK_EQ(project.project.dependencies[0].value, "mylib>=1.2");
    NATPY_REQUIRE(project.project.optional_dependencies.size() == 2);
    NATPY_CHECK_EQ(project.project.optional_dependencies[0].extra, "ps5");
    NATPY_CHECK_EQ(project.project.optional_dependencies[1].extra, "windows-x86-64-msvc");
    NATPY_REQUIRE(project.variants.size() == 1);
    NATPY_CHECK_EQ(project.variants[0].name, "ps5-release");
    NATPY_CHECK_EQ(project.variants[0].pos.line, 21);
    NATPY_CHECK_EQ(project.variants[0].settings.target.pos, (Pos{22, 10}));
    NATPY_CHECK_EQ(project.variants[0].settings.cxx.pos, (Pos{23, 7}));
    NATPY_CHECK_EQ(project.variants[0].settings.optimize.value.value_or(""), "3");  // an integer is held as its text
    NATPY_CHECK_EQ(project.variants[0].ci_label.value.value_or(""), "ps5");

    // Resolving needs the SDK variable; the variant then carries everything lowered into the child's options.
    const fs::path sdk = dir / "sdk";
    set_env("SCE_PROSPERO_SDK_DIR", sdk.string().c_str());
    const ResolvedVariant variant = resolve_ok(project, "ps5-release");
    NATPY_CHECK_EQ(variant.name, "ps5-release");
    NATPY_CHECK_EQ(variant.target, "ps5");
    NATPY_CHECK_EQ(variant.extra, "ps5");
    NATPY_CHECK_EQ(variant.emit, "binary");
    NATPY_CHECK_EQ(variant.flavor, "o3-lto");
    NATPY_CHECK_EQ(join(variant.backends), "gc");
    NATPY_CHECK_EQ(variant.ci_label, "ps5");
    NATPY_CHECK(variant.publish);
    NATPY_CHECK(variant.is_default);
    NATPY_CHECK_EQ(join(variant.uv_sync_args), "--extra|ps5");
    NATPY_CHECK_EQ(variant.dist, "my-game");
    NATPY_CHECK_EQ(variant.child.main_module, "game.main");
    NATPY_CHECK_EQ(variant.child.optimize, "3");
    NATPY_CHECK(variant.child.flto);
    NATPY_CHECK_EQ(variant.child.target, "ps5");
    NATPY_CHECK_EQ(variant.child.cxx, norm(sdk / "host_tools" / "bin" / "prospero-clang.exe"));
    NATPY_CHECK_EQ(join(variant.child.source_paths), norm(dir / "src"));
    NATPY_CHECK_EQ(join(variant.child.inputs), norm(dir / "src"));
    for (const char* name : {"emit", "target", "main_module", "optimize", "flto", "cxx", "source_paths"}) {
        NATPY_CHECK(given(variant.child, name));
    }
    EXPECT_ROUND_TRIP(variant.child);
    NATPY_CHECK_EQ(variant.work_dir, dir.string());
    NATPY_CHECK_EQ(variant.out_dir, norm(dir / "build" / "natpy"));
    NATPY_CHECK_EQ(variant.build_dir, norm(dir / "build" / "natpy" / "ps5-release"));
    NATPY_CHECK_EQ(variant.output, norm(dir / "build" / "natpy" / "ps5-release" / "my_game"));  // named by lib-name
    NATPY_CHECK_EQ(variant.output_rel, "build/natpy/ps5-release/my_game");
    NATPY_CHECK_EQ(variant.wheel_dir, norm(dir / "dist"));
    NATPY_CHECK(variant.venv.empty());
    NATPY_CHECK(variant.payload_dist.empty());  // an application has no payload wheel

    // Without the variable the error points at the string that uses it.
    unset_env("SCE_PROSPERO_SDK_DIR");
    const Resolved missing = resolve(project, "ps5-release");
    NATPY_CHECK(!missing.variant.has_value());
    EXPECT_ERROR_AT(missing.diagnostics, 23, 7, "undefined variable 'SCE_PROSPERO_SDK_DIR'");

    // Listing never reads the variables.
    ResolveOptions listing;
    listing.interpolate = false;
    diag::DiagnosticSink sink;
    const std::optional<std::vector<ResolvedVariant>> all =
        resolve_all_variants(project, cli::ParsedArgs{}, listing, sink);
    NATPY_CHECK_EQ(errors_of(sink), "");
    NATPY_REQUIRE(all.has_value() && all->size() == 1);
    NATPY_CHECK_EQ((*all)[0].child.cxx, "${SCE_PROSPERO_SDK_DIR}/host_tools/bin/prospero-clang.exe");
}

// The stdlib's own pyproject.toml: a library with a compiler-derived version, relative paths up to the repository
// root, variants by inheritance and console templates driven by SDK variables.
const char* kStdlibProject = R"toml([project]
name = "natpy-stdlib"
dynamic = ["version"]
description = "The NatPy standard library as a precompiled library bundle"
requires-python = ">=3.12"

[tool.uv]
package = false

[tool.natpy]
emit = "library"
lib-name = "natpy_stdlib"
version-source = "compiler"
no-stdlib = true
source-paths = ["."]
inputs = ["."]
sources = ["../../../third_party/miniz/miniz.c"]
include-dirs = ["../../../third_party/miniz"]
out-dir = "../../../build/natpy-stdlib"
wheel-dir = "../../../dist/natpy-stdlib"
debug = false

[tool.natpy.ci]
default-label = "windows11"

[tool.natpy.recipes.windows-gnu]
target = "windows-x86_64-gnu"

[tool.natpy.recipes.windows-msvc]
target = "windows-x86_64-msvc"
windows-toolchain = "msvc"
vcvars = "x64"

[tool.natpy.recipes.macos]
target = "macos-universal"
ccflags = ["-arch", "x86_64", "-arch", "arm64"]

[tool.natpy.recipes.linux]
publish = false
target = "linux-x86_64"

[tool.natpy.recipes.ps5]
publish = false
target = "ps5"
cxx = "${SCE_PROSPERO_SDK_DIR}/host_tools/bin/prospero-clang.exe"
ar = "${SCE_PROSPERO_SDK_DIR}/host_tools/bin/prospero-llvm-ar.exe"
ccflags = ["--target=x86_64-sie-ps5", "--sysroot=${SCE_PROSPERO_SDK_DIR}/target"]

[tool.natpy.variants.windows-gnu-o0]
recipe = "windows-gnu"

[tool.natpy.variants.windows-gnu-o3-lto]
inherits = "windows-gnu-o0"
optimize = 3
lto = true

[tool.natpy.variants.windows-msvc-o0]
recipe = "windows-msvc"

[tool.natpy.variants.windows-msvc-o3-lto]
inherits = "windows-msvc-o0"
optimize = 3
lto = true

[tool.natpy.variants.macos-o0]
recipe = "macos"
ci-label = "macos"

[tool.natpy.variants.macos-o3-lto]
inherits = "macos-o0"
optimize = 3
lto = true

[tool.natpy.variants.linux-o0]
recipe = "linux"
ci-label = "linux"
publish = false

[tool.natpy.variants.linux-o3-lto]
inherits = "linux-o0"
optimize = 3
lto = true

[tool.natpy.variants.ps5-o0]
recipe = "ps5"
publish = false
ci-label = "ps5"

[tool.natpy.variants.ps5-o3-lto]
inherits = "ps5-o0"
optimize = 3
lto = true
)toml";

void test_stdlib_project() {
    // The project sits three directories below the "repository" root, like runtime/python/natpy_stdlib.
    const fs::path repo = g_root / "stdlib_repo";
    const fs::path dir = repo / "runtime" / "python" / "natpy_stdlib";
    write_file(dir / "builtins.py", "x = 1\n");
    write_file(repo / "third_party" / "miniz" / "miniz.c", "int x;\n");
    const ProjectFile project = load_clean(dir, kStdlibProject);

    NATPY_CHECK_EQ(project.derived.dist, "natpy-stdlib");
    NATPY_CHECK_EQ(project.derived.lib_name, "natpy_stdlib");
    NATPY_CHECK(project.derived.default_variant.empty());  // several variants and no default-variant
    NATPY_CHECK(project.project.dynamic_version);
    NATPY_CHECK(!project.project.version.has());
    NATPY_REQUIRE(project.version_source.has());
    NATPY_CHECK_EQ(*project.version_source.value, "compiler");
    NATPY_CHECK_EQ(project.variants.size(), 10u);
    NATPY_CHECK_EQ(project.recipes.size(), 5u);
    {
        // The umbrella publishes the recipes without `publish = false`.
        std::vector<std::string> published_names;
        for (const PublishedRecipe& recipe : published_recipes(project)) published_names.push_back(recipe.name);
        NATPY_CHECK_EQ(join(published_names), "macos|windows-gnu|windows-msvc");
    }

    // Listing: no variable is read, so the console variants list on a machine without the SDK.
    unset_env("SCE_PROSPERO_SDK_DIR");
    ResolveOptions listing;
    listing.interpolate = false;
    listing.compiler_version = "1.2.0";
    diag::DiagnosticSink sink;
    const std::optional<std::vector<ResolvedVariant>> all =
        resolve_all_variants(project, cli::ParsedArgs{}, listing, sink);
    NATPY_CHECK_EQ(errors_of(sink), "");
    NATPY_REQUIRE(all.has_value() && all->size() == 10);
    std::vector<std::string> names;
    for (const ResolvedVariant& v : *all) names.push_back(v.name);
    NATPY_CHECK_EQ(join(names, ","),
                   "linux-o0,linux-o3-lto,macos-o0,macos-o3-lto,ps5-o0,ps5-o3-lto,windows-gnu-o0,windows-gnu-o3-lto,"
                   "windows-msvc-o0,windows-msvc-o3-lto");

    const auto find = [&](const std::string& name) -> const ResolvedVariant& {
        for (const ResolvedVariant& v : *all) {
            if (v.name == name) return v;
        }
        NATPY_REQUIRE(false);
        return all->front();
    };
    const ResolvedVariant& gnu = find("windows-gnu-o3-lto");
    NATPY_CHECK_EQ(gnu.target, "windows-x86_64-gnu");
    NATPY_CHECK_EQ(gnu.recipe, "windows-gnu");   // the flavor variant inherits its -o0 sibling's recipe
    NATPY_REQUIRE(gnu.recipes.size() == 1);
    NATPY_CHECK_EQ(gnu.recipes[0].name, "windows-gnu");
    NATPY_CHECK_EQ(gnu.extra, "windows-x86-64-gnu");
    NATPY_CHECK_EQ(gnu.emit, "library");
    NATPY_CHECK_EQ(gnu.flavor, "o3-lto");
    NATPY_CHECK_EQ(join(gnu.backends), "gc|no_gc");
    NATPY_CHECK(gnu.publish);
    NATPY_CHECK_EQ(gnu.ci_label, "windows11");  // [tool.natpy.ci] default-label
    NATPY_CHECK_EQ(gnu.version, "1.2.0");
    NATPY_CHECK_EQ(gnu.lib_name, "natpy_stdlib");
    NATPY_CHECK_EQ(gnu.payload_dist, "natpy-stdlib-windows-x86-64-gnu-o3-lto");
    NATPY_CHECK_EQ(gnu.payload_wheel, "natpy_stdlib_windows_x86_64_gnu_o3_lto-1.2.0-py3-none-any.whl");
    NATPY_CHECK_EQ(gnu.output_rel, "../../../build/natpy-stdlib/windows-gnu-o3-lto");
    NATPY_CHECK(gnu.uv_sync_args.empty());  // the stdlib project has no [project.optional-dependencies]

    const ResolvedVariant& msvc = find("windows-msvc-o0");
    NATPY_CHECK_EQ(msvc.flavor, "o0");
    NATPY_CHECK_EQ(msvc.vcvars, "x64");
    NATPY_CHECK_EQ(msvc.child.windows_toolchain, "msvc");

    // `publish` and `ci-label` come down the inherits chain.
    const ResolvedVariant& linux_lto = find("linux-o3-lto");
    NATPY_CHECK(!linux_lto.publish);
    NATPY_CHECK_EQ(linux_lto.ci_label, "linux");
    NATPY_CHECK_EQ(find("macos-o3-lto").ci_label, "macos");

    // Building one for real: sources, include path and directories resolve against the project directory.
    ResolveOptions building;
    building.compiler_version = "1.2.0";
    const ResolvedVariant built = resolve_ok(project, "windows-gnu-o3-lto", cli::ParsedArgs{}, building);
    NATPY_CHECK_EQ(join(built.child.extra_sources), norm(repo / "third_party" / "miniz" / "miniz.c"));
    NATPY_CHECK_EQ(join(built.child.include_dirs), norm(repo / "third_party" / "miniz"));
    NATPY_CHECK_EQ(join(built.child.source_paths), norm(dir));
    NATPY_CHECK_EQ(join(built.child.inputs), norm(dir));
    NATPY_CHECK(built.child.no_stdlib);
    NATPY_CHECK(!built.child.debug);
    NATPY_CHECK_EQ(built.child.lib_name, "natpy_stdlib");
    NATPY_CHECK_EQ(built.child.lib_version, "1.2.0");
    NATPY_CHECK_EQ(built.child.lib_distribution, "natpy-stdlib");
    NATPY_CHECK_EQ(built.child.emit, "library");
    EXPECT_ROUND_TRIP(built.child);
    NATPY_CHECK_EQ(built.out_dir, norm(repo / "build" / "natpy-stdlib"));
    NATPY_CHECK_EQ(built.build_dir, norm(repo / "build" / "natpy-stdlib" / "windows-gnu-o3-lto"));
    NATPY_CHECK_EQ(built.output, built.build_dir);
    NATPY_CHECK_EQ(built.wheel_dir, norm(repo / "dist" / "natpy-stdlib"));

    // The console templates need their SDK variable only when they are the variant being built.
    NATPY_CHECK(!resolve(project, "ps5-o3-lto", cli::ParsedArgs{}, building).variant.has_value());
    set_env("SCE_PROSPERO_SDK_DIR", (dir / "sdk").string().c_str());
    const ResolvedVariant ps5 = resolve_ok(project, "ps5-o3-lto", cli::ParsedArgs{}, building);
    NATPY_CHECK_EQ(ps5.child.cxx, norm(dir / "sdk" / "host_tools" / "bin" / "prospero-clang.exe"));
    NATPY_CHECK_EQ(join(ps5.child.ccflags),
                   "--target=x86_64-sie-ps5|--sysroot=" + (dir / "sdk").string() + "/target");
    unset_env("SCE_PROSPERO_SDK_DIR");
}

// ---------------------------------------------------------------------------------------------------------------
// Reading: positions, types, scopes
// ---------------------------------------------------------------------------------------------------------------

void test_typo_key_position() {
    const fs::path dir = new_project("typo");
    // kProjectTable is lines 1-4, so [tool.natpy] is line 5.
    const std::string toml = kProjectTable +
                             "[tool.natpy]\n"                // line 5
                             "targt = \"ps5\"\n"             // line 6
                             "\n"
                             "[tool.natpy.variants.a]\n"     // line 8
                             "  cxxx = \"clang\"\n";         // line 9, indented
    const Loaded loaded = load(dir, toml);
    NATPY_CHECK(!loaded.project.has_value());
    EXPECT_ERROR_AT(loaded.diagnostics, 6, 1, "unknown key 'targt' in [tool.natpy] (did you mean 'target'?)");
    EXPECT_ERROR_AT(loaded.diagnostics, 9, 3, "unknown key 'cxxx' in [tool.natpy.variants.a] (did you mean 'cxx'?)");
    for (const diag::Diagnostic& d : loaded.diagnostics) {
        NATPY_CHECK(d.stage == diag::Stage::Config);
        NATPY_REQUIRE(d.span.has_value());
        NATPY_CHECK_EQ(fs::path(d.span->file), dir / "pyproject.toml");
    }

    // An underscore for a hyphen is the most common slip.
    const Loaded underscore = load(dir, kProjectTable + "[tool.natpy]\nsource_paths = [\"src\"]\n");
    EXPECT_ERROR_AT(underscore.diagnostics, 6, 1, "did you mean 'source-paths'?");

    // Nothing close: no suggestion.
    const Loaded far = load(dir, kProjectTable + "[tool.natpy]\nzzzzzzzz = 1\n");
    NATPY_CHECK(errors_of(far.diagnostics).find("did you mean") == std::string::npos);
    EXPECT_ERROR_AT(far.diagnostics, 6, 1, "unknown key 'zzzzzzzz'");

    // The suggestions are the keys valid where the typo is: `inherits` is not one in [tool.natpy].
    const Loaded scoped = load(dir, kProjectTable + "[tool.natpy]\ninherit = \"a\"\n");
    EXPECT_ERROR_AT(scoped.diagnostics, 6, 1, "unknown key 'inherit' in [tool.natpy]");
    NATPY_CHECK(errors_of(scoped.diagnostics).find("did you mean") == std::string::npos);

    // TOML syntax errors are configuration errors too, with the parser's position.
    const Loaded syntax = load(dir, "[project]\nname = \"x\"\n[tool.natpy]\nmain = \n");
    NATPY_CHECK(!syntax.project.has_value());
    NATPY_CHECK(reported(syntax.diagnostics, diag::Severity::Error, 0, 0, "invalid TOML"));

    // A file without [tool.natpy] is not a NatPy project; without [project] it has no name.
    NATPY_CHECK(!load(dir, kProjectTable).project.has_value());
    EXPECT_ERROR(load(dir, kProjectTable).diagnostics, "no [tool.natpy] table");
    EXPECT_ERROR(load(dir, "[tool.natpy]\ntarget = \"x\"\n").diagnostics, "no [project] table");

    // A missing file.
    diag::DiagnosticSink sink;
    NATPY_CHECK(!load_project((dir / "absent.toml").string(), sink).has_value());
    EXPECT_ERROR(sink, "cannot read");
}

void test_file_forms() {
    const fs::path dir = new_project("file_forms");
    const std::string body =
        kProjectTable + "[tool.natpy]\ntarget = \"t\"\nmain = \"app.main\"\ncxxflags = [\"-DX\"]\n";

    // A UTF-8 byte-order mark and CRLF line endings are what Windows editors write.
    std::string crlf;
    for (char c : body) {
        if (c == '\n') crlf += '\r';
        crlf += c;
    }
    const ProjectFile with_bom = load_clean(dir, "\xEF\xBB\xBF" + crlf);
    NATPY_CHECK_EQ(join(resolve_ok(with_bom, "").child.cxxflags), "-DX");
    // Positions are unaffected by the carriage returns.
    const Loaded typo = load(dir, "\xEF\xBB\xBF" + kProjectTable + "[tool.natpy]\r\ntargt = 1\r\n");
    EXPECT_ERROR_AT(typo.diagnostics, 6, 1, "unknown key 'targt'");

    // The project may be named by a path with `..` in it; the root is the normalized directory.
    write_file(dir / "pyproject.toml", body);
    diag::DiagnosticSink sink;
    const std::optional<ProjectFile> roundabout =
        load_project((dir / ".." / dir.filename() / "pyproject.toml").string(), sink);
    NATPY_REQUIRE(roundabout.has_value());
    NATPY_CHECK_EQ(roundabout->root, norm(dir));
    NATPY_CHECK_EQ(fs::path(roundabout->file).lexically_normal(), (dir / "pyproject.toml").lexically_normal());

    // Dotted keys and inline tables spell the same model as headers, in the order they are written.
    const std::string dotted = kProjectTable +
                               "[tool.natpy]\nmain = \"app.main\"\n"
                               "variants.zeta = { target = \"x\", optimize = 2 }\n"
                               "variants.alpha.target = \"y\"\n"
                               "[tool.natpy.variants.mid]\ntarget = \"z\"\n";
    const ProjectFile spelled = load_clean(dir, dotted);
    NATPY_REQUIRE(spelled.variants.size() == 3);
    NATPY_CHECK_EQ(spelled.variants[0].name, "zeta");
    NATPY_CHECK_EQ(spelled.variants[1].name, "alpha");
    NATPY_CHECK_EQ(spelled.variants[2].name, "mid");
    NATPY_CHECK_EQ(resolve_ok(spelled, "zeta").child.optimize, "2");
    NATPY_CHECK_EQ(resolve_ok(spelled, "alpha").target, "y");
    NATPY_CHECK_EQ(resolve_ok(spelled, "mid").target, "z");

    // Duplicate tables and keys are TOML errors with the parser's position.
    const Loaded duplicate_key = load(dir, kProjectTable + "[tool.natpy]\ntarget = \"a\"\ntarget = \"b\"\n");
    NATPY_CHECK(!duplicate_key.project.has_value());
    EXPECT_ERROR_AT(duplicate_key.diagnostics, 7, 10, "invalid TOML");
    const Loaded duplicate_table = load(dir, kProjectTable + "[tool.natpy]\n[tool.natpy]\n");
    EXPECT_ERROR_AT(duplicate_table.diagnostics, 6, 1, "invalid TOML");

    // A project without variants is the base recipe, named "default" and the default.
    const ProjectFile single = load_clean(dir, body);
    NATPY_CHECK(single.variants.empty());
    NATPY_CHECK(single.derived.default_variant.empty());
    const ResolvedVariant base = resolve_ok(single, "");
    NATPY_CHECK_EQ(base.name, "default");
    NATPY_CHECK(base.is_default);
    EXPECT_ERROR(resolve(single, "nope").diagnostics, "unknown variant 'nope' (the project defines no variants)");
    EXPECT_ERROR(load(dir, body + "default-variant = \"nope\"\n").diagnostics,
                 "'default-variant' names unknown variant 'nope' (the project defines no variants)");
    diag::DiagnosticSink listing_sink;
    ResolveOptions listing;
    listing.interpolate = false;
    const auto listed = resolve_all_variants(single, cli::ParsedArgs{}, listing, listing_sink);
    NATPY_CHECK_EQ(errors_of(listing_sink), "");
    NATPY_REQUIRE(listed.has_value() && listed->size() == 1);
    NATPY_CHECK_EQ((*listed)[0].name, "default");
}

void test_type_errors() {
    const fs::path dir = new_project("types");
    const std::string toml = kProjectTable +
                             "[tool.natpy]\n"
                             "emit = \"exe\"\n"
                             "main = 7\n"
                             "optimize = true\n"
                             "lto = \"yes\"\n"
                             "debug = 1\n"
                             "jobs = \"many\"\n"
                             "sanitize = [\"address\", \"memory\"]\n"
                             "backends = [\"gc\", \"jit\"]\n"
                             "sources = [\"notes.txt\"]\n"
                             "target = \"bad label!\"\n"
                             "windows-toolchain = \"gcc\"\n"
                             "lto-cache = true\n"
                             "lib-flavor = 3\n"
                             "defines = { A = 1.5, \"bad name\" = 1 }\n"
                             "env = { NAME = 3 }\n"
                             "env-script = []\n"
                             "cxxflags = [\"-O2\", 3]\n"
                             "ldflags = \"-lm\"\n"
                             "include-dirs = { a = 1 }\n"
                             "version-source = \"svn\"\n"
                             "lib-name = \"not-an-identifier\"\n";
    const Loaded loaded = load(dir, toml);
    NATPY_CHECK(!loaded.project.has_value());
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "\"exe\"", "'emit' must be one of binary, library, static, shared");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "7\n", "'main' must be a string, found an integer");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "true\nlto",
                         "'optimize' must be a string or an integer, found a boolean");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "\"yes\"", "'lto' must be true or false, found a string");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "1\njobs", "'debug' must be true or false, found an integer");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "\"many\"", "'jobs' must be an integer");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "\"memory\"",
                         "'sanitize' entries must be address, undefined or thread");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "\"jit\"", "'backends' entries must be gc or no_gc");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "\"notes.txt\"",
                         "must name .c, .cpp, .cc, .cxx, .c++, .m or .mm files");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "\"bad label!\"", "'target' must be \"host\" or a label");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "\"gcc\"", "'windows-toolchain' must be 'mingw', 'msvc' or 'clang-cl'");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "true\nlib-flavor", "'lto-cache' is a directory, or false");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "3\ndefines", "'lib-flavor' must be a flavor id or a table");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "1.5",
                         "define 'A' must be a string, an integer or a boolean, found a float");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "\"bad name\"", "'bad name' is not a valid macro name");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "3 }", "environment variable 'NAME' must be a string");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "[]", "'env-script' must start with the script to run");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "3]", "'cxxflags' entries must be strings, found an integer");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "\"-lm\"", "'ldflags' must be an array of strings, found a string");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "{ a = 1 }",
                         "'include-dirs' must be an array of strings, found a table");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "\"svn\"", "'version-source' must be 'project', 'compiler' or 'git'");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "\"not-an-identifier\"", "'lib-name' must be an identifier");

    // optimize: the six strings and the integers 0 to 3.
    for (const char* value : {"\"0\"", "\"1\"", "\"2\"", "\"3\"", "\"s\"", "\"z\"", "0", "1", "2", "3"}) {
        load_clean(dir, kProjectTable + "[tool.natpy]\ntarget = \"t\"\noptimize = " + value + "\n");
    }
    for (const char* value : {"\"4\"", "\"fast\"", "4", "-1"}) {
        const Loaded bad = load(dir, kProjectTable + "[tool.natpy]\ntarget = \"t\"\noptimize = " + value + "\n");
        EXPECT_ERROR_AT(bad.diagnostics, 7, 12, "'optimize' must be 0, 1, 2, 3");
    }

    // A glob in `sources` only needs a recognized extension; a variable may supply it.
    load_clean(dir,
               kProjectTable + "[tool.natpy]\ntarget = \"t\"\nsources = [\"a/*.c\", \"b/**/*.mm\", \"c/${EXT}\"]\n");

    // lto-cache accepts a path or false; jobs -1 or more.
    load_clean(dir, kProjectTable + "[tool.natpy]\ntarget = \"t\"\nlto-cache = false\njobs = -1\n");
    load_clean(dir, kProjectTable + "[tool.natpy]\ntarget = \"t\"\nlto-cache = \"build/lto\"\njobs = 4\n");
    NATPY_CHECK(!load(dir, kProjectTable + "[tool.natpy]\ntarget = \"t\"\njobs = -2\n").project.has_value());
    EXPECT_ERROR_AT(load(dir, kProjectTable + "[tool.natpy]\ntarget = \"t\"\njobs = 99999999999\n").diagnostics, 7, 8,
                    "'jobs' must be -1 (all cores) or a non-negative integer");

    // `main` is a dotted module name; one that holds a variable is checked once the variable is expanded.
    const std::string head = kProjectTable + "[tool.natpy]\ntarget = \"t\"\n";
    EXPECT_ERROR_AT(load(dir, head + "main = \"not a module\"\n").diagnostics, 7, 8,
                    "'main' must be a dotted module name");
    EXPECT_ERROR_AT(load(dir, head + "main = \"pkg..mod\"\n").diagnostics, 7, 8, "'main' must be a dotted module name");
    EXPECT_ERROR_AT(load(dir, head + "main = \"1pkg.mod\"\n").diagnostics, 7, 8, "found '1pkg.mod'");
    const ProjectFile entry = load_clean(dir, head + "main = \"${NATPY_TEST_ENTRY:-app.main}\"\n");
    unset_env("NATPY_TEST_ENTRY");
    NATPY_CHECK_EQ(resolve_ok(entry, "").child.main_module, "app.main");
    set_env("NATPY_TEST_ENTRY", "pkg.sub.mod");
    NATPY_CHECK_EQ(resolve_ok(entry, "").child.main_module, "pkg.sub.mod");
    set_env("NATPY_TEST_ENTRY", "not a module");
    EXPECT_ERROR_AT(resolve(entry, "").diagnostics, 7, 8,
                    "'main' must be a dotted module name such as \"app.main\", found 'not a module'");
    unset_env("NATPY_TEST_ENTRY");

    // A sanitizer comes from `sanitize`, never from the C++ flags: the stdlib flavor follows it.
    EXPECT_ERROR_AT(load(dir, head + "cxxflags = [\"-O2\", \"-fsanitize=address\"]\n").diagnostics, 7, 20,
                    "'cxxflags' cannot carry '-fsanitize=address'");
    EXPECT_ERROR_AT(load(dir, head + "ccflags = [\"-fsanitize=thread\"]\n").diagnostics, 7, 12,
                    "write sanitize = [...] instead");
    load_clean(dir, head + "ldflags = [\"-fsanitize=address\"]\nsanitize = [\"address\"]\n");

    // An empty string in a list of paths or arguments is never meant.
    EXPECT_ERROR_AT(load(dir, head + "cxxflags = [\"-O2\", \"\"]\n").diagnostics, 7, 20,
                    "'cxxflags' entries must not be empty");
    EXPECT_ERROR_AT(load(dir, head + "include-dirs = [\"\"]\n").diagnostics, 7, 17,
                    "'include-dirs' entries must not be empty");
    EXPECT_ERROR_AT(load(dir, head + "sources = [\"\"]\n").diagnostics, 7, 12, "'sources' entries must not be empty");
    EXPECT_ERROR_AT(load(dir, head + "cxx = \"\"\n").diagnostics, 7, 7, "'cxx' must not be empty");
    EXPECT_ERROR_AT(load(dir, head + "env-script = [\"\", \"x64\"]\n").diagnostics, 7, 14,
                    "'env-script' must start with the script to run");

    // The other value checks, each alone so the position is the offending value's (or key's).
    const auto rejects = [&](const std::string& body, int line, int column, std::string_view message) {
        const Loaded bad = load(dir, head + body);
        NATPY_CHECK(!bad.project.has_value());
        EXPECT_ERROR_AT(bad.diagnostics, line, column, message);
    };
    rejects("backends = []\n", 7, 12, "'backends' must name at least one of gc, no_gc");
    rejects("backends = [\"gc\", \"gc\"]\n", 7, 19, "'backends' lists 'gc' twice");
    rejects("lto-cache = \"\"\n", 7, 13, "'lto-cache' must not be empty");
    rejects("lto-cache = 3\n", 7, 13, "'lto-cache' must be a path or false, found an integer");
    rejects("lto-cache = true\n", 7, 13, "'lto-cache' is a directory, or false");
    rejects("env = { \"A=B\" = \"x\" }\n", 7, 9, "'A=B' is not a valid environment variable name");
    rejects("lib-flavor = \"\"\n", 7, 14, "'lib-flavor' must not be empty");
    rejects("lib-flavor = { liba = \"\" }\n", 7, 23, "the flavor of 'liba' must be a non-empty string");
    rejects("out-dir = \"\"\n", 7, 11, "'out-dir' must not be empty");
    rejects("wheel-dir = \"\"\n", 7, 13, "'wheel-dir' must not be empty");
    rejects("venv = \"\"\n", 7, 8, "'venv' must not be empty");
    rejects("default-variant = \"\"\n", 7, 19, "'default-variant' must not be empty");
    rejects("[tool.natpy.variants.v]\ninherits = \"bad name\"\n", 8, 12,
            "'inherits' must name a variant, found 'bad name'");
    rejects("[tool.natpy.variants.v]\nci-label = \"\"\n", 8, 12, "'ci-label' must not be empty");

    // [tool.natpy.ci]: its four keys, a typo among them, and the empty string.
    const ProjectFile ci = load_clean(dir, head +
                                               "plain-dependencies = [\"numpy\", \"my_lib.core\"]\n"
                                               "[tool.natpy.ci]\n"
                                               "default-label = \"gpu\"\n"
                                               "natpy-group = \"compiler\"\n"
                                               "index-url = \"https://example.org/simple\"\n"
                                               "publish-url = \"https://example.org/upload\"\n");
    NATPY_CHECK_EQ(ci.ci.default_label.value.value_or(""), "gpu");
    NATPY_CHECK_EQ(ci.ci.natpy_group.value.value_or(""), "compiler");
    NATPY_CHECK_EQ(ci.ci.index_url.value.value_or(""), "https://example.org/simple");
    NATPY_CHECK_EQ(ci.ci.publish_url.value.value_or(""), "https://example.org/upload");
    NATPY_CHECK_EQ(ci.ci.natpy_group.pos, (Pos{10, 15}));
    NATPY_REQUIRE(ci.plain_dependencies.has() && ci.plain_dependencies.value->size() == 2);
    NATPY_CHECK_EQ((*ci.plain_dependencies.value)[1].value, "my_lib.core");
    for (const char* key : {"default-label", "natpy-group", "index-url", "publish-url"}) {
        rejects(std::string("[tool.natpy.ci]\n") + key + " = \"\"\n", 8, static_cast<int>(std::string(key).size()) + 4,
                std::string("'") + key + "' must not be empty");
    }
    rejects("[tool.natpy.ci]\ndefault-lable = \"x\"\n", 8, 1,
            "unknown key 'default-lable' in [tool.natpy.ci] (did you mean 'default-label'?)");
    rejects("[tool.natpy.ci]\nnatpy-group = 1\n", 8, 15, "'natpy-group' must be a string, found an integer");

    // Interpolation never touches the variant's role: a ci-label is a label, not a path.
    const ProjectFile labelled = load_clean(dir, head + "[tool.natpy.variants.v]\nci-label = \"${NOT_A_VARIABLE}\"\n");
    NATPY_CHECK_EQ(resolve_ok(labelled, "v").ci_label, "${NOT_A_VARIABLE}");
}

// Documents with the wrong shape in a place the reader dereferences: each must be rejected with a located error, and
// none may end in an exception.
void test_malformed_documents() {
    const fs::path dir = new_project("malformed");
    const std::string project = "[project]\nname = \"x\"\nversion = \"1\"\n";
    struct Case {
        std::string toml;
        const char* needle;
    };
    const std::vector<Case> cases = {
        {"[tool]\nnatpy = 1\n", "'natpy' must be a table"},
        {project + "[tool.natpy]\nvariants = [1]\n", "'variants' must be a table of variants, found an array"},
        {project + "[[tool.natpy.variants]]\nname = \"a\"\n", "'variants' must be a table of variants"},
        {project + "[tool.natpy.variants.a]\ninherits = 1\n", "'inherits' must be a string, found an integer"},
        {project + "[tool.natpy.variants.a]\npublish = \"yes\"\n", "'publish' must be true or false"},
        {project + "[tool.natpy.variants.a]\nci-label = 3\n", "'ci-label' must be a string"},
        {project + "[tool.natpy.variants.a]\nenv = []\n", "'env' must be a table of NAME"},
        {project + "[tool.natpy]\nci = 3\n", "'ci' must be a table"},
        {project + "[tool.natpy.ci]\nunknown = \"x\"\n", "unknown key 'unknown' in [tool.natpy.ci]"},
        {project + "[tool.natpy.ci]\ndefault-label = 3\n", "'default-label' must be a string"},
        {project + "[tool.natpy]\ndefines = []\n", "'defines' must be a table of NAME = value, found an array"},
        {project + "[tool.natpy]\nlib-flavor = []\n", "'lib-flavor' must be a flavor id or a table"},
        {project + "[tool.natpy]\nlib-flavor = { liba = 3 }\n", "the flavor of 'liba' must be a non-empty string"},
        {project + "[tool.natpy]\nsources = [[\"a.c\"]]\n", "'sources' entries must be strings, found an array"},
        {project + "[tool.natpy]\njobs = 2024-01-01\n", "'jobs' must be an integer, found a date or time"},
        {project + "[tool.natpy]\ntarget = 1.5\n", "'target' must be a string, found a float"},
        {project + "[tool.natpy]\nplain-dependencies = [\"not valid!\"]\n", "is not a valid distribution name"},
        {project + "[tool.natpy]\ndefault-variant = 1\n", "'default-variant' must be a string"},
        {project + "[tool.natpy]\nlib-name = \"\"\n", "'lib-name' must be an identifier"},
        {"[project]\nname = 1\n[tool.natpy]\n", "'name' must be a string, found an integer"},
        {"[project]\nname = \"x\"\nauthors = {}\n[tool.natpy]\n", "'authors' must be an array of"},
        {"[project]\nname = \"x\"\nurls = []\n[tool.natpy]\n", "'urls' must be a table of label"},
        {"[project]\nname = \"x\"\nurls = { a = 1 }\n[tool.natpy]\n", "'a' must be a string, found an integer"},
        {"[project]\nname = \"x\"\ndependencies = \"y\"\n[tool.natpy]\n", "'dependencies' must be an array of strings"},
        {"[project]\nname = \"x\"\noptional-dependencies = []\n[tool.natpy]\n",
         "'optional-dependencies' must be a table"},
        {"[project]\nname = \"x\"\noptional-dependencies = { a = \"y\" }\n[tool.natpy]\n",
         "'a' must be an array of strings"},
        {"[project]\nname = \"x\"\ndynamic = \"version\"\n[tool.natpy]\n", "'dynamic' must be an array of strings"},
        {"[project]\nname = \"x\"\nlicense = 3\n[tool.natpy]\n", "'license' must be an SPDX expression"},
        {"[project]\nname = \"x\"\nreadme = 3\n[tool.natpy]\n", "'readme' must be a path or a table"},
        {"project = 1\n[tool.natpy]\n", "'project' must be a table"},
        // Shapes toml++ itself asserts against (a table header not starting with a key character, a '}' where an
        // array element starts): an ordinary syntax error, not an abort of natpy.
        {project + "[tool.natpy]\n[.variants.a]\n", "invalid TOML"},
        {project + "[tool.natpy]\n[ .variants]\n", "invalid TOML"},
        {project + "[tool.natpy]\n[$x]\n", "invalid TOML"},
        {project + "[tool.natpy]\n[\n", "invalid TOML"},
        {project + "[tool.natpy]\n[[.variants]]\n", "invalid TOML"},
        {project + "[tool.natpy]\ncxxflags = [\"-a\", }]\n", "invalid TOML"},
        {project + "[tool.natpy]\ncxxflags = [}]\n", "invalid TOML"},
        {project + "[tool.natpy]\nenv = { A = }\n", "invalid TOML"},
    };
    for (const Case& test_case : cases) {
        const Loaded loaded = load(dir, test_case.toml);
        if (loaded.project.has_value() ||
            !reported(loaded.diagnostics, diag::Severity::Error, 0, 0, test_case.needle)) {
            natpy::test::report_failure(__FILE__, __LINE__,
                                        std::string("expected an error containing \"") + test_case.needle +
                                            "\" for:\n" + test_case.toml + "got:\n" + describe_all(loaded.diagnostics));
        }
        NATPY_CHECK(!reported(loaded.diagnostics, diag::Severity::Error, 0, 0, "unexpected failure"));
        for (const diag::Diagnostic& d : loaded.diagnostics) {
            if (d.severity == diag::Severity::Error && d.message.find("no [project] table") == std::string::npos &&
                d.message.find("no [tool.natpy] table") == std::string::npos) {
                NATPY_CHECK(d.span.has_value() && d.span->line.value_or(0) > 0);  // every error is located
            }
        }
    }
}

// Damaged copies of the two documented projects -- cut anywhere, or with one line missing -- must load or fail with
// diagnostics, and whatever loads must resolve or fail with diagnostics; nothing may throw or crash.
void test_damaged_documents() {
    const fs::path dir = new_project("damaged");
    const std::string documents[] = {kConsumerExample, kStdlibProject};
    std::size_t loaded_count = 0;
    std::size_t failed_count = 0;
    for (const std::string& document : documents) {
        std::vector<std::string> variants;
        for (std::size_t cut = 0; cut <= document.size(); cut += 17) variants.push_back(document.substr(0, cut));
        std::size_t line_start = 0;
        while (line_start < document.size()) {
            const std::size_t line_end = document.find('\n', line_start);
            const std::size_t next = line_end == std::string::npos ? document.size() : line_end + 1;
            variants.push_back(document.substr(0, line_start) + document.substr(next));
            line_start = next;
        }
        for (const std::string& text : variants) {
            Loaded loaded = load(dir, text);
            NATPY_CHECK(!reported(loaded.diagnostics, diag::Severity::Error, 0, 0, "unexpected failure"));
            if (!loaded.project.has_value()) {
                NATPY_CHECK(!errors_of(loaded.diagnostics).empty());
                ++failed_count;
                continue;
            }
            ++loaded_count;
            ResolveOptions listing;
            listing.interpolate = false;
            listing.compiler_version = "1.0";
            diag::DiagnosticSink sink;
            const auto all = resolve_all_variants(*loaded.project, cli::ParsedArgs{}, listing, sink);
            NATPY_CHECK(!reported(sink, diag::Severity::Error, 0, 0, "unexpected failure"));
            NATPY_CHECK_EQ(all.has_value(), errors_of(sink).empty());
        }
    }
    NATPY_CHECK(loaded_count > 5);  // some damaged copies still describe a valid (smaller) project
    NATPY_CHECK(failed_count > 50);
}

void test_scopes() {
    const fs::path dir = new_project("scopes");
    // Base-only keys are errors in a variant, variant-only keys are errors in [tool.natpy].
    const std::string toml = kProjectTable +
                             "[tool.natpy]\n"
                             "inherits = \"a\"\n"
                             "ci-label = \"x\"\n"
                             "publish = false\n"
                             "[tool.natpy.variants.a]\n"
                             "lib-name = \"x\"\n"
                             "out-dir = \"o\"\n"
                             "variants = {}\n"
                             "default-variant = \"a\"\n"
                             "target = \"t\"\n";
    const Loaded loaded = load(dir, toml);
    NATPY_CHECK(!loaded.project.has_value());
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "inherits",
                         "'inherits' is only valid in a [tool.natpy.variants.<name>] table");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "ci-label",
                         "'ci-label' is only valid in a [tool.natpy.variants.<name>] table");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "publish",
                         "'publish' is only valid in a [tool.natpy.variants.<name>] table");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "lib-name",
                         "'lib-name' is only valid in [tool.natpy], not in a variant");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "out-dir",
                         "'out-dir' is only valid in [tool.natpy], not in a variant");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "variants = {}",
                         "'variants' is only valid in [tool.natpy], not in a variant");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "default-variant",
                         "'default-variant' is only valid in [tool.natpy]");

    // Variant names and shapes.
    const std::string names = kProjectTable +
                              "[tool.natpy.variants.\"has space\"]\n"
                              "target = \"t\"\n"
                              "[tool.natpy.variants]\n"
                              "scalar = 1\n";
    const Loaded bad_names = load(dir, names);
    NATPY_CHECK(!bad_names.project.has_value());
    EXPECT_ERROR_AT_TEXT(bad_names.diagnostics, names, "\"has space\"",
                         "variant name 'has space' must consist of letters");
    EXPECT_ERROR_AT_TEXT(bad_names.diagnostics, names, "1\n", "variant 'scalar' must be a table");

    // Names that differ only in case would share a build directory on a case-insensitive file system.
    const std::string cases = kProjectTable +
                              "[tool.natpy]\ntarget = \"t\"\n"
                              "[tool.natpy.variants.Alpha]\n"
                              "[tool.natpy.variants.alpha]\n";
    const Loaded cased = load(dir, cases);
    NATPY_CHECK(!cased.project.has_value());
    EXPECT_ERROR_AT_TEXT(cased.diagnostics, cases, "[tool.natpy.variants.alpha]",
                         "variants 'Alpha' and 'alpha' differ only in case");
}

void test_inherits() {
    const fs::path dir = new_project("inherits");
    const std::string unknown = kProjectTable +
                                "[tool.natpy]\ntarget = \"t\"\n"
                                "[tool.natpy.variants.a]\n"
                                "inherits = \"missing\"\n";
    const Loaded unknown_loaded = load(dir, unknown);
    NATPY_CHECK(!unknown_loaded.project.has_value());
    EXPECT_ERROR_AT_TEXT(unknown_loaded.diagnostics, unknown, "\"missing\"",
                         "variant 'a' inherits unknown variant 'missing' (defined: a)");

    const std::string self = kProjectTable +
                             "[tool.natpy]\ntarget = \"t\"\n"
                             "[tool.natpy.variants.a]\n"
                             "inherits = \"a\"\n";
    const Loaded self_loaded = load(dir, self);
    NATPY_CHECK(!self_loaded.project.has_value());
    EXPECT_ERROR_AT_TEXT(self_loaded.diagnostics, self, "\"a\"", "variant 'a' inherits itself");

    // A cycle is reported once, at the inherits of its first-declared variant.
    const std::string cycle = kProjectTable +
                              "[tool.natpy]\ntarget = \"t\"\n"
                              "[tool.natpy.variants.b]\n"
                              "inherits = \"c\"\n"
                              "[tool.natpy.variants.c]\n"
                              "inherits = \"a\"\n"
                              "[tool.natpy.variants.a]\n"
                              "inherits = \"b\"\n"
                              "[tool.natpy.variants.fine]\n"
                              "inherits = \"a\"\n";
    const Loaded cycle_loaded = load(dir, cycle);
    NATPY_CHECK(!cycle_loaded.project.has_value());
    NATPY_CHECK_EQ(errors_of(cycle_loaded.diagnostics).size() > 0, true);
    EXPECT_ERROR_AT_TEXT(cycle_loaded.diagnostics, cycle, "\"c\"",
                         "variants inherit each other in a cycle: b -> c -> a -> b");
    std::size_t count = 0;
    for (const diag::Diagnostic& d : cycle_loaded.diagnostics) {
        if (d.severity == diag::Severity::Error) ++count;
    }
    NATPY_CHECK_EQ(count, 1u);

    // A long chain resolves root first: each link overrides the one below it.
    const std::string chain =
        kProjectTable + "[tool.natpy]\ntarget = \"t\"\nmain = \"app.main\"\noptimize = 0\ncxxflags = [\"-base\"]\n"
                        "[tool.natpy.variants.root]\noptimize = 1\ncxxflags = [\"-root\"]\n"
                        "[tool.natpy.variants.mid]\ninherits = \"root\"\ncxxflags = [\"-mid\"]\n"
                        "[tool.natpy.variants.leaf]\ninherits = \"mid\"\noptimize = 3\ncxxflags = [\"-leaf\"]\n";
    const ProjectFile project = load_clean(dir, chain);
    const ResolvedVariant leaf = resolve_ok(project, "leaf");
    NATPY_CHECK_EQ(leaf.child.optimize, "3");
    NATPY_CHECK_EQ(join(leaf.child.cxxflags), "-base|-root|-mid|-leaf");
    const ResolvedVariant mid = resolve_ok(project, "mid");
    NATPY_CHECK_EQ(mid.child.optimize, "1");
    NATPY_CHECK_EQ(join(mid.child.cxxflags), "-base|-root|-mid");
    NATPY_CHECK_EQ(mid.flavor, "o1");
    NATPY_CHECK_EQ(leaf.flavor, "o3");

    // Several variants and no default-variant: no default. `default-variant` must name a variant.
    NATPY_CHECK(project.derived.default_variant.empty());
    const std::string variants_start = "[tool.natpy.variants.root]";
    const std::size_t split = chain.find(variants_start);
    const std::string head = chain.substr(0, split);
    const std::string variants = chain.substr(split);
    const std::string unknown_default = head + "default-variant = \"nope\"\n" + variants;
    const Loaded unknown_default_loaded = load(dir, unknown_default);
    NATPY_CHECK(!unknown_default_loaded.project.has_value());
    EXPECT_ERROR_AT_TEXT(unknown_default_loaded.diagnostics, unknown_default, "\"nope\"",
                         "'default-variant' names unknown variant 'nope' (defined: root, mid, leaf)");
    const ProjectFile defaulted = load_clean(dir, head + "default-variant = \"leaf\"\n" + variants);
    NATPY_CHECK_EQ(defaulted.derived.default_variant, "leaf");
    NATPY_CHECK(resolve_ok(defaulted, "leaf").is_default);
    NATPY_CHECK(!resolve_ok(defaulted, "mid").is_default);

    // An unknown variant name on the command line.
    const Resolved unknown_variant = resolve(project, "nope");
    NATPY_CHECK(!unknown_variant.variant.has_value());
    EXPECT_ERROR(unknown_variant.diagnostics, "unknown variant 'nope' (defined: root, mid, leaf)");
}

void test_project_metadata() {
    const fs::path dir = new_project("metadata");
    write_file(dir / "README.md", "# demo\n");
    write_file(dir / "docs" / "README.rst", "demo\n");
    write_file(dir / "LICENSE", "text\n");
    write_file(dir / "LICENSES" / "MIT.txt", "mit\n");
    write_file(dir / "LICENSES" / "sub" / "extra.txt", "extra\n");
    const std::string toml =
        "[project]\n"
        "name = \"Meta_Lib.Core\"\n"
        "version = \"1.0-RC1\"\n"
        "description = \"A thing\"\n"
        "readme = \"README.md\"\n"
        "license = \"MIT OR (Apache-2.0 WITH LLVM-exception)\"\n"
        "license-files = [\"LICEN*\", \"LICENSES/**\"]\n"
        "authors = [{ name = \"Ferris\", email = \"ferris@example.org\" }, { name = \"Only Name\" }]\n"
        "maintainers = [{ email = \"m@example.org\" }]\n"
        "keywords = [\"a\", \"b\"]\n"
        "classifiers = [\"Programming Language :: Python :: 3\"]\n"
        "urls = { Homepage = \"https://example.org\", \"Source Code\" = \"https://example.org/src\" }\n"
        "requires-python = \">=3.12,<4\"\n"
        "dependencies = [\"otherlib>=2\", \"x[e1,e2]>=1 ; sys_platform == 'win32'\"]\n"
        "[project.optional-dependencies]\n"
        "extra-one = [\"y\"]\n"
        "Extra_Two = [\"z>=3\"]\n"
        "[tool.natpy]\n"
        "target = \"t\"\n";
    const ProjectFile project = load_clean(dir, toml);
    const ProjectMetadata& meta = project.project;
    NATPY_CHECK_EQ(meta.name.value, "Meta_Lib.Core");
    NATPY_CHECK_EQ(meta.name.pos, (Pos{2, 8}));
    NATPY_CHECK_EQ(project.derived.dist, "meta-lib-core");
    NATPY_CHECK_EQ(project.derived.lib_name, "meta_lib_core");
    NATPY_CHECK_EQ(meta.version.value.value_or(""), "1.0-RC1");  // as written; canonicalized when resolved
    NATPY_CHECK_EQ(meta.description, "A thing");
    NATPY_CHECK_EQ(meta.readme_file, "README.md");
    NATPY_CHECK_EQ(meta.readme_content_type, "text/markdown");
    NATPY_CHECK_EQ(meta.license_expression, "MIT OR (Apache-2.0 WITH LLVM-exception)");
    NATPY_CHECK_EQ(join(meta.license_files), "LICENSE|LICENSES/MIT.txt|LICENSES/sub/extra.txt");
    NATPY_REQUIRE(meta.authors.size() == 2);
    NATPY_CHECK_EQ(meta.authors[0].name, "Ferris");
    NATPY_CHECK_EQ(meta.authors[0].email, "ferris@example.org");
    NATPY_CHECK_EQ(meta.authors[1].name, "Only Name");
    NATPY_CHECK(meta.authors[1].email.empty());
    NATPY_REQUIRE(meta.maintainers.size() == 1);
    NATPY_CHECK(meta.maintainers[0].name.empty());
    NATPY_CHECK_EQ(join(meta.keywords), "a|b");
    NATPY_CHECK_EQ(join(meta.classifiers), "Programming Language :: Python :: 3");
    NATPY_REQUIRE(meta.urls.size() == 2);
    NATPY_CHECK_EQ(meta.urls[0].first, "Homepage");
    NATPY_CHECK_EQ(meta.urls[1].first, "Source Code");
    NATPY_CHECK_EQ(meta.requires_python, ">=3.12,<4");
    NATPY_REQUIRE(meta.dependencies.size() == 2);
    NATPY_CHECK_EQ(meta.dependencies[1].value, "x[e1,e2]>=1 ; sys_platform == 'win32'");
    NATPY_REQUIRE(meta.optional_dependencies.size() == 2);
    NATPY_CHECK_EQ(meta.optional_dependencies[1].extra, "Extra_Two");
    NATPY_CHECK_EQ(meta.optional_dependencies[1].requirements[0].value, "z>=3");

    // Other readme spellings.
    const std::string rst = "[project]\nname = \"m\"\nversion = \"1\"\nreadme = { file = \"docs/README.rst\" "
                            "}\n[tool.natpy]\ntarget = \"t\"\n";
    NATPY_CHECK_EQ(load_clean(dir, rst).project.readme_content_type, "text/x-rst");
    const std::string typed = "[project]\nname = \"m\"\nversion = \"1\"\nreadme = { file = \"LICENSE\", content-type = "
                              "\"text/plain; charset=UTF-8\" }\n[tool.natpy]\ntarget = \"t\"\n";
    NATPY_CHECK_EQ(load_clean(dir, typed).project.readme_content_type, "text/plain; charset=UTF-8");

    // The legacy license table: text only.
    const std::string legacy = "[project]\nname = \"m\"\nversion = \"1\"\nlicense = { text = \"Proprietary\" "
                               "}\n[tool.natpy]\ntarget = \"t\"\n";
    NATPY_CHECK_EQ(load_clean(dir, legacy).project.license_text, "Proprietary");
}

void test_project_metadata_errors() {
    const fs::path dir = new_project("metadata_errors");
    write_file(dir / "README.md", "# demo\n");
    write_file(dir / "notes.xyz", "x\n");
    write_file(g_root / "outside.md", "outside\n");
    const std::string toml =
        "[project]\n"
        "name = \"bad name\"\n"
        "version = \"one\"\n"
        "description = \"multi\\nline\"\n"
        "readme = \"missing.md\"\n"
        "license = \"MIT AND\"\n"
        "license-files = [\"NOPE*\", \"../outside.md\"]\n"
        "authors = [{ name = \"A\", mail = \"x\" }, {}, { email = \"not an email\" }, \"plain\"]\n"
        "keywords = [\"a,b\"]\n"
        "requires-python = \"3.12\"\n"
        "dependencies = [\"good\", \"bad dep!\", \"pkg @ https://example.org/pkg.whl\"]\n"
        "dynamic = [\"version\", \"dependencies\"]\n"
        "scripts = { run = \"x:y\" }\n"
        "gui-scripts = { run = \"x:y\" }\n"
        "entry-points = { a = { b = \"c:d\" } }\n"
        "bogus = 1\n"
        "[project.optional-dependencies]\n"
        "a-b = [\"x\"]\n"
        "A_B = [\"y\"]\n"
        "ok = [\"z\", \"@bad\"]\n"
        "[tool.natpy]\n"
        "target = \"t\"\n";
    const Loaded loaded = load(dir, toml);
    NATPY_CHECK(!loaded.project.has_value());
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "\"bad name\"", "'name' 'bad name' is not a valid project name");
    NATPY_CHECK(errors_of(loaded.diagnostics).find("needs a 'name'") == std::string::npos);
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "\"one\"", "'version' 'one' is not a PEP 440 version");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "\"multi", "'description' must be a single line");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "\"missing.md\"", "readme file 'missing.md' does not exist");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "\"MIT AND\"", "'license' must be an SPDX license expression");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "\"NOPE*\"", "'license-files' entry 'NOPE*' matches no file");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "\"../outside.md\"",
                         "must be relative to, and inside, the project directory");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "mail",
                         "unknown key 'mail' in 'authors' entry (did you mean 'email'?)");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "{}", "'authors' entries need a name or an email");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "\"not an email\"", "is not a valid email address");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "\"plain\"", "'authors' entries must be tables, found a string");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "\"a,b\"",
                         "'keywords' entry 'a,b' must be a non-empty single-line word without commas");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "\"3.12\"", "'requires-python' '3.12' is not a version specifier");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "\"bad dep!\"", "invalid requirement 'bad dep!'");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "\"pkg @", "URL requirements are not supported");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "\"dependencies\"]",
                         "only 'version' may be dynamic, found 'dependencies'");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "scripts",
                         "'scripts' is not supported: a NatPy library ships no Python entry points");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "gui-scripts", "'gui-scripts' is not supported");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "entry-points", "'entry-points' is not supported");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "bogus", "unknown key 'bogus' in [project]");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "A_B",
                         "extras 'a-b' and 'A_B' are the same extra once normalized ('a-b')");
    EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "\"@bad\"", "invalid requirement '@bad'");

    // Each of these alone: the readme escape and the unknown content type, name required, license table with file.
    const auto bad_project = [&](const std::string& body) {
        return load(dir, "[project]\n" + body + "[tool.natpy]\ntarget = \"t\"\n");
    };
    EXPECT_ERROR(bad_project("name = \"m\"\nreadme = \"../outside.md\"\n").diagnostics,
                 "must be a file inside the project directory");
    EXPECT_ERROR(bad_project("name = \"m\"\nreadme = \"notes.xyz\"\n").diagnostics,
                 "the content type of readme 'notes.xyz' is unknown");
    EXPECT_ERROR(bad_project("name = \"m\"\nreadme = { text = \"hi\", content-type = \"text/plain\" }\n").diagnostics,
                 "inline readme text is not supported");
    EXPECT_ERROR(
        bad_project("name = \"m\"\nreadme = { file = \"README.md\", content-type = \"text/html\" }\n").diagnostics,
        "must be text/markdown, text/x-rst or text/plain");
    EXPECT_ERROR(bad_project("version = \"1\"\n").diagnostics, "[project] needs a 'name'");
    EXPECT_ERROR(bad_project("name = \"m\"\nlicense = { file = \"LICENSE\" }\n").diagnostics,
                 "license files belong in 'license-files'");
    EXPECT_ERROR(bad_project("name = \"m\"\ndynamic = [\"version\"]\nversion = \"1\"\n").diagnostics,
                 "listed in 'dynamic' but is also set");

    // The wrong shape of a readme, a license, a person, an extra and a URL, each alone.
    const auto rejects = [&](const std::string& body, std::string_view message) {
        const Loaded bad = bad_project("name = \"m\"\n" + body);
        NATPY_CHECK(!bad.project.has_value());
        EXPECT_ERROR(bad.diagnostics, message);
    };
    rejects("readme = {}\n", "'readme' needs a 'file'");
    rejects("readme = { fyle = \"README.md\" }\n", "unknown key 'fyle' in 'readme' (did you mean 'file'?)");
    rejects("readme = { file = 3 }\n", "'file' must be a string, found an integer");
    rejects("readme = 3\n", "'readme' must be a path or a table, found an integer");
    rejects("license = { foo = \"x\" }\n", "unknown key 'foo' in 'license'");
    rejects("license = 3\n", "'license' must be an SPDX expression or { text = \"...\" }, found an integer");
    rejects("authors = [{ name = \"a\\nb\" }]\n", "'name' must be a single line");
    rejects("authors = { name = \"a\" }\n", "'authors' must be an array of { name = \"...\", email = \"...\" } tables");
    rejects("[project.optional-dependencies]\n\"bad name!\" = [\"x\"]\n", "'bad name!' is not a valid extra name");
    rejects("urls = { \"a,b\" = \"https://example.org\" }\n", "url 'a,b' needs a label without commas");
    rejects("urls = { Home = \"https://example.org\\nx\" }\n", "url 'Home' needs a label without commas");
    rejects("keywords = [\"\"]\n", "'keywords' entry '' must be a non-empty single-line word without commas");
    rejects("classifiers = [\"a\\nb\"]\n", "'classifiers' entry 'a\nb' must be a non-empty single line");

    // SPDX expressions: parentheses nest within reason.
    const auto parenthesized = [](int levels) {
        return std::string(static_cast<std::size_t>(levels), '(') + "MIT" +
               std::string(static_cast<std::size_t>(levels), ')');
    };
    load_clean(dir, "[project]\nname = \"m\"\nlicense = \"" + parenthesized(5) + "\"\n[tool.natpy]\ntarget = \"t\"\n");
    EXPECT_ERROR(bad_project("name = \"m\"\nlicense = \"" + parenthesized(100000) + "\"\n").diagnostics,
                 "'license' must be an SPDX license expression");

    // A version is optional until a library needs one.
    load_clean(dir, "[project]\nname = \"m\"\n[tool.natpy]\ntarget = \"t\"\nmain = \"app.main\"\n");
    // The requires-python forms PEP 440 allows.
    for (const char* spec : {">=3.12", "~=3.10", ">=3.9,<4", "==3.*", "!=3.0.*, >=3", "<4"}) {
        load_clean(dir, std::string("[project]\nname = \"m\"\nrequires-python = \"") + spec +
                            "\"\n[tool.natpy]\ntarget = \"t\"\n");
    }
}

void test_build_system_and_own_extras_warnings() {
    const fs::path dir = new_project("warnings");
    const std::string build_system = kProjectTable +
                                     "[build-system]\n"
                                     "requires = [\"setuptools\"]\n"
                                     "[tool.natpy]\ntarget = \"t\"\nmain = \"app.main\"\n";
    const Loaded loaded = load(dir, build_system);
    NATPY_CHECK(loaded.project.has_value());
    NATPY_CHECK_EQ(errors_of(loaded.diagnostics), "");
    EXPECT_WARNING_AT(loaded.diagnostics, 5, 1, "[build-system] is not used by NatPy projects");

    // A library dependency that names one of the library's own target extras is a warning.
    const std::string own = "[project]\nname = \"lib\"\nversion = \"1.0\"\n"
                            "dependencies = [\"other[ps5]>=2\", \"fine>=1\", \"third[Windows_X86_64_msvc, ps5]\"]\n"
                            "[project.optional-dependencies]\nps5 = [\"other[ps5]\"]\n"
                            "[tool.natpy]\n"
                            "[tool.natpy.variants.ps5-o0]\ntarget = \"ps5\"\n"
                            "[tool.natpy.variants.msvc-o0]\ntarget = \"windows-x86_64-msvc\"\n"
                            "[tool.natpy.variants.unpublished]\ntarget = \"other-target\"\npublish = false\n";
    const Loaded owned = load(dir, own);
    NATPY_CHECK(owned.project.has_value());
    NATPY_CHECK_EQ(errors_of(owned.diagnostics), "");
    EXPECT_WARNING_AT(owned.diagnostics, 4, 17, "names 'ps5', one of this library's own target extras");
    EXPECT_WARNING_AT(owned.diagnostics, 4, 45, "names 'Windows_X86_64_msvc'");
    EXPECT_WARNING_AT(owned.diagnostics, 4, 45, "names 'ps5'");
    NATPY_CHECK_EQ(warnings_of(owned.diagnostics).find("fine"), std::string::npos);
    NATPY_CHECK_EQ(warnings_of(owned.diagnostics).find("other-target"), std::string::npos);

    // An application (no library variant) lists whatever extras it likes: it has no extras of its own.
    const std::string app = "[project]\nname = \"app\"\nversion = \"1.0\"\ndependencies = [\"other[ps5]>=2\"]\n"
                            "[tool.natpy]\nmain = \"app.main\"\ntarget = \"ps5\"\n";
    NATPY_CHECK_EQ(describe_all(load(dir, app).diagnostics), "");
}

// ---------------------------------------------------------------------------------------------------------------
// Merging
// ---------------------------------------------------------------------------------------------------------------

const char* kMatrixProject = R"toml([project]
name = "prec"
version = "1.0"

[tool.natpy]
main = "app.main"
target = "t-base"
optimize = 1
debug = false
lto = false
cxxflags = ["-base1", "-base2"]
ldflags = ["-lbase"]
defines = { A = "1", B = true, C = 3 }
env = { E1 = "base", E2 = "base" }
sanitize = ["address"]
lib-flavor = { liba = "o0" }
include-dirs = ["inc-base"]

[tool.natpy.variants.parent]
optimize = 2
cxxflags = ["-parent"]
defines = { A = "2", D = true }
env = { E2 = "parent", E3 = "parent" }
lib-flavor = { libb = "o3" }
sanitize = ["undefined"]
include-dirs = ["inc-parent"]

[tool.natpy.variants.child]
inherits = "parent"
lto = true
cxxflags = ["-child"]
defines = { B = false, F = 7 }
env = { E3 = "child" }
lib-flavor = "o3-lto"

[tool.natpy.variants.plain]
cxxflags = ["-plain"]
)toml";

std::string show_flavors(const std::vector<cli::LibFlavor>& flavors) {
    std::string out;
    for (const cli::LibFlavor& f : flavors) out += (out.empty() ? "" : ",") + f.lib + "=" + f.flavor;
    return out;
}

void test_precedence_matrix() {
    const fs::path dir = new_project("matrix");
    const ProjectFile project = load_clean(dir, kMatrixProject);

    // The base recipe alone, then a variant that inherits nothing.
    const ResolvedVariant base = resolve_ok(project, "");
    NATPY_CHECK_EQ(base.name, "default");
    NATPY_CHECK_EQ(base.child.optimize, "1");
    NATPY_CHECK_EQ(join(base.child.cxxflags), "-base1|-base2");
    NATPY_CHECK_EQ(join(base.child.defines), "A=1|B|C=3");
    NATPY_CHECK_EQ(join(base.child.sanitizers), "address");
    NATPY_CHECK_EQ(base.flavor, "o1-asan");
    NATPY_CHECK(!base.is_default);  // the project has variants: the base recipe is only their common part
    const ResolvedVariant plain = resolve_ok(project, "plain");
    NATPY_CHECK_EQ(join(plain.child.cxxflags), "-base1|-base2|-plain");
    NATPY_CHECK_EQ(plain.child.optimize, "1");

    // defaults < base < inherits chain < variant.
    const ResolvedVariant child = resolve_ok(project, "child");
    NATPY_CHECK_EQ(child.target, "t-base");
    NATPY_CHECK_EQ(child.child.optimize, "2");                       // parent replaces base
    NATPY_CHECK(child.child.flto);                                   // the variant sets it
    NATPY_CHECK(!child.child.debug);                                 // only the base says so
    NATPY_CHECK_EQ(join(child.child.cxxflags), "-base1|-base2|-parent|-child");  // lists append in layer order
    NATPY_CHECK_EQ(join(child.child.ldflags), "-lbase");
    NATPY_CHECK_EQ(join(child.child.include_dirs),
                   norm(dir / "inc-base") + "|" + norm(dir / "inc-parent"));
    NATPY_CHECK_EQ(join(child.child.sanitizers), "undefined");       // sanitize replaces
    NATPY_CHECK_EQ(child.flavor, "o2-lto-ubsan");
    // `defines` merge per key: parent replaces A in place and adds D, the child's `false` removes B.
    NATPY_CHECK_EQ(join(child.child.defines), "A=2|C=3|D|F=7");
    // `env` merges per key, declaration order kept.
    std::string env;
    for (const auto& [name, value] : child.env) env += name + "=" + value + ";";
    NATPY_CHECK_EQ(env, "E1=base;E2=parent;E3=child;");
    // `lib-flavor`: the global entry first, then the per-library ones of every layer.
    NATPY_CHECK_EQ(show_flavors(child.child.lib_flavors), "=o3-lto,liba=o0,libb=o3");
    for (const char* name : {"optimize", "flto", "debug", "cxxflags", "ldflags", "include_dirs", "sanitizers",
                             "defines", "lib_flavors", "target", "emit", "main_module"}) {
        NATPY_CHECK(given(child.child, name));
    }
    NATPY_CHECK(!given(child.child, "cxx"));
    NATPY_CHECK(!given(child.child, "windows_toolchain"));
    EXPECT_ROUND_TRIP(child.child);
    EXPECT_ROUND_TRIP(base.child);

    // The command line is the last layer: scalars replace, lists append, -D and --lib-flavor merge per key.
    cli::ParsedArgs args;
    args.optimize = "3";
    args.flto = false;
    args.cxxflags = {"-cli"};
    args.defines = {"C=cli", "G"};
    args.sanitizers = {"thread"};
    args.lib_flavors = {{"liba", "o2"}, {"libc", "o1"}};
    args.verbose = true;
    args.error_format = "json";
    args.jobs = 3;
    args.no_pch = true;
    args.ast_bridge = "python";
    args.lib_name = "ignored-for-binary";
    give(args, {"optimize", "flto", "cxxflags", "defines", "sanitizers", "lib_flavors", "verbose", "error_format",
                "jobs", "no_pch", "ast_bridge", "lib_name"});
    const ResolvedVariant overridden = resolve_ok(project, "child", args);
    NATPY_CHECK_EQ(overridden.child.optimize, "3");
    NATPY_CHECK(!overridden.child.flto);
    NATPY_CHECK_EQ(join(overridden.child.cxxflags), "-base1|-base2|-parent|-child|-cli");
    NATPY_CHECK_EQ(join(overridden.child.defines), "A=2|C=cli|D|F=7|G");  // C keeps its place
    NATPY_CHECK_EQ(join(overridden.child.sanitizers), "thread");
    NATPY_CHECK_EQ(overridden.flavor, "o3-tsan");  // the flavor follows the final options
    NATPY_CHECK_EQ(show_flavors(overridden.child.lib_flavors), "=o3-lto,liba=o2,libb=o3,libc=o1");
    NATPY_CHECK(overridden.child.verbose);
    NATPY_CHECK_EQ(overridden.child.error_format, "json");
    NATPY_CHECK_EQ(overridden.child.jobs, 3);
    NATPY_CHECK(overridden.child.no_pch);
    NATPY_CHECK_EQ(overridden.child.ast_bridge, "python");
    NATPY_CHECK(overridden.child.lib_name.empty());  // a binary has no bundle name
    for (const char* name : {"verbose", "error_format", "jobs", "no_pch", "ast_bridge"}) {
        NATPY_CHECK(given(overridden.child, name));
    }
    NATPY_CHECK(!given(overridden.child, "rebuild_pch"));
    EXPECT_ROUND_TRIP(overridden.child);

    // `sanitize = []` clears the sanitizers an earlier layer chose, and then there is nothing to pass on.
    const ProjectFile cleared = load_clean(
        dir, kProjectTable +
                 "[tool.natpy]\nmain = \"app.main\"\ntarget = \"t\"\nsanitize = [\"address\", \"undefined\"]\n"
                 "[tool.natpy.variants.clean]\nsanitize = []\n");
    NATPY_CHECK_EQ(join(resolve_ok(cleared, "").child.sanitizers), "address|undefined");
    NATPY_CHECK_EQ(resolve_ok(cleared, "").flavor, "o0-asan-ubsan");
    const ResolvedVariant clean = resolve_ok(cleared, "clean");
    NATPY_CHECK(clean.child.sanitizers.empty());
    NATPY_CHECK(!given(clean.child, "sanitizers"));
    NATPY_CHECK_EQ(clean.flavor, "o0");

    // Only the options named in `given` override: a field that merely holds its default does not.
    cli::ParsedArgs untouched;
    untouched.optimize = "3";  // would differ from the recipe, but was never given
    untouched.cxxflags = {"-ghost"};
    const ResolvedVariant same = resolve_ok(project, "child", untouched);
    NATPY_CHECK_EQ(same.child.optimize, "2");
    NATPY_CHECK_EQ(join(same.child.cxxflags), "-base1|-base2|-parent|-child");

    // Project-only options never reach the child; the per-backend ones are replaced by project mode's own.
    cli::ParsedArgs project_only;
    project_only.project = "x";
    project_only.variant = "child";
    project_only.list_variants = true;
    project_only.output = "out-file";
    project_only.out_dir = "out-tree";
    project_only.cache_dir = "cache-tree";
    project_only.venv = "venv-dir";
    project_only.no_gc = true;
    project_only.bundle_merge = true;
    project_only.inputs = {"positional.py"};
    give(project_only, {"project", "variant", "list_variants", "output", "out_dir", "cache_dir", "venv", "no_gc",
                        "bundle_merge", "inputs"});
    const ResolvedVariant lowered = resolve_ok(project, "child", project_only);
    NATPY_CHECK(lowered.child.project.empty() && lowered.child.variant.empty() && !lowered.child.list_variants);
    NATPY_CHECK(lowered.child.output.empty() && lowered.child.out_dir.empty() && lowered.child.cache_dir.empty());
    NATPY_CHECK(lowered.child.venv.empty() && !lowered.child.no_gc && !lowered.child.bundle_merge);
    NATPY_CHECK_EQ(join(lowered.child.inputs), norm(dir / "src"));
    NATPY_CHECK_EQ(join(lowered.backends), "no_gc");  // --no-gc selects the backend
    NATPY_CHECK_EQ(lowered.output, (fs::current_path() / "out-file").lexically_normal().string());
    NATPY_CHECK_EQ(lowered.out_dir, (fs::current_path() / "out-tree").lexically_normal().string());
    NATPY_CHECK_EQ(lowered.build_dir, (fs::current_path() / "out-tree" / "child").lexically_normal().string());
    NATPY_CHECK_EQ(lowered.venv, (fs::current_path() / "venv-dir").lexically_normal().string());
    EXPECT_ROUND_TRIP(lowered.child);
}

void test_cli_paths_and_emit() {
    const fs::path dir = new_project("cli_paths");
    const ProjectFile project = load_clean(dir, kProjectTable + "[tool.natpy]\nmain = \"app.main\"\ntarget = \"t\"\n"
                                                                "include-dirs = [\"inc\"]\n");
    const fs::path cwd = fs::current_path();

    // A relative command-line path means relative to where natpy was started, not to the project.
    cli::ParsedArgs args;
    args.include_dirs = {"cli-inc"};
    args.link_inputs = {"libx.a"};
    args.extra_sources = {"glue.c"};
    args.lib_search = {"search"};
    args.lib_paths = {"b.natpylib"};
    args.native_archives = {"old.a"};
    args.source_paths = {"extra-src"};
    args.cxx = "clang++";            // a program name is looked up on PATH
    args.cc = "tools/cc";            // a path is made absolute
    args.ar = "ar";
    args.lto_cache = "lto";
    args.ccflags = {"--target=x"};
    args.cflags = {"-std=c11"};
    args.objcflags = {"-fobjc-arc"};
    args.ldflags = {"-lm"};
    args.export_ldflags = {"-lexport"};
    give(args, {"include_dirs", "link_inputs", "extra_sources", "lib_search", "lib_paths", "native_archives",
                "source_paths", "cxx", "cc", "ar", "lto_cache", "ccflags", "cflags", "objcflags", "ldflags",
                "export_ldflags"});
    const ResolvedVariant variant = resolve_ok(project, "", args);
    NATPY_CHECK_EQ(join(variant.child.include_dirs), norm(dir / "inc") + "|" + norm(cwd / "cli-inc"));
    NATPY_CHECK_EQ(join(variant.child.link_inputs), norm(cwd / "libx.a"));
    NATPY_CHECK_EQ(join(variant.child.extra_sources), norm(cwd / "glue.c"));
    NATPY_CHECK_EQ(join(variant.child.lib_search), norm(cwd / "search"));
    NATPY_CHECK_EQ(join(variant.child.lib_paths), norm(cwd / "b.natpylib"));
    NATPY_CHECK_EQ(join(variant.child.native_archives), norm(cwd / "old.a"));
    NATPY_CHECK_EQ(join(variant.child.source_paths), norm(dir / "src") + "|" + norm(cwd / "extra-src"));
    NATPY_CHECK_EQ(variant.child.cxx, "clang++");
    NATPY_CHECK_EQ(variant.child.cc, norm(cwd / "tools" / "cc"));
    NATPY_CHECK_EQ(variant.child.ar, "ar");
    NATPY_CHECK_EQ(variant.child.lto_cache, norm(cwd / "lto"));
    NATPY_CHECK_EQ(join(variant.child.ccflags), "--target=x");
    NATPY_CHECK_EQ(join(variant.child.cflags), "-std=c11");
    NATPY_CHECK_EQ(join(variant.child.objcflags), "-fobjc-arc");
    NATPY_CHECK_EQ(join(variant.child.ldflags), "-lm");
    NATPY_CHECK_EQ(join(variant.child.export_ldflags), "-lexport");
    EXPECT_ROUND_TRIP(variant.child);

    // --no-lto-cache clears an earlier cache directory; --lto-cache after a recipe's `false` re-enables it.
    const ProjectFile off = load_clean(dir, kProjectTable + "[tool.natpy]\nmain = \"app.main\"\ntarget = \"t\"\n"
                                                           "lto-cache = false\n");
    NATPY_CHECK(resolve_ok(off, "").child.no_lto_cache);
    NATPY_CHECK(resolve_ok(off, "").child.lto_cache.empty());
    cli::ParsedArgs cache;
    cache.lto_cache = "mycache";
    give(cache, {"lto_cache"});
    const ResolvedVariant re_enabled = resolve_ok(off, "", cache);
    NATPY_CHECK(!re_enabled.child.no_lto_cache);
    NATPY_CHECK_EQ(re_enabled.child.lto_cache, norm(cwd / "mycache"));
    const ProjectFile cached = load_clean(dir, kProjectTable + "[tool.natpy]\nmain = \"app.main\"\ntarget = \"t\"\n"
                                                               "lto-cache = \"here/lto\"\n");
    NATPY_CHECK_EQ(resolve_ok(cached, "").child.lto_cache, norm(dir / "here" / "lto"));
    cli::ParsedArgs no_cache;
    no_cache.no_lto_cache = true;
    give(no_cache, {"no_lto_cache"});
    const ResolvedVariant dropped = resolve_ok(cached, "", no_cache);
    NATPY_CHECK(dropped.child.no_lto_cache);
    NATPY_CHECK(dropped.child.lto_cache.empty());
    NATPY_CHECK(!given(dropped.child, "lto_cache"));  // the two spellings replace each other
    EXPECT_ROUND_TRIP(dropped.child);
    NATPY_CHECK(!given(re_enabled.child, "no_lto_cache"));
    EXPECT_ROUND_TRIP(re_enabled.child);

    // -c and --check pass through; the product kind stays the recipe's.
    cli::ParsedArgs compile_only;
    compile_only.compile_only = true;
    compile_only.emit = "cpp";
    compile_only.check = true;
    give(compile_only, {"compile_only", "emit", "check"});
    const ResolvedVariant cpp = resolve_ok(project, "", compile_only);
    NATPY_CHECK_EQ(cpp.child.emit, "cpp");
    NATPY_CHECK(cpp.child.compile_only);
    NATPY_CHECK(cpp.child.check);
    NATPY_CHECK_EQ(cpp.emit, "binary");
    EXPECT_ROUND_TRIP(cpp.child);

    // --emit library turns the binary into a library; --emit wheel names what project mode produces, not the build.
    cli::ParsedArgs as_library;
    as_library.emit = "library";
    give(as_library, {"emit"});
    const ResolvedVariant lib = resolve_ok(project, "", as_library);
    NATPY_CHECK_EQ(lib.emit, "library");
    NATPY_CHECK_EQ(lib.child.emit, "library");
    NATPY_CHECK_EQ(join(lib.backends), "gc|no_gc");
    NATPY_CHECK(lib.child.main_module.empty());
    cli::ParsedArgs wheel;
    wheel.emit = "wheel";
    wheel.output = "wheels-out";
    give(wheel, {"emit", "output"});
    const ResolvedVariant wheel_variant = resolve_ok(project, "", wheel);
    NATPY_CHECK_EQ(wheel_variant.child.emit, "binary");
    NATPY_CHECK_EQ(wheel_variant.emit, "binary");
    NATPY_CHECK_EQ(wheel_variant.wheel_dir, norm(cwd / "wheels-out"));  // -o is the wheel directory...
    NATPY_CHECK_EQ(wheel_variant.output, norm(dir / "build" / "natpy" / "default" / "demo"));  // ...not the output
    NATPY_CHECK(wheel_variant.child.output.empty());

    // --main, --target and --windows-toolchain.
    cli::ParsedArgs retarget;
    retarget.target = "cli-target";
    retarget.main_module = "other.entry";
    retarget.windows_toolchain = "msvc";
    give(retarget, {"target", "main_module", "windows_toolchain"});
    const ResolvedVariant retargeted = resolve_ok(project, "", retarget);
    NATPY_CHECK_EQ(retargeted.target, "cli-target");
    NATPY_CHECK_EQ(retargeted.extra, "cli-target");
    NATPY_CHECK_EQ(retargeted.child.target, "cli-target");
    NATPY_CHECK_EQ(retargeted.child.main_module, "other.entry");
    NATPY_CHECK_EQ(retargeted.child.windows_toolchain, "msvc");
    cli::ParsedArgs bad_target;
    bad_target.target = "no good!";
    give(bad_target, {"target"});
    EXPECT_ERROR(resolve(project, "", bad_target).diagnostics, "target 'no good!' must be \"host\" or a label");

    // A recipe without a target says where to put one (the base recipe has no table of its own to point at); --target
    // supplies it.
    const std::string untargeted_toml =
        kProjectTable + "[tool.natpy]\nmain = \"app.main\"\n[tool.natpy.variants.v]\nlto = true\n";
    const ProjectFile untargeted = load_clean(dir, untargeted_toml);
    const Resolved without_base = resolve(untargeted, "");
    NATPY_CHECK(!without_base.variant.has_value());
    EXPECT_ERROR(without_base.diagnostics,
                 "no target for the project: set 'target' in [tool.natpy], in the variant or in its recipe, or pass --target");
    const Resolved without_variant = resolve(untargeted, "v");
    NATPY_CHECK(!without_variant.variant.has_value());
    EXPECT_ERROR_AT_TEXT(without_variant.diagnostics, untargeted_toml, "[tool.natpy.variants.v]",
                         "no target for variant 'v': set 'target' in [tool.natpy], in the variant or in its recipe, or pass --target");
    cli::ParsedArgs supplied;
    supplied.target = "cli-t";
    give(supplied, {"target"});
    NATPY_CHECK_EQ(resolve_ok(untargeted, "v", supplied).target, "cli-t");
    NATPY_CHECK_EQ(resolve_ok(untargeted, "", supplied).target, "cli-t");
    // ...and listing the variants reports it too: a variant without a target has no extra and no payload name.
    ResolveOptions listing;
    listing.interpolate = false;
    diag::DiagnosticSink sink;
    NATPY_CHECK(!resolve_all_variants(untargeted, cli::ParsedArgs{}, listing, sink).has_value());
    EXPECT_ERROR_AT_TEXT(sink, untargeted_toml, "[tool.natpy.variants.v]", "no target for variant 'v'");
}

// How the booleans and scalars no other test touches lower into the child's options, `given` included.
void test_lowered_options() {
    const fs::path dir = new_project("lowered");
    const std::string head = kProjectTable + "[tool.natpy]\nmain = \"app.main\"\ntarget = \"t\"\n";
    const char* const all[] = {"embed_source", "refcount_opt", "no_line_directives", "no_pch",
                               "stdlib_flavor", "jobs",        "no_stdlib",          "debug", "store_effect_pins"};

    // `line-directives` and `pch` are positive in the file and negative on the command line.
    const ProjectFile off = load_clean(dir, head +
                                                "embed-source = true\nrefcount-opt = false\nline-directives = false\n"
                                                "pch = false\nstdlib-flavor = \"o3-lto\"\njobs = 6\nno-stdlib = true\n"
                                                "debug = true\nstore-effect-pins = false\n");
    const ResolvedVariant lowered = resolve_ok(off, "");
    NATPY_CHECK(lowered.child.embed_source);
    NATPY_CHECK(!lowered.child.refcount_opt);
    NATPY_CHECK(lowered.child.no_line_directives);
    NATPY_CHECK(lowered.child.no_pch);
    NATPY_CHECK_EQ(lowered.child.stdlib_flavor, "o3-lto");
    NATPY_CHECK_EQ(lowered.child.jobs, 6);
    NATPY_CHECK(lowered.child.no_stdlib);
    NATPY_CHECK(lowered.child.debug);
    NATPY_CHECK(!lowered.child.store_effect_pins);
    for (const char* name : all) NATPY_CHECK(given(lowered.child, name));
    EXPECT_ROUND_TRIP(lowered.child);

    const ProjectFile on = load_clean(dir, head +
                                               "embed-source = false\nrefcount-opt = true\nline-directives = true\n"
                                               "pch = true\nno-stdlib = false\ndebug = false\nstore-effect-pins = true\n");
    const ResolvedVariant kept = resolve_ok(on, "");
    NATPY_CHECK(!kept.child.embed_source);
    NATPY_CHECK(kept.child.refcount_opt);
    NATPY_CHECK(!kept.child.no_line_directives);
    NATPY_CHECK(!kept.child.no_pch);
    NATPY_CHECK(!kept.child.no_stdlib);
    NATPY_CHECK(!kept.child.debug);
    NATPY_CHECK(kept.child.store_effect_pins);
    // `-g0` and `-frefcount-opt` spell "off" and "on", so an explicit value of either is given; a switch with one
    // spelling (--embed-source, --no-stdlib, --no-line-directives, --no-pch) is given only when it is on.
    for (const char* name : {"refcount_opt", "debug", "store_effect_pins"}) NATPY_CHECK(given(kept.child, name));
    for (const char* name : {"embed_source", "no_line_directives", "no_pch", "no_stdlib", "stdlib_flavor", "jobs"}) {
        NATPY_CHECK(!given(kept.child, name));
    }
    EXPECT_ROUND_TRIP(kept.child);

    // A recipe that says nothing leaves them all to the command line's defaults.
    const ResolvedVariant plain = resolve_ok(load_clean(dir, head), "");
    for (const char* name : all) NATPY_CHECK(!given(plain.child, name));
    EXPECT_ROUND_TRIP(plain.child);

    // The command line is the last layer for each of them: it sets the ones with two forms and the value options...
    cli::ParsedArgs args;
    args.refcount_opt = true;
    args.debug = false;
    args.stdlib_flavor = "o0";
    args.jobs = 2;
    give(args, {"refcount_opt", "debug", "stdlib_flavor", "jobs"});
    const ResolvedVariant overridden = resolve_ok(off, "", args);
    NATPY_CHECK(overridden.child.refcount_opt);
    NATPY_CHECK(!overridden.child.debug);
    NATPY_CHECK_EQ(overridden.child.stdlib_flavor, "o0");
    NATPY_CHECK_EQ(overridden.child.jobs, 2);
    NATPY_CHECK(overridden.child.embed_source);  // not given: the recipe's
    EXPECT_ROUND_TRIP(overridden.child);
    // ...and turns the switches on.
    cli::ParsedArgs switched;
    switched.no_pch = true;
    switched.no_line_directives = true;
    switched.embed_source = true;
    switched.no_stdlib = true;
    give(switched, {"no_pch", "no_line_directives", "embed_source", "no_stdlib"});
    const ResolvedVariant turned_on = resolve_ok(on, "", switched);
    NATPY_CHECK(turned_on.child.no_pch && turned_on.child.no_line_directives);
    NATPY_CHECK(turned_on.child.embed_source && turned_on.child.no_stdlib);
    EXPECT_ROUND_TRIP(turned_on.child);
}

// `entry-name`: the C symbol of a binary's entry function (project-config.md section 4.1).
void test_entry_name() {
    const fs::path dir = new_project("entry_name");
    const std::string head = kProjectTable + "[tool.natpy]\nmain = \"app.main\"\ntarget = \"t\"\n";

    // Base and variant scope; a later layer replaces, and "" goes back to `main`.
    const ProjectFile project = load_clean(dir, head + "entry-name = \"natpy_main\"\n"
                                                       "[tool.natpy.variants.same]\n"
                                                       "[tool.natpy.variants.other]\nentry-name = \"other_main\"\n"
                                                       "[tool.natpy.variants.plain]\nentry-name = \"\"\n"
                                                       "[tool.natpy.variants.child]\ninherits = \"other\"\n"
                                                       "[tool.natpy.variants.lib]\nemit = \"library\"\n"
                                                       "[tool.natpy.variants.so]\nemit = \"shared\"\n");
    const ResolvedVariant same = resolve_ok(project, "same");
    NATPY_CHECK_EQ(same.child.entry_name, "natpy_main");
    NATPY_CHECK(given(same.child, "entry_name"));
    EXPECT_ROUND_TRIP(same.child);
    NATPY_CHECK_EQ(resolve_ok(project, "other").child.entry_name, "other_main");
    NATPY_CHECK_EQ(resolve_ok(project, "child").child.entry_name, "other_main");
    const ResolvedVariant plain = resolve_ok(project, "plain");
    NATPY_CHECK(plain.child.entry_name.empty());
    NATPY_CHECK(!given(plain.child, "entry_name"));
    EXPECT_ROUND_TRIP(plain.child);

    // A shared library with a `main` has one (modules.md §6.6).
    const ResolvedVariant shared = resolve_ok(project, "so");
    NATPY_CHECK_EQ(shared.child.entry_name, "natpy_main");
    NATPY_CHECK_EQ(shared.child.main_module, "app.main");

    // A library has no entry function: nothing is lowered, and the inherited key is reported.
    const Resolved lib = resolve(project, "lib");
    NATPY_REQUIRE(lib.variant.has_value());
    NATPY_CHECK(lib.variant->child.entry_name.empty());
    NATPY_CHECK(!given(lib.variant->child, "entry_name"));
    NATPY_CHECK_EQ(errors_of(lib.diagnostics), "");
    EXPECT_WARNING_AT(lib.diagnostics, 8, 14, "'entry-name' is ignored by variant 'lib'");
    // Listing resolves without interpolating and stays quiet.
    ResolveOptions listing;
    listing.interpolate = false;
    NATPY_CHECK_EQ(warnings_of(resolve(project, "lib", {}, listing).diagnostics), "");

    // The command line is the last layer, and is ignored (with a warning) by a library.
    cli::ParsedArgs cli_name;
    cli_name.entry_name = "cli_main";
    give(cli_name, {"entry_name"});
    NATPY_CHECK_EQ(resolve_ok(project, "plain", cli_name).child.entry_name, "cli_main");
    NATPY_CHECK_EQ(resolve_ok(project, "other", cli_name).child.entry_name, "cli_main");
    const Resolved cli_lib =
        resolve(load_clean(dir, head + "[tool.natpy.variants.lib]\nemit = \"library\"\n"), "lib", cli_name);
    NATPY_REQUIRE(cli_lib.variant.has_value());
    NATPY_CHECK(cli_lib.variant->child.entry_name.empty());
    NATPY_CHECK(warnings_of(cli_lib.diagnostics).find("--entry-name is ignored by variant 'lib'") != std::string::npos);

    // Invalid values are config errors at the value; the key is not interpolated.
    for (const auto& [value, reason] : std::vector<std::pair<std::string, std::string>>{
             {"\"1x\"", "'entry-name' '1x' is not a C identifier"},
             {"\"class\"", "'entry-name' 'class' is a C++ keyword"},
             {"\"__x\"", "'entry-name' '__x' is reserved for the implementation"},
             {"\"wmain\"", "'entry-name' 'wmain' is the entry point of another kind of Windows program"},
             {"\"${ENTRY}\"", "'entry-name' '${ENTRY}' is not a C identifier"}}) {
        const std::string toml = head + "entry-name = " + value + "\n";
        const Loaded loaded = load(dir, toml);
        NATPY_CHECK(!loaded.project.has_value());
        EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, value, reason);
    }
    const std::string in_variant = head + "[tool.natpy.variants.v]\nentry-name = \"int\"\n";
    EXPECT_ERROR_AT_TEXT(load(dir, in_variant).diagnostics, in_variant, "\"int\"", "is a C++ keyword");
    const std::string wrong_type = head + "entry-name = 7\n";
    EXPECT_ERROR_AT_TEXT(load(dir, wrong_type).diagnostics, wrong_type, "7", "'entry-name' must be a string");
}

// `export-ccflags`, `export-defines`, `export-include-dirs`, `strict-exports` (project-config.md section 4.4): stored
// unexpanded and unmodified, merged through `inherits` like their non-exported siblings.
void test_exported_compile_settings() {
    const fs::path dir = new_project("exports");
    unset_env("NATPY_TEST_EXPORT_SDK");
    const std::string head = kProjectTable + "[tool.natpy]\ntarget = \"t\"\nemit = \"library\"\n";
    const ProjectFile project = load_clean(
        dir, head +
                 "export-ccflags = [\"-target\", \"arm64-apple-ios16.3\", \"-isysroot\", \"${NATPY_TEST_EXPORT_SDK}\"]\n"
                 "export-defines = { KEEP = \"base\", GONE = 1, FLAG = true }\n"
                 "export-include-dirs = [\"${NATPY_TEST_EXPORT_SDK}/include\", \"relative/dir\"]\n"
                 "[tool.natpy.variants.a]\n"
                 "export-ccflags = [\"-DMORE\"]\n"
                 "export-defines = { KEEP = \"variant\", GONE = false, NEW = true }\n"
                 "export-include-dirs = [\"${NATPY_TEST_EXPORT_SDK}/more\"]\n"
                 "strict-exports = true\n"
                 "[tool.natpy.variants.b]\ninherits = \"a\"\nexport-defines = { FLAG = false }\nstrict-exports = false\n"
                 "[tool.natpy.variants.plain]\n");

    // The base recipe alone: every value verbatim -- no variable is expanded (the variable is undefined and that is
    // no error), no path is made absolute -- in the order written.
    const ResolvedVariant plain = resolve_ok(project, "plain");
    NATPY_CHECK_EQ(join(plain.child.export_ccflags), "-target|arm64-apple-ios16.3|-isysroot|${NATPY_TEST_EXPORT_SDK}");
    NATPY_CHECK_EQ(join(plain.child.export_defines), "KEEP=base|GONE=1|FLAG");
    NATPY_CHECK_EQ(join(plain.child.export_include_dirs), "${NATPY_TEST_EXPORT_SDK}/include|relative/dir");
    NATPY_CHECK(!plain.child.strict_exports);
    for (const char* name : {"export_ccflags", "export_defines", "export_include_dirs"}) NATPY_CHECK(given(plain.child, name));
    NATPY_CHECK(!given(plain.child, "strict_exports"));
    NATPY_CHECK(plain.child.ccflags.empty() && plain.child.defines.empty() && plain.child.include_dirs.empty());
    EXPECT_ROUND_TRIP(plain.child);

    // A variant appends lists, merges the define table (false removes) and replaces the switch.
    const ResolvedVariant a = resolve_ok(project, "a");
    NATPY_CHECK_EQ(join(a.child.export_ccflags), "-target|arm64-apple-ios16.3|-isysroot|${NATPY_TEST_EXPORT_SDK}|-DMORE");
    NATPY_CHECK_EQ(join(a.child.export_defines), "KEEP=variant|FLAG|NEW");
    NATPY_CHECK_EQ(join(a.child.export_include_dirs),
                   "${NATPY_TEST_EXPORT_SDK}/include|relative/dir|${NATPY_TEST_EXPORT_SDK}/more");
    NATPY_CHECK(a.child.strict_exports);
    NATPY_CHECK(given(a.child, "strict_exports"));
    EXPECT_ROUND_TRIP(a.child);
    // `inherits`: the chain's layers apply root first; false in a later layer removes, and the switch is replaced.
    const ResolvedVariant b = resolve_ok(project, "b");
    NATPY_CHECK_EQ(join(b.child.export_defines), "KEEP=variant|NEW");
    NATPY_CHECK(!b.child.strict_exports);
    EXPECT_ROUND_TRIP(b.child);

    // Listing resolves the same way without interpolating; a build with the variable defined still expands nothing.
    ResolveOptions listing;
    listing.interpolate = false;
    NATPY_CHECK_EQ(join(resolve_ok(project, "a", {}, listing).child.export_ccflags),
                   join(a.child.export_ccflags));
    set_env("NATPY_TEST_EXPORT_SDK", "/sdk");
    NATPY_CHECK_EQ(join(resolve_ok(project, "a").child.export_ccflags), join(a.child.export_ccflags));
    unset_env("NATPY_TEST_EXPORT_SDK");

    // The command line appends to the lists, merges defines by name and switches strictness on.
    cli::ParsedArgs cli_args;
    cli_args.export_ccflags = {"-DCLI"};
    cli_args.export_defines = {"KEEP=cli", "OTHER"};
    cli_args.export_include_dirs = {"${CLI}/inc"};
    cli_args.strict_exports = true;
    give(cli_args, {"export_ccflags", "export_defines", "export_include_dirs", "strict_exports"});
    const ResolvedVariant overridden = resolve_ok(project, "b", cli_args);
    NATPY_CHECK_EQ(overridden.child.export_ccflags.back(), "-DCLI");
    NATPY_CHECK_EQ(join(overridden.child.export_defines), "KEEP=cli|NEW|OTHER");
    NATPY_CHECK_EQ(overridden.child.export_include_dirs.back(), "${CLI}/inc");
    NATPY_CHECK(overridden.child.strict_exports);
    EXPECT_ROUND_TRIP(overridden.child);

    // Errors are reported where they are written.
    const std::string empty_flag = head + "export-ccflags = [\"-a\", \"\"]\n";
    EXPECT_ERROR_AT_TEXT(load(dir, empty_flag).diagnostics, empty_flag, "\"\"]", "'export-ccflags' entries must not be empty");
    const std::string bad_macro = head + "export-defines = { \"1x\" = 1 }\n";
    EXPECT_ERROR_AT_TEXT(load(dir, bad_macro).diagnostics, bad_macro, "\"1x\"", "'1x' is not a valid macro name");
    const std::string wrong_type = head + "export-include-dirs = \"one\"\n";
    EXPECT_ERROR_AT_TEXT(load(dir, wrong_type).diagnostics, wrong_type, "\"one\"", "'export-include-dirs' must be");
    const std::string not_bool = head + "strict-exports = \"yes\"\n";
    EXPECT_ERROR_AT_TEXT(load(dir, not_bool).diagnostics, not_bool, "\"yes\"", "'strict-exports' must be");
    const std::string bad_value = head + "export-defines = { X = [1] }\n";
    EXPECT_ERROR_AT_TEXT(load(dir, bad_value).diagnostics, bad_value, "[1]", "define 'X' must be a string, an integer or a boolean");

    // A binary ignores them, like export-ldflags: the keys are accepted and lowered, the driver does nothing with them.
    const ProjectFile app = load_clean(dir, kProjectTable + "[tool.natpy]\ntarget = \"t\"\nmain = \"app.main\"\n"
                                                             "export-ccflags = [\"-DX\"]\nstrict-exports = true\n");
    NATPY_CHECK_EQ(join(resolve_ok(app, "").child.export_ccflags), "-DX");
}

void test_defines_and_env_merge() {
    const fs::path dir = new_project("defines");
    const ProjectFile project = load_clean(
        dir, kProjectTable +
                 "[tool.natpy]\nmain = \"app.main\"\ntarget = \"t\"\n"
                 "defines = { KEEP = \"base\", GONE = 1, FLAG = true, TEXT = \"a b\", NUM = 42 }\n"
                 "[tool.natpy.variants.v]\n"
                 "defines = { GONE = false, FLAG = false, NEW = true, KEEP = \"variant\", NOT_THERE = false }\n"
                 "[tool.natpy.variants.w]\n"
                 "defines = { FLAG = true }\n");
    // true -> -DNAME, a string or integer -> -DNAME=value, false removes (even a definition from an earlier layer).
    NATPY_CHECK_EQ(join(resolve_ok(project, "").child.defines), "KEEP=base|GONE=1|FLAG|TEXT=a b|NUM=42");
    NATPY_CHECK_EQ(join(resolve_ok(project, "v").child.defines), "KEEP=variant|TEXT=a b|NUM=42|NEW");
    NATPY_CHECK_EQ(join(resolve_ok(project, "w").child.defines), "KEEP=base|GONE=1|FLAG|TEXT=a b|NUM=42");
    // `false` in a later layer and `true` again in a still later one defines it again, at the end.
    const ProjectFile again = load_clean(
        dir, kProjectTable +
                 "[tool.natpy]\nmain = \"app.main\"\ntarget = \"t\"\ndefines = { X = 1, Y = 2 }\n"
                 "[tool.natpy.variants.off]\ndefines = { X = false }\n"
                 "[tool.natpy.variants.on]\ninherits = \"off\"\ndefines = { X = 3 }\n");
    NATPY_CHECK_EQ(join(resolve_ok(again, "off").child.defines), "Y=2");
    NATPY_CHECK_EQ(join(resolve_ok(again, "on").child.defines), "Y=2|X=3");
}

// `visual-studio`: the project --emit-vcxproj writes. Entries replace per entry, `env` merges per variable, paths
// are the project root's, values interpolate; nothing of it reaches the child's own options.
void test_visual_studio_key() {
    const fs::path dir = new_project("visual_studio");
    const ProjectFile project = load_clean(
        dir, kProjectTable +
                 "[tool.natpy]\nmain = \"app.main\"\ntarget = \"t\"\nwindows-toolchain = \"msvc\"\n"
                 "visual-studio = { version = 2026, args = \"--level 1\", env = { A = \"1\", DATA = \"${PROJECT_ROOT}/data\" } }\n"
                 "[tool.natpy.variants.xbox]\n"
                 "visual-studio = { platform = \"Gaming.Xbox.Scarlett.x64\", working-dir = \"run\", "
                 "game-config = \"MicrosoftGame.config\", gdk-edition = \"260403\", args = \"\", env = { A = \"2\" } }\n");
    const ResolvedVariant base = resolve_ok(project, "");
    NATPY_CHECK_EQ(base.visual_studio.version, "2026");
    NATPY_CHECK_EQ(base.visual_studio.args, "--level 1");
    NATPY_CHECK_EQ(base.visual_studio.env.size(), std::size_t{2});
    NATPY_CHECK_EQ(base.visual_studio.env[1].second, norm(dir) + "/data");
    NATPY_CHECK(base.visual_studio.platform.empty() && base.visual_studio.working_dir.empty());
    NATPY_CHECK(!given(base.child, "vs_version") && !given(base.child, "emit_vcxproj"));

    const ResolvedVariant xbox = resolve_ok(project, "xbox");
    NATPY_CHECK_EQ(xbox.visual_studio.version, "2026");
    NATPY_CHECK_EQ(xbox.visual_studio.platform, "Gaming.Xbox.Scarlett.x64");
    NATPY_CHECK_EQ(xbox.visual_studio.working_dir, norm(dir / "run"));
    NATPY_CHECK_EQ(xbox.visual_studio.game_config, norm(dir / "MicrosoftGame.config"));
    NATPY_CHECK_EQ(xbox.visual_studio.gdk_edition, "260403");
    NATPY_CHECK_EQ(xbox.visual_studio.args, "");
    NATPY_CHECK_EQ(xbox.visual_studio.env.size(), std::size_t{2});
    NATPY_CHECK_EQ(xbox.visual_studio.env[0].first + "=" + xbox.visual_studio.env[0].second, "A=2");

    // Each entry is checked where it is written.
    for (const auto& [table, needle] : std::vector<std::pair<std::string, std::string>>{
             {"{ version = 2019 }", "must be 2022, 2026 or \"auto\""},
             {"{ platform = \"\" }", "'visual-studio.platform' must not be empty"},
             {"{ debugger = \"x\" }", "unknown key 'debugger' in 'visual-studio'"},
             {"{ env = { A = 1 } }", "environment variable 'A' must be a string"},
             {"\"x64\"", "'visual-studio' must be a table"}}) {
        const Loaded loaded = load(dir, kProjectTable + "[tool.natpy]\ntarget = \"t\"\nvisual-studio = " + table + "\n");
        NATPY_CHECK(errors_of(loaded.diagnostics).find(needle) != std::string::npos);
    }
}

// ---------------------------------------------------------------------------------------------------------------
// Interpolation
// ---------------------------------------------------------------------------------------------------------------

void test_interpolation() {
    const fs::path dir = new_project("interp");
    set_env("NATPY_TEST_PATHLIKE", "outer");
    set_env("NATPY_TEST_FROM_PROCESS", "process-value");
    unset_env("NATPY_TEST_UNSET_VAR");
    const std::string toml = kProjectTable +
                             "[tool.natpy]\nmain = \"app.main\"\ntarget = \"t\"\n"
                             "env = { BASE = \"${PROJECT_ROOT}/base\", CHAIN = \"${BASE}/chain\", "
                             "NATPY_TEST_PATHLIKE = \"inner;${NATPY_TEST_PATHLIKE}\", "
                             "FALLBACK = \"${NATPY_TEST_UNSET_VAR:-dflt}\", "
                             "DOLLAR = \"cost $$5 and ${NATPY_TEST_FROM_PROCESS}\", NESTED = "
                             "\"${NATPY_TEST_UNSET_VAR:-${VARIANT}-${TARGET}}\", EMPTY = \"\", "
                             "EMPTY_DEFAULT = \"${EMPTY:-was-empty}\", EMPTY_OK = \"[${EMPTY}]\", "
                             "LATE_USER = \"${LATE_DEFINITION}\", LATE_DEFINITION = \"late\", "
                             "LONE = \"price: $5 and $\" }\n"
                             "cxxflags = [\"-DROOT=${PROJECT_ROOT}\", \"-DV=${VARIANT}\", \"-DT=${TARGET}\"]\n"
                             "export-ldflags = [\"-L${NATPY_TEST_UNSET_VAR}/lib\", \"-lraw$$\"]\n"
                             "[tool.natpy.variants.v]\n"
                             "defines = { WHERE = \"${PROJECT_ROOT}\" }\n";
    const ProjectFile project = load_clean(dir, toml);
    const ResolvedVariant variant = resolve_ok(project, "v");

    std::map<std::string, std::string> env(variant.env.begin(), variant.env.end());
    NATPY_CHECK_EQ(env["BASE"], dir.string() + "/base");
    NATPY_CHECK_EQ(env["CHAIN"], dir.string() + "/base/chain");  // an env entry may use another, in any order
    NATPY_CHECK_EQ(env["NATPY_TEST_PATHLIKE"], "inner;outer");  // a reference to itself means the outside value
    NATPY_CHECK_EQ(env["FALLBACK"], "dflt");
    NATPY_CHECK_EQ(env["DOLLAR"], "cost $5 and process-value");  // $$ is a literal dollar
    NATPY_CHECK_EQ(env["NESTED"], "v-t");                        // a default may use variables itself
    NATPY_CHECK_EQ(env["EMPTY"], "");
    NATPY_CHECK_EQ(env["EMPTY_DEFAULT"], "was-empty");            // :- also replaces an empty value
    NATPY_CHECK_EQ(env["EMPTY_OK"], "[]");                        // a plain reference to an empty value is empty
    NATPY_CHECK_EQ(env["LATE_USER"], "late");
    NATPY_CHECK_EQ(env["LONE"], "price: $5 and $");              // a '$' that starts nothing is ordinary text
    NATPY_CHECK_EQ(join(variant.child.cxxflags),
                   "-DROOT=" + dir.string() + "|-DV=v|-DT=t");
    NATPY_CHECK_EQ(join(variant.child.defines), "WHERE=" + dir.string());
    // export-ldflags are stored raw -- including variables nobody defines, and `$$` -- for the consumer's link.
    NATPY_CHECK_EQ(join(variant.child.export_ldflags), "-L${NATPY_TEST_UNSET_VAR}/lib|-lraw$$");

    // The environment entries keep their declaration order.
    std::vector<std::string> order;
    for (const auto& entry : variant.env) order.push_back(entry.first);
    NATPY_CHECK_EQ(join(order, ","),
                   "BASE,CHAIN,NATPY_TEST_PATHLIKE,FALLBACK,DOLLAR,NESTED,EMPTY,EMPTY_DEFAULT,EMPTY_OK,LATE_USER,"
                   "LATE_DEFINITION,LONE");

    // The base recipe is the variant called "default".
    const ResolvedVariant base = resolve_ok(project, "");
    std::map<std::string, std::string> base_env(base.env.begin(), base.env.end());
    NATPY_CHECK_EQ(base_env["NESTED"], "default-t");

    // The builtin TARGET follows a --target override, and "host" resolves before interpolation.
    cli::ParsedArgs retarget;
    retarget.target = "cli-target";
    give(retarget, {"target"});
    std::map<std::string, std::string> cli_env;
    for (const auto& entry : resolve_ok(project, "v", retarget).env) cli_env[entry.first] = entry.second;
    NATPY_CHECK_EQ(cli_env["NESTED"], "v-cli-target");

    // The process environment is consulted before the builtins, so a project can shadow them.
    set_env("PROJECT_ROOT", "shadowed");
    NATPY_CHECK_EQ(join(resolve_ok(project, "v").child.defines), "WHERE=shadowed");
    unset_env("PROJECT_ROOT");

    // The env table comes first of all.
    const ProjectFile shadow = load_clean(
        dir, kProjectTable + "[tool.natpy]\nmain = \"app.main\"\ntarget = \"t\"\n"
                             "env = { NATPY_TEST_FROM_PROCESS = \"from-env-table\" }\n"
                             "cxxflags = [\"-D${NATPY_TEST_FROM_PROCESS}\"]\n");
    NATPY_CHECK_EQ(join(resolve_ok(shadow, "").child.cxxflags), "-Dfrom-env-table");
    unset_env("NATPY_TEST_PATHLIKE");
    unset_env("NATPY_TEST_FROM_PROCESS");
}

// One template per row: what ${...}, $$ and a stray '$' make of a string.
void test_interpolation_forms() {
    const fs::path dir = new_project("interp_forms");
    unset_env("NATPY_TEST_NOPE");
    struct Row {
        const char* text;
        const char* expanded;
    };
    const Row rows[] = {
        {"plain", "plain"},
        {"$", "$"},
        {"$$", "$"},
        {"$$$", "$$"},
        {"$$$$", "$$"},
        {"a$", "a$"},
        {"$$a", "$a"},
        {"$A", "$A"},
        {"{A}", "{A}"},
        {"a}b", "a}b"},
        {"$${A}", "${A}"},
        {"${A}", "va"},
        {"${A}${A}", "vava"},
        {"x${A}y", "xvay"},
        {"${NATPY_TEST_NOPE:-d}", "d"},
        {"${NATPY_TEST_NOPE:-}", ""},
        {"${NATPY_TEST_NOPE:-${A}}", "va"},
        {"${NATPY_TEST_NOPE:-${NATPY_TEST_NOPE:-deep}}", "deep"},
        {"${NATPY_TEST_NOPE:-a$$b}", "a$b"},
        {"${NATPY_TEST_NOPE:-$$}", "$"},
        {"${NATPY_TEST_NOPE:-$${}", "${"},
        {"${A:-ignored}", "va"},
        {"${EMPTY:-filled}", "filled"},
        {"${EMPTY}", ""},
        {"[${EMPTY}]", "[]"},
        {"${NATPY_TEST_NOPE:-x:-y}", "x:-y"},
        {"${A:-x:-y}", "va"},
        {"${VARIANT}/${TARGET}", "default/t"},
    };
    // The text is the value of a define: the one place besides the `env` table where an empty result is legal.
    for (const Row& row : rows) {
        const ProjectFile project = load_clean(dir, kProjectTable +
                                                        "[tool.natpy]\nmain = \"app.main\"\ntarget = \"t\"\n"
                                                        "env = { A = \"va\", EMPTY = \"\" }\n"
                                                        "defines = { X = '" +
                                                        row.text + "' }\n");
        Resolved resolved = resolve(project, "");
        const std::string want = std::string("X=") + row.expanded;
        if (!resolved.variant.has_value() || resolved.variant->child.defines.size() != 1 ||
            resolved.variant->child.defines[0] != want) {
            natpy::test::report_failure(__FILE__, __LINE__,
                                        std::string("'") + row.text + "' should expand to '" + row.expanded +
                                            "'; got " +
                                            (resolved.variant.has_value() && !resolved.variant->child.defines.empty()
                                                 ? "'" + resolved.variant->child.defines[0] + "'"
                                                 : "an error:\n" + describe_all(resolved.diagnostics)));
        }
    }

    // Defaults inside defaults nest, within reason.
    const auto nested = [](int levels) {
        std::string text;
        for (int i = 0; i < levels; ++i) text += "${NATPY_TEST_NOPE:-";
        text += "deep";
        text.append(static_cast<std::size_t>(levels), '}');
        return text;
    };
    const auto expand_nested = [&](int levels) {
        const std::string toml = kProjectTable + "[tool.natpy]\nmain = \"app.main\"\ntarget = \"t\"\n"
                                                 "cxxflags = ['" + nested(levels) + "']\n";
        return resolve(load_clean(dir, toml), "");
    };
    const Resolved shallow = expand_nested(20);
    NATPY_REQUIRE(shallow.variant.has_value() && shallow.variant->child.cxxflags.size() == 1);
    NATPY_CHECK_EQ(shallow.variant->child.cxxflags[0], "deep");
    const Resolved deep = expand_nested(5000);
    NATPY_CHECK(!deep.variant.has_value());
    EXPECT_ERROR(deep.diagnostics, "variables are nested more than 64 levels deep");

    // A chain of env entries, each one used before it is defined, is bounded the same way.
    std::string chain = "env = { ";
    for (int i = 200; i >= 1; --i) chain += "E" + std::to_string(i) + " = \"${E" + std::to_string(i - 1) + "}\", ";
    chain += "E0 = \"base\" }\n";
    const Resolved long_chain =
        resolve(load_clean(dir, kProjectTable + "[tool.natpy]\nmain = \"app.main\"\ntarget = \"t\"\n" + chain), "");
    NATPY_CHECK(!long_chain.variant.has_value());
    EXPECT_ERROR(long_chain.diagnostics, "variables are nested more than 64 levels deep");

    struct Bad {
        const char* text;
        const char* message;
    };
    const Bad bad_rows[] = {
        {"${A", "unterminated '${' in '${A'"},
        {"x${NATPY_TEST_NOPE:-${A}", "unterminated '${'"},
        {"${}", "invalid variable name ''"},
        {"${:-d}", "invalid variable name ''"},
        {"${a b}", "invalid variable name 'a b'"},
        {"${${A}}", "invalid variable name '${A}'"},
        {"${NATPY_TEST_NOPE}", "undefined variable 'NATPY_TEST_NOPE'"},
        {"${NATPY_TEST_NOPE:-${NATPY_TEST_NOPE}}", "undefined variable 'NATPY_TEST_NOPE'"},
    };
    for (const Bad& row : bad_rows) {
        const std::string toml = kProjectTable + "[tool.natpy]\nmain = \"app.main\"\ntarget = \"t\"\n"
                                                 "env = { A = \"va\" }\n"
                                                 "cxxflags = ['" + row.text + "']\n";
        const Resolved resolved = resolve(load_clean(dir, toml), "");
        NATPY_CHECK(!resolved.variant.has_value());
        EXPECT_ERROR_AT_TEXT(resolved.diagnostics, toml, std::string("'") + row.text + "'", row.message);
    }
}

void test_interpolation_errors() {
    const fs::path dir = new_project("interp_errors");
    unset_env("NATPY_TEST_UNDEFINED_ONE");
    unset_env("NATPY_TEST_UNDEFINED_TWO");
    const std::string toml = kProjectTable +
                             "[tool.natpy]\n"
                             "main = \"app.main\"\n"
                             "target = \"t\"\n"
                             "cxxflags = [\n"
                             "  \"-ok\",\n"
                             "  \"-I${NATPY_TEST_UNDEFINED_ONE}/inc\",\n"
                             "]\n"
                             "ldflags = [\"-L${unterminated\", \"-L${}\", \"-L${bad name}\"]\n"
                             "cxx = \"${NATPY_TEST_UNDEFINED_TWO:-}/clang\"\n"
                             "env = { E = \"${NATPY_TEST_UNDEFINED_TWO}\" }\n";
    const ProjectFile project = load_clean(dir, toml);
    const Resolved resolved = resolve(project, "");
    NATPY_CHECK(!resolved.variant.has_value());
    EXPECT_ERROR_AT_TEXT(resolved.diagnostics, toml, "\"-I${NATPY_TEST_UNDEFINED_ONE}/inc\"",
                         "undefined variable 'NATPY_TEST_UNDEFINED_ONE' in '-I${NATPY_TEST_UNDEFINED_ONE}/inc'");
    EXPECT_ERROR_AT_TEXT(resolved.diagnostics, toml, "\"-L${unterminated\"", "unterminated '${' in '-L${unterminated'");
    EXPECT_ERROR_AT_TEXT(resolved.diagnostics, toml, "\"-L${}\"", "invalid variable name '' in '-L${}'");
    EXPECT_ERROR_AT_TEXT(resolved.diagnostics, toml, "\"-L${bad name}\"", "invalid variable name 'bad name'");
    EXPECT_ERROR_AT_TEXT(resolved.diagnostics, toml, "\"${NATPY_TEST_UNDEFINED_TWO}\"",
                         "undefined variable 'NATPY_TEST_UNDEFINED_TWO'");
    // A default (even an empty one) is not an error.
    NATPY_CHECK(!reported(resolved.diagnostics, diag::Severity::Error, 0, 0, "${NATPY_TEST_UNDEFINED_TWO:-}/clang"));
    // The hint names the way out.
    NATPY_CHECK(errors_of(resolved.diagnostics).find("${NATPY_TEST_UNDEFINED_ONE:-default}") != std::string::npos);
    // Every bad string is reported, not only the first.
    NATPY_CHECK(errors_of(resolved.diagnostics).size() > 0);
    std::size_t count = 0;
    for (const diag::Diagnostic& d : resolved.diagnostics) count += d.severity == diag::Severity::Error ? 1 : 0;
    NATPY_CHECK_EQ(count, 5u);

    // The same project lists fine: no variable is read.
    ResolveOptions listing;
    listing.interpolate = false;
    const Resolved verbatim = resolve(project, "", cli::ParsedArgs{}, listing);
    NATPY_CHECK_EQ(errors_of(verbatim.diagnostics), "");
    NATPY_REQUIRE(verbatim.variant.has_value());
    NATPY_CHECK_EQ(join(verbatim.variant->child.cxxflags), "-ok|-I${NATPY_TEST_UNDEFINED_ONE}/inc");
    NATPY_CHECK_EQ(verbatim.variant->child.cxx, "${NATPY_TEST_UNDEFINED_TWO:-}/clang");

    // The LTO cache directory is expanded like any other path, and listing leaves it alone.
    const std::string cache = kProjectTable + "[tool.natpy]\nmain = \"app.main\"\ntarget = \"t\"\n"
                                              "lto-cache = \"${NATPY_TEST_UNDEFINED_ONE}/lto\"\n";
    const ProjectFile cached = load_clean(dir, cache);
    EXPECT_ERROR_AT_TEXT(resolve(cached, "").diagnostics, cache, "\"${NATPY_TEST_UNDEFINED_ONE}/lto\"",
                         "undefined variable 'NATPY_TEST_UNDEFINED_ONE'");
    NATPY_CHECK_EQ(resolve_ok(cached, "", cli::ParsedArgs{}, listing).child.lto_cache,
                   "${NATPY_TEST_UNDEFINED_ONE}/lto");
}

// A value the file could not have written as the empty string -- a path, a program, a flag, a flavor id -- is an error
// when its variables expand to nothing, instead of becoming the project directory or an empty argument. A define's
// value and an `env` value are the places an empty result is meant.
void test_empty_expansions() {
    const fs::path dir = new_project("empty_expansions");
    unset_env("NATPY_TEST_E");
    const std::string empty = "\"${NATPY_TEST_E:-}\"";
    const std::string prefix = kProjectTable + "[tool.natpy]\ntarget = \"t\"\n";
    const auto message = [](const std::string& key) {
        return "'" + key + "': '${NATPY_TEST_E:-}' expands to an empty string";
    };

    // One recipe per key, each with the single value that expands to nothing.
    for (const char* key : {"main", "output", "cxx", "cc", "ar", "stdlib-flavor", "vcvars", "lib-flavor", "lto-cache",
                            "out-dir", "wheel-dir", "venv"}) {
        const std::string toml = prefix + (std::string(key) == "main" ? "" : "main = \"app.main\"\n") + key + " = " +
                                 empty + "\n";
        const Resolved resolved = resolve(load_clean(dir, toml), "");
        NATPY_CHECK(!resolved.variant.has_value());
        EXPECT_ERROR_AT_TEXT(resolved.diagnostics, toml, empty, message(key));
    }
    for (const char* key : {"source-paths", "inputs", "libs", "include-dirs", "link-inputs", "lib-search", "sources",
                            "cflags", "cxxflags", "ccflags", "objcflags", "ldflags", "extra-args"}) {
        const std::string toml = prefix + "main = \"app.main\"\n" + key + " = [" + empty + "]\n";
        const Resolved resolved = resolve(load_clean(dir, toml), "");
        NATPY_CHECK(!resolved.variant.has_value());
        EXPECT_ERROR_AT_TEXT(resolved.diagnostics, toml, empty, message(key));
    }
    // The flavor of one library, the script to run, and a table entry that holds a variable defined as empty.
    const std::string flavors = prefix + "main = \"app.main\"\nlib-flavor = { liba = " + empty + " }\n";
    EXPECT_ERROR_AT_TEXT(resolve(load_clean(dir, flavors), "").diagnostics, flavors, empty, message("lib-flavor"));
    const std::string script = prefix + "main = \"app.main\"\nenv-script = [" + empty + ", \"x64\"]\n";
    EXPECT_ERROR_AT_TEXT(resolve(load_clean(dir, script), "").diagnostics, script, empty, message("env-script"));
    const std::string defined_empty = prefix + "main = \"app.main\"\nenv = { NOTHING = \"\" }\n"
                                               "include-dirs = [\"${NOTHING}\"]\n";
    EXPECT_ERROR_AT_TEXT(resolve(load_clean(dir, defined_empty), "").diagnostics, defined_empty, "\"${NOTHING}\"",
                         "'include-dirs': '${NOTHING}' expands to an empty string");

    // Every empty value is reported, not only the first.
    const std::string several = prefix + "main = \"app.main\"\ninclude-dirs = [" + empty + ", " + empty + "]\ncxx = " +
                                empty + "\n";
    std::size_t count = 0;
    for (const diag::Diagnostic& d : resolve(load_clean(dir, several), "").diagnostics) {
        count += d.severity == diag::Severity::Error ? 1 : 0;
    }
    NATPY_CHECK_EQ(count, 3u);

    // The places an empty result is meant: a define's value, an env value, an argument of the environment script.
    const std::string allowed = prefix + "main = \"app.main\"\n"
                                         "defines = { X = " + empty + " }\n"
                                         "env = { NOTHING = " + empty + " }\n"
                                         "env-script = [\"setup.bat\", " + empty + "]\n";
    const ResolvedVariant kept = resolve_ok(load_clean(dir, allowed), "");
    NATPY_CHECK_EQ(join(kept.child.defines), "X=");
    NATPY_REQUIRE(kept.env.size() == 1);
    NATPY_CHECK_EQ(kept.env[0].second, "");
    NATPY_REQUIRE(kept.env_script.size() == 2);
    NATPY_CHECK_EQ(kept.env_script[1], "");

    // Something to expand to, or a default, is fine; so is listing, which reads no variable.
    const std::string filled = prefix + "main = \"app.main\"\ninclude-dirs = [\"${NATPY_TEST_E:-inc}\"]\n";
    NATPY_CHECK_EQ(join(resolve_ok(load_clean(dir, filled), "").child.include_dirs), norm(dir / "inc"));
    set_env("NATPY_TEST_E", "elsewhere");
    NATPY_CHECK_EQ(join(resolve_ok(load_clean(dir, filled), "").child.include_dirs), norm(dir / "elsewhere"));
    unset_env("NATPY_TEST_E");
    ResolveOptions listing;
    listing.interpolate = false;
    const ResolvedVariant listed =
        resolve_ok(load_clean(dir, prefix + "main = \"app.main\"\ninclude-dirs = [" + empty + "]\n"), "",
                   cli::ParsedArgs{}, listing);
    NATPY_CHECK_EQ(join(listed.child.include_dirs), "${NATPY_TEST_E:-}");

    // A variable cannot bring in the sanitizer flag the file itself is not allowed to write.
    const std::string flagged = prefix + "main = \"app.main\"\ncxxflags = [\"-O2\", \"${NATPY_TEST_FLAG:-}x\"]\n"
                                         "ccflags = [\"${NATPY_TEST_FLAG:-}y\"]\n";
    NATPY_CHECK_EQ(join(resolve_ok(load_clean(dir, flagged), "").child.cxxflags), "-O2|x");
    set_env("NATPY_TEST_FLAG", "-fsanitize=");
    const Resolved sanitized = resolve(load_clean(dir, flagged), "");
    NATPY_CHECK(!sanitized.variant.has_value());
    EXPECT_ERROR_AT_TEXT(sanitized.diagnostics, flagged, "\"${NATPY_TEST_FLAG:-}x\"",
                         "'cxxflags' cannot carry '-fsanitize=x'");
    EXPECT_ERROR_AT_TEXT(sanitized.diagnostics, flagged, "\"${NATPY_TEST_FLAG:-}y\"",
                         "'ccflags' cannot carry '-fsanitize=y'");
    unset_env("NATPY_TEST_FLAG");
}

void test_lazy_interpolation() {
    const fs::path dir = new_project("lazy");
    unset_env("NATPY_TEST_CONSOLE_SDK");
    const std::string toml = kProjectTable +
                             "[tool.natpy]\nmain = \"app.main\"\n"
                             "[tool.natpy.variants.pc]\ntarget = \"windows-x86_64-gnu\"\n"
                             "[tool.natpy.variants.console]\n"
                             "target = \"console-1\"\n"
                             "cxx = \"${NATPY_TEST_CONSOLE_SDK}/bin/clang++\"\n"
                             "include-dirs = [\"${NATPY_TEST_CONSOLE_SDK}/include\"]\n"
                             "sources = [\"${NATPY_TEST_CONSOLE_SDK}/src/*.c\"]\n"
                             "source-paths = [\"${NATPY_TEST_CONSOLE_SDK}/modules\"]\n";
    const ProjectFile project = load_clean(dir, toml);

    // Listing every variant needs no SDK; neither does building the one that does not use it.
    ResolveOptions listing;
    listing.interpolate = false;
    diag::DiagnosticSink sink;
    const auto all = resolve_all_variants(project, cli::ParsedArgs{}, listing, sink);
    NATPY_CHECK_EQ(errors_of(sink), "");
    NATPY_REQUIRE(all.has_value() && all->size() == 2);
    NATPY_CHECK_EQ((*all)[0].name, "console");  // sorted by name
    NATPY_CHECK_EQ((*all)[1].name, "pc");
    const ResolvedVariant& console = (*all)[0];
    NATPY_CHECK_EQ(console.child.cxx, "${NATPY_TEST_CONSOLE_SDK}/bin/clang++");
    NATPY_CHECK_EQ(join(console.child.include_dirs), "${NATPY_TEST_CONSOLE_SDK}/include");
    NATPY_CHECK_EQ(join(console.child.source_paths), "${NATPY_TEST_CONSOLE_SDK}/modules");  // not checked for existence
    NATPY_CHECK_EQ(join(console.child.extra_sources), "${NATPY_TEST_CONSOLE_SDK}/src/*.c");  // not globbed
    NATPY_CHECK_EQ(console.output_rel, "build/natpy/console/demo");
    resolve_ok(project, "pc");

    // Building the console variant without the SDK is an error at the first string that needs it; the others in
    // that variant follow.
    const Resolved built = resolve(project, "console");
    NATPY_CHECK(!built.variant.has_value());
    EXPECT_ERROR_AT_TEXT(built.diagnostics, toml, "\"${NATPY_TEST_CONSOLE_SDK}/bin/clang++\"", "undefined variable");
    EXPECT_ERROR_AT_TEXT(built.diagnostics, toml, "\"${NATPY_TEST_CONSOLE_SDK}/include\"", "undefined variable");
    EXPECT_ERROR_AT_TEXT(built.diagnostics, toml, "\"${NATPY_TEST_CONSOLE_SDK}/src/*.c\"", "undefined variable");

    // With the SDK present the variant resolves: paths, globs and the source-path check all apply.
    const fs::path sdk = dir / "sdk";
    write_file(sdk / "src" / "b.c", "int b;\n");
    write_file(sdk / "src" / "a.c", "int a;\n");
    write_file(sdk / "src" / "ignored.h", "\n");
    fs::create_directories(sdk / "modules");
    set_env("NATPY_TEST_CONSOLE_SDK", sdk.string().c_str());
    const ResolvedVariant ready = resolve_ok(project, "console");
    NATPY_CHECK_EQ(ready.child.cxx, norm(sdk / "bin" / "clang++"));
    NATPY_CHECK_EQ(join(ready.child.extra_sources), norm(sdk / "src" / "a.c") + "|" + norm(sdk / "src" / "b.c"));
    NATPY_CHECK_EQ(join(ready.child.source_paths), norm(sdk / "modules"));
    unset_env("NATPY_TEST_CONSOLE_SDK");
}

// ---------------------------------------------------------------------------------------------------------------
// Validation across variants
// ---------------------------------------------------------------------------------------------------------------

diag::DiagnosticSink resolve_all_errors(const ProjectFile& project, const cli::ParsedArgs& args = {},
                                        ResolveOptions options = {}) {
    options.interpolate = false;
    diag::DiagnosticSink sink;
    const auto all = resolve_all_variants(project, args, options, sink);
    NATPY_CHECK_EQ(all.has_value(), errors_of(sink).empty());
    return sink;
}

// `wheel-group`: the flavors of a target that share a payload wheel.
void test_wheel_group() {
    const fs::path dir = new_project("wheel_group");
    const std::string head = kProjectTable + "[tool.natpy]\ntarget = \"iOS_arm64\"\n";
    const ProjectFile project =
        load_clean(dir, head + "[tool.natpy.variants.a]\nwheel-group = \"\"\n"
                               "[tool.natpy.variants.b]\ninherits = \"a\"\noptimize = \"s\"\n"
                               "[tool.natpy.variants.b-shared]\ninherits = \"b\"\nlinkage = \"shared\"\n"
                               "[tool.natpy.variants.c]\ninherits = \"a\"\nlto = true\nwheel-group = \"Big_lto\"\n"
                               "[tool.natpy.variants.d]\noptimize = 3\n");
    const std::string dist = resolve_ok(project, "a").dist;
    NATPY_CHECK_EQ(resolve_ok(project, "a").payload_dist, dist + "-ios-arm64");
    NATPY_CHECK_EQ(resolve_ok(project, "b").payload_dist, dist + "-ios-arm64");
    NATPY_CHECK_EQ(resolve_ok(project, "b").flavor_extra, "ios-arm64-os");
    NATPY_CHECK_EQ(resolve_ok(project, "b-shared").payload_dist, dist + "-ios-arm64-shared");
    NATPY_CHECK_EQ(resolve_ok(project, "c").payload_dist, dist + "-ios-arm64-big-lto");
    NATPY_CHECK_EQ(resolve_ok(project, "d").payload_dist, dist + "-ios-arm64-o3");
    NATPY_CHECK(!resolve_ok(project, "d").wheel_group.has_value());
    NATPY_CHECK_EQ(errors_of(resolve_all_errors(project)), "");

    // An unpublished variant keeps a wheel of its own, so it never overwrites a published one.
    const ProjectFile local =
        load_clean(dir, head + "[tool.natpy.variants.a]\nwheel-group = \"\"\n"
                               "[tool.natpy.variants.dbg]\ninherits = \"a\"\npublish = false\noptimize = 1\n");
    NATPY_CHECK_EQ(resolve_ok(local, "dbg").payload_dist, dist + "-ios-arm64-o1");

    // One name, two groups: a group called like the shared twins' suffix, or like a flavor.
    const std::string shared = head + "[tool.natpy.variants.a]\nwheel-group = \"shared\"\n"
                                      "[tool.natpy.variants.b]\nwheel-group = \"\"\nlinkage = \"shared\"\n";
    EXPECT_ERROR_AT_TEXT(resolve_all_errors(load_clean(dir, shared)), shared, "[tool.natpy.variants.b]",
                         "variants 'a' and 'b' would both be packed as");
    const std::string flavor = head + "[tool.natpy.variants.a]\nwheel-group = \"o3\"\n"
                                      "[tool.natpy.variants.b]\noptimize = 3\n";
    EXPECT_ERROR_AT_TEXT(resolve_all_errors(load_clean(dir, flavor)), flavor, "[tool.natpy.variants.b]",
                         "variants 'a' and 'b' would both be packed as");

    const std::string bad = head + "[tool.natpy.variants.a]\nwheel-group = \"-x\"\n";
    EXPECT_ERROR_AT_TEXT(load(dir, bad).diagnostics, bad, "\"-x\"", "'wheel-group' must be a part of");
    const std::string docs = head + "[tool.natpy.variants.a]\nwheel-group = \"\"\n"
                                    "[tool.natpy.variants.b]\ninherits = \"a\"\noptimize = 2\ndocs = [\"*.md\"]\n";
    EXPECT_ERROR_AT_TEXT(load(dir, docs).diagnostics, docs, "[tool.natpy.variants.b]",
                         "variant 'b' shares its payload wheel");
}

void test_duplicate_target_flavor() {
    const fs::path dir = new_project("duplicates");
    const std::string head = kProjectTable + "[tool.natpy]\ntarget = \"ps5\"\n";
    // Two published library variants with one target and one flavor would produce the same payload wheel.
    const std::string toml = head +
                             "[tool.natpy.variants.first]\noptimize = 3\nlto = true\n"
                             "[tool.natpy.variants.second]\noptimize = 3\nlto = true\n"
                             "[tool.natpy.variants.other-flavor]\noptimize = 2\n";
    const ProjectFile project = load_clean(dir, toml);
    const diag::DiagnosticSink sink = resolve_all_errors(project);
    EXPECT_ERROR_AT_TEXT(sink, toml, "[tool.natpy.variants.second]",
                         "variants 'first' and 'second' both publish target 'ps5' at flavor 'o3-lto'");
    NATPY_CHECK_EQ(errors_of(sink).find("other-flavor"), std::string::npos);

    // Telling them apart (or not publishing one of them) fixes it.
    NATPY_CHECK_EQ(
        errors_of(resolve_all_errors(load_clean(dir, head + "[tool.natpy.variants.first]\noptimize = 3\n"
                                                            "[tool.natpy.variants.second]\noptimize = 2\n"))),
        "");
    NATPY_CHECK_EQ(errors_of(resolve_all_errors(
                       load_clean(dir, head + "[tool.natpy.variants.first]\noptimize = 3\n"
                                              "[tool.natpy.variants.second]\noptimize = 3\npublish = false\n"))),
                   "");
    // Applications never publish, so they may share a target and flavor.
    NATPY_CHECK_EQ(errors_of(resolve_all_errors(
                       load_clean(dir, head + "main = \"app.main\"\n"
                                              "[tool.natpy.variants.first]\n[tool.natpy.variants.second]\n"))),
                   "");
    // A command-line flavor override can create the clash.
    cli::ParsedArgs args;
    args.optimize = "3";
    give(args, {"optimize"});
    NATPY_CHECK(!errors_of(resolve_all_errors(load_clean(dir, head + "[tool.natpy.variants.first]\noptimize = 1\n"
                                                                     "[tool.natpy.variants.second]\noptimize = 2\n"),
                                              args))
                     .empty());
}

void test_extras_collision() {
    const fs::path dir = new_project("extras");
    // Different labels, one normalized extra (PEP 685): a single extra cannot select both payloads.
    const std::string toml = kProjectTable +
                             "[tool.natpy]\n"
                             "[tool.natpy.variants.a]\ntarget = \"windows-x86_64-msvc\"\n"
                             "[tool.natpy.variants.b]\ntarget = \"windows_x86-64.msvc\"\n"
                             "[tool.natpy.variants.c]\ntarget = \"windows-x86-64-msvc\"\n";
    const ProjectFile project = load_clean(dir, toml);
    const diag::DiagnosticSink sink = resolve_all_errors(project);
    EXPECT_ERROR_AT_TEXT(sink, toml, "[tool.natpy.variants.b]",
                         "targets 'windows-x86_64-msvc' (variant 'a') and 'windows_x86-64.msvc' are the same extra "
                         "once normalized ('windows-x86-64-msvc')");
    EXPECT_ERROR_AT_TEXT(sink, toml, "[tool.natpy.variants.c]", "are the same extra once normalized");

    // The same raw target in two flavors is fine: they share one extra and differ in payload.
    NATPY_CHECK_EQ(errors_of(resolve_all_errors(load_clean(
                       dir, kProjectTable + "[tool.natpy]\ntarget = \"x-1\"\n[tool.natpy.variants.o0]\n"
                                            "[tool.natpy.variants.o3]\noptimize = 3\n"))),
                   "");
    // Unpublished variants take no extra.
    NATPY_CHECK_EQ(errors_of(resolve_all_errors(load_clean(
                       dir, kProjectTable + "[tool.natpy]\n[tool.natpy.variants.a]\ntarget = \"a.b\"\n"
                                            "[tool.natpy.variants.b]\ntarget = \"a-b\"\npublish = false\n"))),
                   "");

    // The flavor extra `<extra>-<flavor>` shares the namespace: a target that is spelled like it is a collision.
    const std::string flavor_vs_target = kProjectTable +
                                         "[tool.natpy]\n"
                                         "[tool.natpy.variants.a]\ntarget = \"ps5-o3-lto\"\n"
                                         "[tool.natpy.variants.b]\ntarget = \"ps5\"\noptimize = 3\nlto = true\n";
    EXPECT_ERROR_AT_TEXT(resolve_all_errors(load_clean(dir, flavor_vs_target)), flavor_vs_target,
                         "[tool.natpy.variants.b]",
                         "extra 'ps5-o3-lto' would be generated twice: as the flavor extra of variant 'b' (target "
                         "'ps5', flavor 'o3-lto') and as the target extra of variant 'a' (target 'ps5-o3-lto')");
    // ...unless one of them is not published.
    NATPY_CHECK_EQ(errors_of(resolve_all_errors(load_clean(
                       dir, kProjectTable + "[tool.natpy]\n[tool.natpy.variants.a]\ntarget = \"ps5-o3-lto\"\n"
                                            "publish = false\n[tool.natpy.variants.b]\ntarget = \"ps5\"\n"
                                            "optimize = 3\nlto = true\n"))),
                   "");

    // A project group that has a flavor extra's name is an error (the group of a target extra is merged instead).
    const std::string own_flavor = kProjectTable +
                                   "[project.optional-dependencies]\nps5-o0 = [\"x\"]\nps5 = [\"y\"]\n"
                                   "[tool.natpy]\n[tool.natpy.variants.a]\ntarget = \"ps5\"\n";
    EXPECT_ERROR_AT_TEXT(resolve_all_errors(load_clean(dir, own_flavor)), own_flavor, "ps5-o0 =",
                         "[project.optional-dependencies] 'ps5-o0' has the name of the flavor extra of variant 'a' "
                         "(target 'ps5', flavor 'o0'), which the umbrella wheel generates; rename the group");
    NATPY_CHECK_EQ(errors_of(resolve_all_errors(load_clean(
                       dir, kProjectTable + "[project.optional-dependencies]\nps5 = [\"y\"]\nps5-o3 = [\"z\"]\n"
                                            "[tool.natpy]\n[tool.natpy.variants.a]\ntarget = \"ps5\"\n"))),
                   "");  // 'ps5' is merged into the target extra; 'ps5-o3' is no flavor extra of this project
    NATPY_CHECK_EQ(errors_of(resolve_all_errors(load_clean(
                       dir, kProjectTable + "[project.optional-dependencies]\nps5-o0 = [\"x\"]\n"
                                            "[tool.natpy]\n[tool.natpy.variants.a]\ntarget = \"ps5\"\npublish = false\n"))),
                   "");  // an unpublished variant generates no extra

    // Flavor extras of different targets and flavors never collide.
    NATPY_CHECK_EQ(errors_of(resolve_all_errors(load_clean(
                       dir, kProjectTable + "[tool.natpy]\n[tool.natpy.variants.a]\ntarget = \"ps5\"\n"
                                            "[tool.natpy.variants.b]\ntarget = \"ps5\"\noptimize = 3\nlto = true\n"
                                            "[tool.natpy.variants.c]\ntarget = \"ps4\"\n"))),
                   "");
}

// `flavor_extra`: the umbrella extra that selects one payload, and the `--extra` a project that declares it syncs.
void test_flavor_extras() {
    const fs::path dir = new_project("flavor_extras");
    const std::string toml = kProjectTable +
                             "[project.optional-dependencies]\n"
                             "windows-x86-64-msvc = [\"x\"]\nwindows-x86-64-msvc-o3-lto = [\"y\"]\n"
                             "[tool.natpy]\ntarget = \"windows_x86_64.msvc\"\n"
                             "[tool.natpy.variants.lib]\nemit = \"library\"\noptimize = 3\nlto = true\n"
                             "[tool.natpy.variants.lib-o0]\nemit = \"library\"\n"
                             "[tool.natpy.variants.lib-os]\nemit = \"library\"\noptimize = \"s\"\n"
                             "[tool.natpy.variants.app]\nmain = \"app.main\"\noptimize = 3\nlto = true\n"
                             "[tool.natpy.variants.app-o0]\nmain = \"app.main\"\n";
    const Loaded loaded = load(dir, toml);
    NATPY_REQUIRE(loaded.project.has_value());
    // The project declares `windows-x86-64-msvc-o3-lto`, which `lib` would generate: the library cannot publish.
    EXPECT_ERROR_AT_TEXT(resolve_all_errors(*loaded.project), toml, "windows-x86-64-msvc-o3-lto =",
                         "has the name of the flavor extra of variant 'lib'");
    // ...but a project that only consumes can use it: the application's flavor selects the extra.
    const std::string consumer = kProjectTable +
                                 "[project.optional-dependencies]\n"
                                 "windows-x86-64-msvc = [\"x\"]\nwindows-x86-64-msvc-o3-lto = [\"y\"]\n"
                                 "[tool.natpy]\ntarget = \"windows_x86_64.msvc\"\n"
                                 "[tool.natpy.variants.app]\nmain = \"app.main\"\noptimize = 3\nlto = true\n"
                                 "[tool.natpy.variants.app-o0]\nmain = \"app.main\"\n"
                                 "[tool.natpy.variants.app-os]\nmain = \"app.main\"\noptimize = \"s\"\n";
    const ProjectFile consuming = load_clean(dir, consumer);
    NATPY_CHECK_EQ(join(resolve_ok(consuming, "app").uv_sync_args), "--extra|windows-x86-64-msvc-o3-lto");
    NATPY_CHECK_EQ(join(resolve_ok(consuming, "app-o0").uv_sync_args), "--extra|windows-x86-64-msvc");
    NATPY_CHECK_EQ(join(resolve_ok(consuming, "app-os").uv_sync_args), "--extra|windows-x86-64-msvc");
    NATPY_CHECK(resolve_ok(consuming, "app").flavor_extra.empty());   // only a library has one

    // A library's flavor extra is the normalized target and flavor, whatever the spelling of the target.
    const ProjectFile library = load_clean(
        dir, kProjectTable + "[tool.natpy]\ntarget = \"windows_x86_64.msvc\"\n"
                             "[tool.natpy.variants.lib]\nemit = \"library\"\noptimize = 3\nlto = true\n"
                             "[tool.natpy.variants.lib-o0]\nemit = \"library\"\n"
                             "[tool.natpy.variants.lib-os]\nemit = \"library\"\noptimize = \"s\"\n");
    NATPY_CHECK_EQ(resolve_ok(library, "lib").flavor_extra, "windows-x86-64-msvc-o3-lto");
    NATPY_CHECK_EQ(resolve_ok(library, "lib-o0").flavor_extra, "windows-x86-64-msvc-o0");
    NATPY_CHECK_EQ(resolve_ok(library, "lib-os").flavor_extra, "windows-x86-64-msvc-os");
    NATPY_CHECK_EQ(resolve_ok(library, "lib").extra, "windows-x86-64-msvc");
    NATPY_CHECK_EQ(resolve_ok(library, "lib").payload_dist, "demo-windows-x86-64-msvc-o3-lto");
}

void test_host_target() {
    const fs::path dir = new_project("host");
    const std::string toml = kProjectTable +
                             "[tool.natpy]\ntarget = \"host\"\nmain = \"app.main\"\n"
                             "[tool.natpy.variants.app]\n"
                             "[tool.natpy.variants.app-msvc]\nwindows-toolchain = \"msvc\"\n"
                             "[tool.natpy.variants.local-lib]\nemit = \"library\"\npublish = false\n"
                             "[tool.natpy.variants.shipped-lib]\nemit = \"library\"\n";
    const ProjectFile project = load_clean(dir, toml);

    // "host" is the machine's triple, chosen with the merged windows-toolchain.
    using natpy::backend::WindowsToolchain;
    const ResolvedVariant app = resolve_ok(project, "app");
    NATPY_CHECK_EQ(app.target, natpy::driver::host_triple(WindowsToolchain::Mingw));
    NATPY_CHECK_EQ(app.child.target, app.target);
    NATPY_CHECK_EQ(app.extra, natpy::package::normalize_extra(app.target));
    NATPY_CHECK_EQ(resolve_ok(project, "app-msvc").target, natpy::driver::host_triple(WindowsToolchain::Msvc));

    // It is for local variants: a library you do not publish may use it, and a published library may be *built*
    // with it (a bundle for local use) -- but not packed into a wheel, and not listed.
    resolve_ok(project, "local-lib");
    resolve_ok(project, "shipped-lib");
    cli::ParsedArgs wheel;
    wheel.emit = "wheel";
    give(wheel, {"emit"});
    const Resolved wheel_local = resolve(project, "local-lib", wheel);
    NATPY_CHECK_EQ(errors_of(wheel_local.diagnostics), "");
    const Resolved wheel_shipped = resolve(project, "shipped-lib", wheel);
    NATPY_CHECK(!wheel_shipped.variant.has_value());
    EXPECT_ERROR_AT_TEXT(wheel_shipped.diagnostics, toml, "\"host\"", "target \"host\" cannot be published");
    EXPECT_ERROR(wheel_shipped.diagnostics, "variant 'shipped-lib'");
    // An application may use "host" even in a wheel-emitting invocation: it has nothing to publish.
    resolve_ok(project, "app", wheel);
    cli::ParsedArgs umbrella;
    umbrella.emit = "umbrella-wheel";
    give(umbrella, {"emit"});
    NATPY_CHECK(!resolve(project, "shipped-lib", umbrella).variant.has_value());

    // Listing (and the umbrella wheel) resolve every variant: one published library with "host" fails it.
    const diag::DiagnosticSink listed = resolve_all_errors(project);
    EXPECT_ERROR_AT_TEXT(listed, toml, "\"host\"", "target \"host\" cannot be published");
    // Without that variant the same project lists fine, host application variants included.
    const std::string no_shipped = toml.substr(0, toml.find("[tool.natpy.variants.shipped-lib]"));
    NATPY_CHECK_EQ(errors_of(resolve_all_errors(load_clean(dir, no_shipped))), "");
    // A published library names a real target, "host" or not.
    NATPY_CHECK_EQ(
        errors_of(resolve_all_errors(load_clean(dir, no_shipped + "[tool.natpy.variants.named-lib]\n"
                                                                  "emit = \"library\"\ntarget = \"ps5\"\n"))),
        "");
}

// ---------------------------------------------------------------------------------------------------------------
// Sources, paths, naming
// ---------------------------------------------------------------------------------------------------------------

void test_objc_sources() {
    const fs::path dir = new_project("objc");
    write_file(dir / "native" / "glue_c.c", "int c;\n");
    write_file(dir / "native" / "glue_cpp.cpp", "int cpp;\n");
    write_file(dir / "native" / "glue_objc.m", "int m;\n");
    write_file(dir / "native" / "glue_objcxx.mm", "int mm;\n");
    write_file(dir / "native" / "sub" / "deep" / "more.m", "int more;\n");
    write_file(dir / "native" / "sub" / "also.mm", "int also;\n");
    write_file(dir / "native" / "notes.txt", "n\n");
    write_file(dir / "native" / "sub" / "skip.h", "\n");
    const std::string toml = kProjectTable +
                             "[tool.natpy]\nmain = \"app.main\"\ntarget = \"macos-universal\"\n"
                             "[tool.natpy.variants.gamma]\n"
                             "sources = [\"native/**/*.m\", \"native/*.mm\", \"native/glue_c.c\", \"native/*.cpp\", "
                             "\"native/*.m\", \"native/sub/*.mm\"]\n"
                             "objcflags = [\"-fobjc-arc\"]\n"
                             "ldflags = [\"-framework\", \"Foundation\"]\n"
                             "export-ldflags = [\"-ObjC\"]\n";
    const ProjectFile project = load_clean(dir, toml);
    const ResolvedVariant gamma = resolve_ok(project, "gamma");

    // Per pattern, sorted; patterns keep their order; a file matched twice is listed once.
    const fs::path native = dir / "native";
    const std::vector<std::string> expected = {
        norm(native / "glue_objc.m"),         norm(native / "sub" / "deep" / "more.m"),
        norm(native / "glue_objcxx.mm"),      norm(native / "glue_c.c"),
        norm(native / "glue_cpp.cpp"),        norm(native / "sub" / "also.mm"),
    };
    NATPY_CHECK_EQ(join(gamma.child.extra_sources, "\n"), join(expected, "\n"));
    NATPY_CHECK_EQ(join(gamma.child.objcflags), "-fobjc-arc");
    NATPY_CHECK_EQ(join(gamma.child.ldflags), "-framework|Foundation");
    NATPY_CHECK_EQ(join(gamma.child.export_ldflags), "-ObjC");
    NATPY_CHECK(given(gamma.child, "extra_sources"));
    NATPY_CHECK(given(gamma.child, "objcflags"));
    EXPECT_ROUND_TRIP(gamma.child);
    using natpy::backend::SourceLanguage;
    using natpy::backend::source_language_for_path;
    NATPY_CHECK(source_language_for_path(gamma.child.extra_sources[0]) == SourceLanguage::ObjC);
    NATPY_CHECK(source_language_for_path(gamma.child.extra_sources[2]) == SourceLanguage::ObjCxx);
    NATPY_CHECK(source_language_for_path(gamma.child.extra_sources[3]) == SourceLanguage::C);
    NATPY_CHECK(source_language_for_path(gamma.child.extra_sources[4]) == SourceLanguage::Cxx);

    // A pattern that matches nothing is an error; so is a literal file that does not exist.
    const std::string missing = kProjectTable +
                                "[tool.natpy]\nmain = \"app.main\"\ntarget = \"t\"\n"
                                "sources = [\"native/*.cc\", \"native/absent.c\", \"native/glue_c.c\"]\n";
    const ProjectFile missing_project = load_clean(dir, missing);
    const Resolved resolved = resolve(missing_project, "");
    NATPY_CHECK(!resolved.variant.has_value());
    EXPECT_ERROR_AT_TEXT(resolved.diagnostics, missing, "\"native/*.cc\"",
                         "'sources' pattern 'native/*.cc' matches no file");
    EXPECT_ERROR_AT_TEXT(resolved.diagnostics, missing, "\"native/absent.c\"",
                         "source file 'native/absent.c' does not exist");

    // A pattern whose extension comes from a variable can match a file of another kind: an error naming that file.
    const std::string stray = kProjectTable +
                              "[tool.natpy]\nmain = \"app.main\"\ntarget = \"t\"\nenv = { EXT = \"\" }\n"
                              "sources = [\"native/*${EXT}\"]\n";
    const Resolved stray_resolved = resolve(load_clean(dir, stray), "");
    NATPY_CHECK(!stray_resolved.variant.has_value());
    EXPECT_ERROR(stray_resolved.diagnostics, "notes.txt");
    EXPECT_ERROR(stray_resolved.diagnostics, "is not a .c, .cpp, .cc, .cxx, .c++, .m or .mm file");
    // `?` matches one character; an absolute pattern works too.
    const std::string absolute = kProjectTable + "[tool.natpy]\nmain = \"app.main\"\ntarget = \"t\"\nsources = [\"" +
                                 (native / "glue_?.c").generic_string() + "\"]\n";
    NATPY_CHECK_EQ(join(resolve_ok(load_clean(dir, absolute), "").child.extra_sources), norm(native / "glue_c.c"));
}

// The wildcard forms of `sources`, on a small tree.
void test_source_globs() {
    const fs::path dir = new_project("globs");
    for (const char* file : {"a.c", "b.c", "ab.c", "a1.cpp", ".hidden.c", "sub/x.c", "sub/deep/y.c", "sub/deep/z.cc",
                             "sub/deep/more/w.c", "other/q.c"}) {
        write_file(dir / "tree" / file, "x\n");
    }
    const auto expand = [&](const std::string& pattern) {
        const ProjectFile project = load_clean(dir, kProjectTable +
                                                        "[tool.natpy]\nmain = \"app.main\"\ntarget = \"t\"\n"
                                                        "sources = ['" +
                                                        pattern + "']\n");
        Resolved resolved = resolve(project, "");
        std::string out;
        if (!resolved.variant.has_value()) return "ERROR: " + errors_of(resolved.diagnostics);
        for (const std::string& file : resolved.variant->child.extra_sources) {
            out += (out.empty() ? "" : " ") + fs::path(file).lexically_relative(dir / "tree").generic_string();
        }
        return out;
    };
    NATPY_CHECK_EQ(expand("tree/a.c"), "a.c");
    NATPY_CHECK_EQ(expand("tree/*.c"), ".hidden.c a.c ab.c b.c");
    NATPY_CHECK_EQ(expand("tree/?.c"), "a.c b.c");
    NATPY_CHECK_EQ(expand("tree/a?.c"), "ab.c");
    NATPY_CHECK_EQ(expand("tree/a*.c"), "a.c ab.c");
    NATPY_CHECK_EQ(expand("tree/*.cpp"), "a1.cpp");
    NATPY_CHECK_EQ(expand("tree/**/y.c"), "sub/deep/y.c");
    NATPY_CHECK_EQ(expand("tree/**/*.c"),
                   ".hidden.c a.c ab.c b.c other/q.c sub/deep/more/w.c sub/deep/y.c sub/x.c");
    NATPY_CHECK_EQ(expand("tree/sub/**/*.c"), "sub/deep/more/w.c sub/deep/y.c sub/x.c");
    NATPY_CHECK_EQ(expand("tree/sub/*/y.c"), "sub/deep/y.c");
    NATPY_CHECK_EQ(expand("tree/*/x.c"), "sub/x.c");
    NATPY_CHECK_EQ(expand("tree/sub/deep/../x.c"), "sub/x.c");
    NATPY_CHECK_EQ(expand("./tree/./a.c"), "a.c");
    NATPY_CHECK_EQ(expand("tree/sub/**/deep/*.cc"), "sub/deep/z.cc");
    // A directory is not a source file, however the pattern names it.
    NATPY_CHECK(expand("tree/sub.c").rfind("ERROR:", 0) == 0);
    NATPY_CHECK(expand("tree/[ab].c").rfind("ERROR:", 0) == 0);  // brackets are ordinary characters
    NATPY_CHECK(expand("tree/*/*/*/*.c") == "sub/deep/more/w.c");
    NATPY_CHECK(expand("tree/nothing/*.c").rfind("ERROR:", 0) == 0);
    // An absolute pattern ignores the project root, and `**` also matches nothing but the directory itself.
    NATPY_CHECK_EQ(expand((dir / "tree" / "**" / "b.c").generic_string()), "b.c");
}

// File groups (project-config.md, "File groups"): the `file-groups` array of a variant, its errors, its layers and
// its lowering into the child's `--file-group` options; and the `section-gc` switch next to it.
void test_file_groups() {
    const fs::path dir = new_project("filegroups");
    for (const char* file : {"src/hot/a.py", "src/hot/deep/b.py", "src/app/main.py", "src/cold/c.py",
                             "native/fast_x.c", "native/notes.txt"}) {
        write_file(dir / file, "x = 1\n");
    }
    const std::string head = kProjectTable + "[tool.natpy]\nmain = \"app.main\"\ntarget = \"t\"\noptimize = \"s\"\n";
    const std::string valid = head +
                              "[tool.natpy.variants.release]\nlto = true\n"
                              "[[tool.natpy.variants.release.file-groups]]\n"
                              "globs = [\"src/hot/**/*.py\", \"native/fast_*.c\"]\noptimize = 3\nlto = false\n"
                              "flags = [\"-ffast-math\"]\n"
                              "[[tool.natpy.variants.release.file-groups]]\n"
                              "globs = [\"src/app/main.py\"]\noverride-flags = [\"-DX=1\"]\nflags = [\"-g1\"]\n";

    // The groups reach the child in order, with absolute globs and every setting; `override-flags` replaces and its
    // entries come before `flags`.
    {
        const ProjectFile project = load_clean(dir, valid);
        NATPY_REQUIRE(project.variants.size() == 1u);
        NATPY_CHECK(project.variants[0].file_groups.size() == 2u);
        const ResolvedVariant resolved = resolve_ok(project, "release");
        const std::vector<cli::FileGroup>& groups = resolved.child.file_groups;
        NATPY_REQUIRE(groups.size() == 2u);
        NATPY_CHECK_EQ(join(groups[0].globs), norm(dir / "src/hot/**/*.py") + "|" + norm(dir / "native/fast_*.c"));
        NATPY_CHECK_EQ(groups[0].optimize, "3");
        NATPY_CHECK(groups[0].lto.has_value() && !*groups[0].lto);
        NATPY_CHECK_EQ(join(groups[0].flags), "-ffast-math");
        NATPY_CHECK(!groups[0].replace_flags);
        NATPY_CHECK_EQ(join(groups[1].globs), norm(dir / "src/app/main.py"));
        NATPY_CHECK(groups[1].optimize.empty() && !groups[1].lto.has_value());
        NATPY_CHECK(groups[1].replace_flags);
        NATPY_CHECK_EQ(join(groups[1].flags), "-DX=1|-g1");
        NATPY_CHECK(given(resolved.child, "file_groups"));
        NATPY_CHECK_EQ(resolved.child.optimize, "s");  // the variant's own setting is untouched
        NATPY_CHECK_EQ(resolved.flavor, "os-lto");     // a group is not part of the flavor
        EXPECT_ROUND_TRIP(resolved.child);
    }

    // `inherits`: the parent's groups come first, then the variant's own.
    {
        const ProjectFile project = load_clean(
            dir, head +
                     "[tool.natpy.variants.base]\nlto = true\n"
                     "[[tool.natpy.variants.base.file-groups]]\nglobs = [\"src/cold/*.py\"]\noptimize = 0\n"
                     "[tool.natpy.variants.derived]\ninherits = \"base\"\n"
                     "[[tool.natpy.variants.derived.file-groups]]\nglobs = [\"src/hot/*.py\"]\noptimize = 3\n");
        const ResolvedVariant derived = resolve_ok(project, "derived");
        NATPY_REQUIRE(derived.child.file_groups.size() == 2u);
        NATPY_CHECK_EQ(derived.child.file_groups[0].optimize, "0");
        NATPY_CHECK_EQ(derived.child.file_groups[1].optimize, "3");
        NATPY_CHECK_EQ(resolve_ok(project, "base").child.file_groups.size(), std::size_t{1});
    }

    // A variable in a glob is expanded; without interpolation the text stays as written.
    {
        set_env("NATPY_TEST_HOT_DIR", "hot");
        const std::string toml = head +
                                 "[tool.natpy.variants.v]\n[[tool.natpy.variants.v.file-groups]]\n"
                                 "globs = [\"src/${NATPY_TEST_HOT_DIR}/*.py\"]\noptimize = 3\n";
        const ProjectFile project = load_clean(dir, toml);
        NATPY_CHECK_EQ(join(resolve_ok(project, "v").child.file_groups[0].globs), norm(dir / "src/hot/*.py"));
        ResolveOptions lazy;
        lazy.interpolate = false;
        NATPY_CHECK_EQ(join(resolve_ok(project, "v", {}, lazy).child.file_groups[0].globs),
                       "src/${NATPY_TEST_HOT_DIR}/*.py");
        unset_env("NATPY_TEST_HOT_DIR");
    }

    // The command line's groups follow the recipe's, relative globs resolved against the working directory.
    {
        cli::ParsedArgs args;
        cli::FileGroup group;
        group.globs = {"src/cold/c.py"};
        group.optimize = "z";
        args.file_groups = {group};
        give(args, {"file_groups"});
        const ResolvedVariant resolved = resolve_ok(load_clean(dir, valid), "release", args);
        NATPY_REQUIRE(resolved.child.file_groups.size() == 3u);
        NATPY_CHECK_EQ(resolved.child.file_groups[2].optimize, "z");
        NATPY_CHECK(fs::path(resolved.child.file_groups[2].globs[0]).is_absolute());
        EXPECT_ROUND_TRIP(resolved.child);
    }

    // The errors, each at the line and column it is written at.
    const auto bad = [&](const std::string& groups) {
        return load(dir, head + "[tool.natpy.variants.v]\nlto = true\n" + groups);
    };
    const std::string table = "[[tool.natpy.variants.v.file-groups]]\n";
    {
        const std::string toml = head + "[tool.natpy.variants.v]\n" + table + "glob = [\"src/a.py\"]\noptimize = 3\n";
        const Loaded loaded = load(dir, toml);
        EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "glob = ",
                             "unknown key 'glob' in [[tool.natpy.variants.v.file-groups]] (did you mean 'globs'?)");
    }
    {
        const Loaded loaded = bad(table + "optimize = 3\n");
        EXPECT_ERROR(loaded.diagnostics, "a file group needs 'globs'");
    }
    {
        const Loaded loaded = bad(table + "globs = [\"src/a.py\"]\n");
        EXPECT_ERROR(loaded.diagnostics, "must set at least one of 'optimize', 'lto', 'flags' and 'override-flags'");
    }
    {
        const Loaded loaded = bad(table + "globs = []\noptimize = 3\n");
        EXPECT_ERROR(loaded.diagnostics, "'globs' must name at least one pattern");
    }
    {
        const Loaded loaded = bad(table + "globs = [\"\"]\noptimize = 3\n");
        EXPECT_ERROR(loaded.diagnostics, "'globs' entries must not be empty");
    }
    {
        const std::string toml = head + "[tool.natpy.variants.v]\n" + table + "globs = [\"a.py\"]\noptimize = 4\n";
        const Loaded loaded = load(dir, toml);
        EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "4\n", "'optimize' must be 0, 1, 2, 3");
    }
    {
        const Loaded loaded = bad(table + "globs = [\"a.py\"]\nlto = \"yes\"\n");
        EXPECT_ERROR(loaded.diagnostics, "'lto' must be true or false");
    }
    {
        const std::string toml = head + "[tool.natpy.variants.v]\n" + table +
                                 "globs = [\"a.py\"]\nflags = [\"-O3\", \"-fsanitize=address\"]\n";
        const Loaded loaded = load(dir, toml);
        EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "\"-fsanitize=address\"",
                             "'flags' cannot carry '-fsanitize=address'");
    }
    {
        const Loaded loaded = bad(table + "globs = [\"a.py\"]\noverride-flags = [\"-fsanitize=thread\"]\n");
        EXPECT_ERROR(loaded.diagnostics, "'override-flags' cannot carry '-fsanitize=thread'");
    }
    {
        const Loaded loaded = bad("file-groups = [\"a.py\"]\n");
        EXPECT_ERROR(loaded.diagnostics, "'file-groups' entries must be tables");
    }
    {
        const Loaded loaded = bad("file-groups = 3\n");
        EXPECT_ERROR(loaded.diagnostics, "'file-groups' must be an array of tables");
    }
    {
        // A group lives in a variant: the base recipe has none to give.
        const Loaded loaded = load(dir, head + "[[tool.natpy.file-groups]]\nglobs = [\"a.py\"]\noptimize = 3\n");
        EXPECT_ERROR(loaded.diagnostics, "'file-groups' is only valid in a [tool.natpy.variants.<name>] table");
    }
    {
        // A flag that only reads -fsanitize once its variable is expanded is refused after the expansion.
        set_env("NATPY_TEST_SAN", "-fsanitize=address");
        const ProjectFile project =
            load_clean(dir, head + "[tool.natpy.variants.v]\nlto = true\n" + table +
                                "globs = [\"src/hot/a.py\"]\nflags = [\"${NATPY_TEST_SAN}\"]\n");
        const Resolved resolved = resolve(project, "v");
        NATPY_CHECK(!resolved.variant.has_value());
        EXPECT_ERROR(resolved.diagnostics, "'flags' cannot carry '-fsanitize=address'");
        unset_env("NATPY_TEST_SAN");
    }
    // Resolution: a pattern that selects no source file, and LTO a group cannot ask for.
    {
        const std::string toml = head + "[tool.natpy.variants.v]\nlto = true\n" + table +
                                 "globs = [\"src/hot/*.py\", \"src/missing/*.py\"]\noptimize = 3\n";
        const Resolved resolved = resolve(load_clean(dir, toml), "v");
        NATPY_CHECK(!resolved.variant.has_value());
        EXPECT_ERROR_AT_TEXT(resolved.diagnostics, toml, "\"src/missing/*.py\"",
                             "file group pattern 'src/missing/*.py' matches no .py, .c");
    }
    {
        const Resolved resolved = resolve(load_clean(dir, head + "[tool.natpy.variants.v]\n" + table +
                                                              "globs = [\"native/notes.txt\"]\noptimize = 3\n"),
                                          "v");
        NATPY_CHECK(!resolved.variant.has_value());  // a file, but not a source file
        EXPECT_ERROR(resolved.diagnostics, "matches no .py");
    }
    {
        const std::string toml = head + "[tool.natpy.variants.v]\n" + table +
                                 "globs = [\"src/hot/*.py\"]\nlto = true\n";
        const Resolved resolved = resolve(load_clean(dir, toml), "v");
        NATPY_CHECK(!resolved.variant.has_value());
        EXPECT_ERROR_AT_TEXT(resolved.diagnostics, toml, "true\n", "a file group cannot set lto = true");
        // `-flto` on the command line makes the build LTO, so the same group is valid.
        cli::ParsedArgs args;
        args.flto = true;
        give(args, {"flto"});
        NATPY_CHECK(resolve(load_clean(dir, toml), "v", args).variant.has_value());
        // lto = false in a build that is not LTO is harmless.
        NATPY_CHECK(resolve(load_clean(dir, head + "[tool.natpy.variants.v]\n" + table +
                                                "globs = [\"src/hot/*.py\"]\nlto = false\n"),
                            "v")
                        .variant.has_value());
    }

    // `section-gc = false` lowers to --no-section-gc; the command line's switch wins over a recipe that left it on.
    {
        const ProjectFile off = load_clean(dir, head + "section-gc = false\n");
        const ResolvedVariant lowered = resolve_ok(off, "");
        NATPY_CHECK(lowered.child.no_section_gc && given(lowered.child, "no_section_gc"));
        EXPECT_ROUND_TRIP(lowered.child);
        const ResolvedVariant on = resolve_ok(load_clean(dir, head + "section-gc = true\n"), "");
        NATPY_CHECK(!on.child.no_section_gc && !given(on.child, "no_section_gc"));
        cli::ParsedArgs args;
        args.no_section_gc = true;
        give(args, {"no_section_gc"});
        NATPY_CHECK(resolve_ok(load_clean(dir, head), "", args).child.no_section_gc);
        NATPY_CHECK(!given(resolve_ok(load_clean(dir, head), "").child, "no_section_gc"));
    }
}

void test_paths_and_inputs() {
    const fs::path dir = new_project("paths");
    fs::create_directories(dir / "lib");
    fs::create_directories(dir / "tools");
    write_file(dir / "tools" / "check.py", "x = 1\n");
    const fs::path absolute_input = g_root / "somewhere" / "liby.a";
    const std::string toml = kProjectTable +
                             "[tool.natpy]\nmain = \"app.main\"\ntarget = \"t\"\n"
                             "source-paths = [\"src\", \"lib/../lib\", \"./\"]\n"
                             "inputs = [\"src\", \"app.main\", \"tools/check.py\", \"lib\"]\n"
                             "libs = [\"deps/a.natpylib\"]\n"
                             "link-inputs = [\"vendor/libx.a\", \"" + absolute_input.generic_string() + "\"]\n"
                             "lib-search = [\".venv/lib/natpy/bundles/t\"]\n"
                             "cxx = \"clang++\"\n"
                             "cc = \"tools/cc\"\n"
                             "ar = \"./llvm-ar\"\n"
                             "output = \"out/app\"\n"
                             "out-dir = \"build/x\"\n"
                             "wheel-dir = \"wheels\"\n"
                             "venv = \".venv\"\n"
                             "env-script = [\"tools/setup.bat\", \"x64\"]\n"
                             "extra-args = [\"--some-flag\", \"value with space\"]\n";
    const ProjectFile project = load_clean(dir, toml);
    const ResolvedVariant variant = resolve_ok(project, "");
    NATPY_CHECK_EQ(join(variant.child.source_paths), norm(dir / "src") + "|" + norm(dir / "lib") + "|" + norm(dir));
    NATPY_CHECK_EQ(join(variant.child.inputs),
                   norm(dir / "src") + "|app.main|" + norm(dir / "tools" / "check.py") + "|" + norm(dir / "lib"));
    NATPY_CHECK_EQ(join(variant.child.lib_paths), norm(dir / "deps" / "a.natpylib"));
    NATPY_CHECK_EQ(join(variant.child.link_inputs), norm(dir / "vendor" / "libx.a") + "|" + norm(absolute_input));
    NATPY_CHECK_EQ(join(variant.child.lib_search), norm(dir / ".venv" / "lib" / "natpy" / "bundles" / "t"));
    NATPY_CHECK_EQ(variant.child.cxx, "clang++");                         // a bare name: found on PATH
    NATPY_CHECK_EQ(variant.child.cc, norm(dir / "tools" / "cc"));         // with a separator: against the root
    NATPY_CHECK_EQ(variant.child.ar, norm(dir / "llvm-ar"));
    NATPY_CHECK_EQ(variant.output, norm(dir / "out" / "app"));
    NATPY_CHECK_EQ(variant.output_rel, "out/app");
    NATPY_CHECK_EQ(variant.out_dir, norm(dir / "build" / "x"));
    NATPY_CHECK_EQ(variant.build_dir, norm(dir / "build" / "x" / "default"));
    NATPY_CHECK_EQ(variant.wheel_dir, norm(dir / "wheels"));
    NATPY_CHECK_EQ(variant.venv, norm(dir / ".venv"));
    NATPY_REQUIRE(variant.env_script.size() == 2);
    NATPY_CHECK_EQ(variant.env_script[0], norm(dir / "tools" / "setup.bat"));
    NATPY_CHECK_EQ(variant.env_script[1], "x64");
    NATPY_CHECK_EQ(join(variant.extra_args, "|"), "--some-flag|value with space");

    // A bare script name is looked up beside the project first, otherwise left for PATH.
    write_file(dir / "here.bat", "@echo off\n");
    const std::string scripts = kProjectTable + "[tool.natpy]\nmain = \"app.main\"\ntarget = \"t\"\n"
                                                "env-script = [\"here.bat\"]\n";
    NATPY_CHECK_EQ(resolve_ok(load_clean(dir, scripts), "").env_script[0], norm(dir / "here.bat"));
    const std::string path_script = kProjectTable + "[tool.natpy]\nmain = \"app.main\"\ntarget = \"t\"\n"
                                                    "env-script = [\"vcvars64.bat\"]\nvcvars = \"x64\"\n";
    const ResolvedVariant on_path = resolve_ok(load_clean(dir, path_script), "");
    NATPY_CHECK_EQ(on_path.env_script[0], "vcvars64.bat");
    NATPY_CHECK_EQ(on_path.vcvars, "x64");
    // The script and its arguments take variables; listing keeps them as written.
    const std::string var_script = kProjectTable +
                                   "[tool.natpy]\nmain = \"app.main\"\ntarget = \"t\"\n"
                                   "env-script = [\"${NATPY_TEST_SETUP}/setup.bat\", \"${NATPY_TEST_ARCH:-x64}\"]\n"
                                   "vcvars = \"${NATPY_TEST_ARCH:-x64}\"\n";
    set_env("NATPY_TEST_SETUP", (dir / "sdk").string().c_str());
    unset_env("NATPY_TEST_ARCH");
    const ResolvedVariant scripted = resolve_ok(load_clean(dir, var_script), "");
    NATPY_REQUIRE(scripted.env_script.size() == 2);
    NATPY_CHECK_EQ(scripted.env_script[0], norm(dir / "sdk" / "setup.bat"));
    NATPY_CHECK_EQ(scripted.env_script[1], "x64");
    NATPY_CHECK_EQ(scripted.vcvars, "x64");
    unset_env("NATPY_TEST_SETUP");
    ResolveOptions verbatim;
    verbatim.interpolate = false;
    const ResolvedVariant listed_script = resolve_ok(load_clean(dir, var_script), "", cli::ParsedArgs{}, verbatim);
    NATPY_REQUIRE(listed_script.env_script.size() == 2);
    NATPY_CHECK_EQ(listed_script.env_script[0], "${NATPY_TEST_SETUP}/setup.bat");
    NATPY_CHECK_EQ(listed_script.env_script[1], "${NATPY_TEST_ARCH:-x64}");
    NATPY_CHECK_EQ(listed_script.vcvars, "${NATPY_TEST_ARCH:-x64}");

    // The project-level directories take variables like any other string.
    unset_env("NATPY_TEST_OUT_ROOT");
    const std::string dirs = kProjectTable +
                             "[tool.natpy]\nmain = \"app.main\"\ntarget = \"t\"\n"
                             "out-dir = \"${NATPY_TEST_OUT_ROOT:-build}/x\"\n"
                             "wheel-dir = \"${NATPY_TEST_OUT_ROOT:-dist}/w\"\n"
                             "venv = \"${NATPY_TEST_OUT_ROOT:-envs}/py\"\n";
    const ProjectFile with_dirs = load_clean(dir, dirs);
    ResolvedVariant expanded = resolve_ok(with_dirs, "");
    NATPY_CHECK_EQ(expanded.out_dir, norm(dir / "build" / "x"));
    NATPY_CHECK_EQ(expanded.wheel_dir, norm(dir / "dist" / "w"));
    NATPY_CHECK_EQ(expanded.venv, norm(dir / "envs" / "py"));
    set_env("NATPY_TEST_OUT_ROOT", (dir / "elsewhere").string().c_str());
    expanded = resolve_ok(with_dirs, "");
    NATPY_CHECK_EQ(expanded.out_dir, norm(dir / "elsewhere" / "x"));
    NATPY_CHECK_EQ(expanded.wheel_dir, norm(dir / "elsewhere" / "w"));
    NATPY_CHECK_EQ(expanded.venv, norm(dir / "elsewhere" / "py"));
    unset_env("NATPY_TEST_OUT_ROOT");

    // A missing source path, a missing input and a nonsense one are reported where they are written.
    const std::string bad = kProjectTable +
                            "[tool.natpy]\nmain = \"app.main\"\ntarget = \"t\"\n"
                            "source-paths = [\"src\", \"nowhere\"]\n"
                            "inputs = [\"missing/dir\", \"gone.py\", \"not a name!\"]\n";
    const Resolved resolved = resolve(load_clean(dir, bad), "");
    NATPY_CHECK(!resolved.variant.has_value());
    EXPECT_ERROR_AT_TEXT(resolved.diagnostics, bad, "\"nowhere\"", "source path 'nowhere' is not a directory");
    EXPECT_ERROR_AT_TEXT(resolved.diagnostics, bad, "\"missing/dir\"", "input 'missing/dir' does not exist");
    EXPECT_ERROR_AT_TEXT(resolved.diagnostics, bad, "\"gone.py\"", "input 'gone.py' does not exist");
    EXPECT_ERROR_AT_TEXT(resolved.diagnostics, bad, "\"not a name!\"",
                         "neither an existing path nor a dotted module name");
    // The default source path `src` has to exist too.
    fs::remove_all(dir / "src");
    const Resolved no_src =
        resolve(load_clean(dir, kProjectTable + "[tool.natpy]\nmain = \"app.main\"\ntarget = \"t\"\n"), "");
    NATPY_CHECK(!no_src.variant.has_value());
    EXPECT_ERROR(no_src.diagnostics, "source path 'src' is not a directory");
    // ...but listing touches no file system.
    ResolveOptions listing;
    listing.interpolate = false;
    NATPY_CHECK_EQ(
        errors_of(resolve(load_clean(dir, kProjectTable + "[tool.natpy]\nmain = \"app.main\"\ntarget = \"t\"\n"), "",
                          cli::ParsedArgs{}, listing)
                      .diagnostics),
        "");
}

void test_backends_and_defaults() {
    const fs::path dir = new_project("backends");
    const std::string toml = kProjectTable +
                             "[tool.natpy]\ntarget = \"windows-x86_64-gnu\"\n"
                             "[tool.natpy.variants.lib]\n"
                             "[tool.natpy.variants.lib-gc]\nbackends = [\"gc\"]\n"
                             "[tool.natpy.variants.app]\nmain = \"app.main\"\n"
                             "[tool.natpy.variants.app-nogc]\nmain = \"app.main\"\nbackends = [\"no_gc\"]\n"
                             "[tool.natpy.variants.app-both]\nmain = \"app.main\"\nbackends = [\"gc\", \"no_gc\"]\n"
                             "[tool.natpy.variants.static-lib]\nmain = \"app.main\"\nemit = \"static\"\n"
                             "[tool.natpy.variants.shared-lib]\nemit = \"shared\"\n";
    const ProjectFile project = load_clean(dir, toml);

    // Without `main` the emit defaults to a library, which builds both memory-model backends.
    const ResolvedVariant lib = resolve_ok(project, "lib");
    NATPY_CHECK_EQ(lib.emit, "library");
    NATPY_CHECK_EQ(join(lib.backends), "gc|no_gc");
    NATPY_CHECK_EQ(lib.child.emit, "library");
    NATPY_CHECK_EQ(lib.child.lib_name, "demo");
    NATPY_CHECK_EQ(lib.child.lib_version, "1.0");
    NATPY_CHECK_EQ(lib.child.lib_distribution, "demo");
    NATPY_CHECK_EQ(lib.version, "1.0");
    NATPY_CHECK_EQ(lib.payload_dist, "demo-windows-x86-64-gnu-o0");
    NATPY_CHECK_EQ(lib.payload_wheel, "demo_windows_x86_64_gnu_o0-1.0-py3-none-any.whl");
    NATPY_CHECK_EQ(lib.output, lib.build_dir);
    NATPY_CHECK_EQ(lib.output_rel, "build/natpy/lib");
    NATPY_CHECK(given(lib.child, "lib_name") && given(lib.child, "lib_version") &&
                given(lib.child, "lib_distribution"));
    EXPECT_ROUND_TRIP(lib.child);
    NATPY_CHECK_EQ(join(resolve_ok(project, "lib-gc").backends), "gc");

    // With `main` it is a binary with one backend (gc unless chosen), written to <out-dir>/<variant>/<name>; a
    // Windows target's executable carries .exe.
    const ResolvedVariant app = resolve_ok(project, "app");
    NATPY_CHECK_EQ(app.emit, "binary");
    NATPY_CHECK_EQ(join(app.backends), "gc");
    NATPY_CHECK_EQ(app.output_rel, "build/natpy/app/demo.exe");
    NATPY_CHECK(app.payload_dist.empty() && app.payload_wheel.empty());
    NATPY_CHECK(app.child.lib_name.empty());
    NATPY_CHECK_EQ(join(resolve_ok(project, "app-nogc").backends), "no_gc");
    const Resolved both = resolve(project, "app-both");
    NATPY_CHECK(!both.variant.has_value());
    EXPECT_ERROR_AT_TEXT(both.diagnostics, toml, "[\"gc\", \"no_gc\"]", "variant 'app-both' builds one binary");

    // static and shared libraries are built once, like a binary, and are named as libraries.
    const ResolvedVariant archive = resolve_ok(project, "static-lib");
    NATPY_CHECK_EQ(archive.emit, "static");
    NATPY_CHECK_EQ(join(archive.backends), "gc");
    NATPY_CHECK_EQ(archive.output_rel, "build/natpy/static-lib/libdemo.a");
    NATPY_CHECK(archive.payload_dist.empty());
    const ResolvedVariant shared = resolve_ok(project, "shared-lib");
    NATPY_CHECK_EQ(shared.emit, "shared");
    NATPY_CHECK(shared.child.main_module.empty());

    // A binary is named after the bundle name -- `lib-name`, else the project name normalized with underscores -- not
    // after the distribution; a Windows target adds .exe.
    const std::string dotted_head =
        "[project]\nname = \"My-App.Core\"\nversion = \"1\"\n[tool.natpy]\nmain = \"app.main\"\n";
    const ResolvedVariant dotted = resolve_ok(load_clean(dir, dotted_head + "target = \"windows-x86_64-gnu\"\n"), "");
    NATPY_CHECK_EQ(dotted.dist, "my-app-core");
    NATPY_CHECK_EQ(dotted.output_rel, "build/natpy/default/my_app_core.exe");
    NATPY_CHECK_EQ(resolve_ok(load_clean(dir, dotted_head + "target = \"ps5\"\n"), "").output_rel,
                   "build/natpy/default/my_app_core");
    NATPY_CHECK_EQ(resolve_ok(load_clean(dir, dotted_head + "target = \"xbox-series\"\n"), "").output_rel,
                   "build/natpy/default/my_app_core.exe");
    NATPY_CHECK_EQ(resolve_ok(load_clean(dir, dotted_head + "target = \"ps5\"\nlib-name = \"game\"\n"), "").output_rel,
                   "build/natpy/default/game");

    // --no-gc picks the no_gc backend whatever the recipe says, for libraries and binaries alike.
    cli::ParsedArgs no_gc;
    no_gc.no_gc = true;
    give(no_gc, {"no_gc"});
    NATPY_CHECK_EQ(join(resolve_ok(project, "lib", no_gc).backends), "no_gc");
    NATPY_CHECK_EQ(join(resolve_ok(project, "app", no_gc).backends), "no_gc");
    NATPY_CHECK_EQ(join(resolve_ok(project, "lib-gc", no_gc).backends), "no_gc");
    cli::ParsedArgs not_given;
    not_given.no_gc = true;  // present but never given: ignored
    NATPY_CHECK_EQ(join(resolve_ok(project, "lib", not_given).backends), "gc|no_gc");

    // A binary needs an entry module; the library name must be an identifier.
    const std::string no_main = kProjectTable + "[tool.natpy]\ntarget = \"t\"\nemit = \"binary\"\n";
    EXPECT_ERROR(resolve(load_clean(dir, no_main), "").diagnostics, "the project is a binary but has no 'main'");
    cli::ParsedArgs entry;
    entry.main_module = "cli.entry";
    give(entry, {"main_module"});
    NATPY_CHECK_EQ(resolve_ok(load_clean(dir, no_main), "", entry).child.main_module, "cli.entry");
    const std::string odd_name = "[project]\nname = \"2fast\"\nversion = \"1\"\n[tool.natpy]\ntarget = \"t\"\n";
    EXPECT_ERROR(resolve(load_clean(dir, odd_name), "").diagnostics,
                 "the library name '2fast' is not an identifier; set 'lib-name' in [tool.natpy]");
    const ResolvedVariant renamed = resolve_ok(
        load_clean(
            dir, "[project]\nname = \"2fast\"\nversion = \"1\"\n[tool.natpy]\ntarget = \"t\"\nlib-name = \"fast2\"\n"),
        "");
    NATPY_CHECK_EQ(renamed.lib_name, "fast2");
    NATPY_CHECK_EQ(renamed.child.lib_name, "fast2");
    NATPY_CHECK_EQ(renamed.dist, "2fast");  // the distribution keeps the project's name
    cli::ParsedArgs named;
    named.lib_name = "from_cli";
    named.lib_distribution = "cli-dist";
    give(named, {"lib_name", "lib_distribution"});
    const ResolvedVariant cli_named = resolve_ok(project, "lib", named);
    NATPY_CHECK_EQ(cli_named.lib_name, "from_cli");
    NATPY_CHECK_EQ(cli_named.child.lib_name, "from_cli");
    NATPY_CHECK_EQ(cli_named.child.lib_distribution, "cli-dist");

    // publish and ci-label: the variant's own value wins, else the chain's, else the default.
    const std::string flags = kProjectTable +
                              "[tool.natpy]\ntarget = \"t\"\n[tool.natpy.ci]\ndefault-label = \"any\"\n"
                              "[tool.natpy.variants.top]\nci-label = \"gpu\"\npublish = false\n"
                              "[tool.natpy.variants.inherited]\ninherits = \"top\"\n"
                              "[tool.natpy.variants.reset]\ninherits = \"top\"\npublish = true\nci-label = \"cpu\"\n"
                              "[tool.natpy.variants.plain]\n";
    const ProjectFile flagged = load_clean(dir, flags);
    NATPY_CHECK(!resolve_ok(flagged, "top").publish);
    NATPY_CHECK(!resolve_ok(flagged, "inherited").publish);
    NATPY_CHECK_EQ(resolve_ok(flagged, "inherited").ci_label, "gpu");
    NATPY_CHECK(resolve_ok(flagged, "reset").publish);
    NATPY_CHECK_EQ(resolve_ok(flagged, "reset").ci_label, "cpu");
    NATPY_CHECK(resolve_ok(flagged, "plain").publish);
    NATPY_CHECK_EQ(resolve_ok(flagged, "plain").ci_label, "any");
    NATPY_CHECK(resolve_ok(load_clean(dir, kProjectTable + "[tool.natpy]\ntarget = \"t\"\n"), "").ci_label.empty());
}

void test_versions() {
    const fs::path dir = new_project("versions");
    const std::string tail = "[tool.natpy]\ntarget = \"t\"\n";
    const std::string dynamic_head = "[project]\nname = \"ver\"\ndynamic = [\"version\"]\n";

    // version-source = "compiler": natpy's own PEP 440 version, local segment and all.
    const std::string compiler = dynamic_head + tail + "version-source = \"compiler\"\n";
    const ProjectFile from_compiler = load_clean(dir, compiler);
    ResolveOptions options;
    options.compiler_version = "0.9.0";
    const ResolvedVariant built = resolve_ok(from_compiler, "", cli::ParsedArgs{}, options);
    NATPY_CHECK_EQ(built.version, "0.9.0");
    NATPY_CHECK_EQ(built.child.lib_version, "0.9.0");
    NATPY_CHECK_EQ(built.payload_wheel, "ver_t_o0-0.9.0-py3-none-any.whl");
    options.compiler_version = "V1.1.post88+GEB61997";
    NATPY_CHECK_EQ(resolve_ok(from_compiler, "", cli::ParsedArgs{}, options).version, "1.1.post88+geb61997");
    options.compiler_version = "not a version";
    const Resolved invalid = resolve(from_compiler, "", cli::ParsedArgs{}, options);
    NATPY_CHECK(!invalid.variant.has_value());
    EXPECT_ERROR_AT_TEXT(invalid.diagnostics, compiler, "\"compiler\"",
                         "natpy's own version 'not a version' is not a PEP 440 version");
    const Resolved unknown = resolve(from_compiler, "");
    EXPECT_ERROR(unknown.diagnostics, "version-source = \"compiler\" needs natpy's own version, which is unknown");
    // --lib-version beats every source.
    cli::ParsedArgs explicit_version;
    explicit_version.lib_version = "2.0-rc1";
    give(explicit_version, {"lib_version"});
    NATPY_CHECK_EQ(resolve_ok(from_compiler, "", explicit_version, options).version, "2.0rc1");
    // The error is reported once, not once per variant.
    const ProjectFile many = load_clean(dir, dynamic_head + tail +
                                                 "version-source = \"compiler\"\n"
                                                 "[tool.natpy.variants.a]\n[tool.natpy.variants.b]\noptimize = 3\n");
    diag::DiagnosticSink sink;
    NATPY_CHECK(!resolve_all_variants(many, cli::ParsedArgs{}, ResolveOptions{false, ""}, sink).has_value());
    NATPY_CHECK_EQ(sink.size(), 1u);

    // A dynamic version with the default source needs --lib-version; so does a missing one.
    const ProjectFile dynamic = load_clean(dir, dynamic_head + tail);
    const Resolved without = resolve(dynamic, "");
    EXPECT_ERROR(without.diagnostics, "the version of the library is dynamic: pass --lib-version");
    NATPY_CHECK_EQ(resolve_ok(dynamic, "", explicit_version).version, "2.0rc1");
    cli::ParsedArgs bad_explicit;
    bad_explicit.lib_version = "two";
    give(bad_explicit, {"lib_version"});
    EXPECT_ERROR(resolve(dynamic, "", bad_explicit).diagnostics, "--lib-version 'two' is not a PEP 440 version");
    const ProjectFile missing = load_clean(dir, "[project]\nname = \"ver\"\n" + tail);
    EXPECT_ERROR(resolve(missing, "").diagnostics, "a library needs a version: set 'version' in [project]");
    // ...but an application does not need one.
    const ProjectFile app = load_clean(dir, dynamic_head + tail + "main = \"app.main\"\n");
    const ResolvedVariant app_variant = resolve_ok(app, "");
    NATPY_CHECK(app_variant.version.empty());
    NATPY_CHECK(app_variant.child.lib_version == "0.0.0");  // untouched default
    NATPY_CHECK(!given(app_variant.child, "lib_version"));

    // A type check or a C++-only run makes no bundle, so a library without a version can still be checked.
    cli::ParsedArgs check_only;
    check_only.check = true;
    give(check_only, {"check"});
    const ResolvedVariant checked = resolve_ok(dynamic, "", check_only);
    NATPY_CHECK(checked.version.empty());
    NATPY_CHECK(checked.child.check);
    NATPY_CHECK(!given(checked.child, "lib_version"));
    NATPY_CHECK_EQ(checked.child.lib_name, "ver");
    cli::ParsedArgs cpp_only;
    cpp_only.compile_only = true;
    cpp_only.emit = "cpp";
    give(cpp_only, {"compile_only", "emit"});
    NATPY_CHECK(resolve_ok(dynamic, "", cpp_only).version.empty());

    // version-source = "git" and --lib-version git: the hook's answer, asked about the project root, once per run.
    const std::string git_toml = dynamic_head + tail + "version-source = \"git\"\n";
    const ProjectFile git_project = load_clean(dir, git_toml);
    int asked = 0;
    std::string asked_dir;
    std::string hook_version = "1.1.post3+gabc1234";
    std::string hook_error;
    std::string hook_warning;
    ResolveOptions git_options;
    git_options.git_describe = [&](const std::string& where, std::string& error,
                                   std::string& warning) -> std::optional<std::string> {
        ++asked;
        asked_dir = where;
        warning = hook_warning;
        if (!hook_error.empty()) {
            error = hook_error;
            return std::nullopt;
        }
        return hook_version;
    };
    const ResolvedVariant from_git = resolve_ok(git_project, "", cli::ParsedArgs{}, git_options);
    NATPY_CHECK_EQ(from_git.version, "1.1.post3+gabc1234");
    NATPY_CHECK_EQ(from_git.child.lib_version, "1.1.post3+gabc1234");
    NATPY_CHECK_EQ(asked, 1);
    NATPY_CHECK_EQ(norm(fs::path(asked_dir)), norm(dir));
    cli::ParsedArgs lib_version_git;
    lib_version_git.lib_version = "git";
    give(lib_version_git, {"lib_version"});
    hook_version = "2.0";
    NATPY_CHECK_EQ(resolve_ok(dynamic, "", lib_version_git, git_options).child.lib_version,
                   "2.0");  // "git" is never forwarded to the child
    NATPY_CHECK_EQ(resolve_ok(git_project, "", lib_version_git, git_options).version, "2.0");
    // An explicit version beats version-source = "git" without asking git.
    asked = 0;
    NATPY_CHECK_EQ(resolve_ok(git_project, "", explicit_version, git_options).version, "2.0rc1");
    NATPY_CHECK_EQ(asked, 0);
    // One question for the whole listing, however many variants there are.
    asked = 0;
    const ProjectFile git_many = load_clean(dir, dynamic_head + tail +
                                                     "version-source = \"git\"\n"
                                                     "[tool.natpy.variants.a]\n[tool.natpy.variants.b]\noptimize = 3\n");
    diag::DiagnosticSink many_sink;
    NATPY_CHECK(resolve_all_variants(git_many, cli::ParsedArgs{}, git_options, many_sink).has_value());
    NATPY_CHECK_EQ(asked, 1);
    // Failure: reported at the key's value (or without a position for the option), once.
    hook_error = "`--lib-version git` needs git on PATH";
    const Resolved git_failed = resolve(git_project, "", cli::ParsedArgs{}, git_options);
    NATPY_CHECK(!git_failed.variant.has_value());
    EXPECT_ERROR_AT_TEXT(git_failed.diagnostics, git_toml, "\"git\"", "`--lib-version git` needs git on PATH");
    diag::DiagnosticSink git_sink;
    NATPY_CHECK(!resolve_all_variants(git_many, cli::ParsedArgs{}, git_options, git_sink).has_value());
    NATPY_CHECK_EQ(git_sink.size(), 1u);
    EXPECT_ERROR(resolve(git_project, "", lib_version_git, git_options).diagnostics, "needs git on PATH");
    hook_error.clear();
    // A hook that cannot be reached, a tag that is no version, a warning that still yields a version.
    EXPECT_ERROR(resolve(git_project, "").diagnostics, "no git hook is available");
    hook_version = "not a version";
    EXPECT_ERROR_AT_TEXT(resolve(git_project, "", cli::ParsedArgs{}, git_options).diagnostics, git_toml, "\"git\"",
                         "version-source = \"git\" 'not a version' is not a PEP 440 version");
    hook_version = "0+gabc1234";
    hook_warning = "no tag is reachable from the current commit";
    const Resolved untagged = resolve(git_project, "", cli::ParsedArgs{}, git_options);
    NATPY_REQUIRE(untagged.variant.has_value());
    NATPY_CHECK_EQ(untagged.variant->version, "0+gabc1234");
    EXPECT_WARNING_AT(untagged.diagnostics, position_of(git_toml, "\"git\"").first,
                      position_of(git_toml, "\"git\"").second, "no tag is reachable");
    hook_warning.clear();

    // --require-tag gates the version of any source, for a library that produces a bundle.
    ResolveOptions gated = git_options;
    gated.require_tag = "v1.1";
    hook_version = "1.1";
    NATPY_CHECK_EQ(resolve_ok(git_project, "", cli::ParsedArgs{}, gated).version, "1.1");
    hook_version = "1.1.post88+geb61997.dirty";
    const Resolved behind = resolve(git_project, "", cli::ParsedArgs{}, gated);
    NATPY_CHECK(!behind.variant.has_value());
    EXPECT_ERROR(behind.diagnostics,
                 "--require-tag: version '1.1.post88+geb61997.dirty' is not the release 'v1.1': 88 commits past the "
                 "tag, dirty working tree");
    hook_version = "0+gabc1234";
    EXPECT_ERROR(resolve(git_project, "", cli::ParsedArgs{}, gated).diagnostics, "no tag is reachable");
    const ProjectFile static_one = load_clean(dir, "[project]\nname = \"ver\"\nversion = \"1.1.0\"\n" + tail);
    NATPY_CHECK_EQ(resolve_ok(static_one, "", cli::ParsedArgs{}, gated).version, "1.1.0");
    gated.require_tag = "v1.2";
    EXPECT_ERROR(resolve(static_one, "", cli::ParsedArgs{}, gated).diagnostics,
                 "--require-tag: version '1.1.0' is not the release 'v1.2': it is a different version");
    ResolveOptions other_tag = gated;
    other_tag.require_tag = "v2.0";
    EXPECT_ERROR(resolve(static_one, "", explicit_version, other_tag).diagnostics,
                 "version '2.0rc1' is not the release 'v2.0'");
    // A tag that is not a release is refused whatever the version is.
    gated.require_tag = "v1.1-3-gabc1234";
    EXPECT_ERROR(resolve(static_one, "", cli::ParsedArgs{}, gated).diagnostics, "is not a release");
    // Nothing is gated where there is no version to publish: an application, or a check of the library.
    gated.require_tag = "v9.9";
    NATPY_CHECK(resolve_ok(app, "", cli::ParsedArgs{}, gated).version.empty());
    NATPY_CHECK(resolve_ok(dynamic, "", check_only, gated).version.empty());
    // The error is reported once for the whole listing.
    diag::DiagnosticSink gated_sink;
    NATPY_CHECK(!resolve_all_variants(static_one, cli::ParsedArgs{}, gated, gated_sink).has_value());
    NATPY_CHECK_EQ(gated_sink.size(), 1u);

    // The git source needs a dynamic version, like the compiler's, and is a base-only key.
    const std::string git_static =
        "[project]\nname = \"ver\"\nversion = \"1.0\"\n" + tail + "version-source = \"git\"\n";
    const Loaded git_static_loaded = load(dir, git_static);
    NATPY_CHECK(!git_static_loaded.project.has_value());
    EXPECT_ERROR_AT_TEXT(git_static_loaded.diagnostics, git_static, "\"git\"",
                         "version-source = \"git\" needs dynamic = [\"version\"]");
    const std::string git_in_variant = dynamic_head + tail + "[tool.natpy.variants.a]\nversion-source = \"git\"\n";
    EXPECT_ERROR_AT_TEXT(load(dir, git_in_variant).diagnostics, git_in_variant, "version-source",
                         "'version-source' is only valid in [tool.natpy], not in a variant");
    const std::string git_unknown = dynamic_head + tail + "version-source = \"svn\"\n";
    EXPECT_ERROR_AT_TEXT(load(dir, git_unknown).diagnostics, git_unknown, "\"svn\"",
                         "'version-source' must be 'project', 'compiler' or 'git', found 'svn'");
    // The dynamic-version message names every way out.
    EXPECT_ERROR(without.diagnostics, "or set version-source = \"compiler\" or \"git\"");

    // The static version is canonicalized.
    const ProjectFile canonical = load_clean(dir, "[project]\nname = \"ver\"\nversion = \"V1.0-RC1\"\n" + tail);
    NATPY_CHECK_EQ(resolve_ok(canonical, "").version, "1.0rc1");
    NATPY_CHECK_EQ(resolve_ok(canonical, "").child.lib_version, "1.0rc1");

    // version-source = "compiler" needs a dynamic version; a published version cannot carry a local segment.
    const std::string not_dynamic =
        "[project]\nname = \"ver\"\nversion = \"1.0\"\n" + tail + "version-source = \"compiler\"\n";
    const Loaded not_dynamic_loaded = load(dir, not_dynamic);
    NATPY_CHECK(!not_dynamic_loaded.project.has_value());
    EXPECT_ERROR_AT_TEXT(not_dynamic_loaded.diagnostics, not_dynamic, "\"compiler\"", "needs dynamic = [\"version\"]");
    const std::string local = "[project]\nname = \"ver\"\nversion = \"1.0+local\"\n" + tail;
    const Loaded local_loaded = load(dir, local);
    NATPY_CHECK(!local_loaded.project.has_value());
    EXPECT_ERROR_AT_TEXT(local_loaded.diagnostics, local, "\"1.0+local\"", "has a local segment");
    // Nothing is published when every library variant opts out, or when the project is an application.
    load_clean(dir, local + "[tool.natpy.variants.dev]\npublish = false\n");
    load_clean(dir, local + "main = \"app.main\"\n");
}

void test_uv_sync_args() {
    const fs::path dir = new_project("uv");
    const std::string toml = "[project]\nname = \"uv-test\"\nversion = \"1.0\"\n"
                             "[project.optional-dependencies]\n"
                             "Windows_X86_64_msvc = [\"x\"]\nps5 = [\"y\"]\n"
                             "[tool.natpy]\nmain = \"app.main\"\n"
                             "[tool.natpy.variants.a]\ntarget = \"windows-x86_64-msvc\"\n"
                             "[tool.natpy.variants.b]\ntarget = \"ps5\"\n"
                             "[tool.natpy.variants.c]\ntarget = \"unlisted\"\n"
                             "[tool.natpy.variants.d]\ntarget = \"PS5\"\nemit = \"library\"\n";
    const ProjectFile project = load_clean(dir, toml);
    // The normalized extra, only when [project.optional-dependencies] has it -- libraries and applications alike.
    NATPY_CHECK_EQ(join(resolve_ok(project, "a").uv_sync_args), "--extra|windows-x86-64-msvc");
    NATPY_CHECK_EQ(join(resolve_ok(project, "b").uv_sync_args), "--extra|ps5");
    NATPY_CHECK(resolve_ok(project, "c").uv_sync_args.empty());
    NATPY_CHECK_EQ(join(resolve_ok(project, "d").uv_sync_args), "--extra|ps5");
    NATPY_CHECK_EQ(resolve_ok(project, "d").extra, "ps5");
}

void test_venv_outside_inputs() {
    const fs::path dir = new_project("venv_check");
    unset_env("UV_PROJECT_ENVIRONMENT");
    unset_env("VIRTUAL_ENV");
    const std::string head = kProjectTable + "[tool.natpy]\nmain = \"app.main\"\ntarget = \"t\"\n";

    // inputs = ["src"]: a .venv beside it is not compiled.
    fs::create_directories(dir / ".venv" / "Lib");
    resolve_ok(load_clean(dir, head), "");

    // inputs = ["."] would walk it.
    const std::string whole = head + "source-paths = [\"src\"]\ninputs = [\".\"]\n";
    const Resolved walked = resolve(load_clean(dir, whole), "");
    NATPY_CHECK(!walked.variant.has_value());
    EXPECT_ERROR(walked.diagnostics, "the virtual environment '" + norm(dir / ".venv") +
                                         "' is inside the input directory '" + norm(dir) + "'");
    // Without the directory on disk there is nothing to walk yet...
    fs::remove_all(dir / ".venv");
    resolve_ok(load_clean(dir, whole), "");
    // ...unless the configuration puts the environment there.
    const std::string configured = whole + "venv = \"envs/py\"\n";
    const Resolved configured_resolved = resolve(load_clean(dir, configured), "");
    NATPY_CHECK(!configured_resolved.variant.has_value());
    EXPECT_ERROR_AT_TEXT(configured_resolved.diagnostics, configured, "\"envs/py\"", "is inside the input directory");
    cli::ParsedArgs outside;
    outside.venv = (g_root / "elsewhere-venv").string();
    give(outside, {"venv"});
    NATPY_CHECK_EQ(resolve_ok(load_clean(dir, whole), "", outside).venv, norm(g_root / "elsewhere-venv"));
    cli::ParsedArgs inside;
    inside.venv = (dir / "cli-venv").string();
    give(inside, {"venv"});
    EXPECT_ERROR(resolve(load_clean(dir, whole), "", inside).diagnostics, "is inside the input directory");

    // UV_PROJECT_ENVIRONMENT and VIRTUAL_ENV are candidates when they exist.
    fs::create_directories(dir / "uv-env");
    set_env("UV_PROJECT_ENVIRONMENT", "uv-env");  // relative to the project root
    EXPECT_ERROR(resolve(load_clean(dir, whole), "").diagnostics, norm(dir / "uv-env"));
    unset_env("UV_PROJECT_ENVIRONMENT");
    fs::create_directories(dir / "active-env");
    set_env("VIRTUAL_ENV", (dir / "active-env").string().c_str());
    EXPECT_ERROR(resolve(load_clean(dir, whole), "").diagnostics, norm(dir / "active-env"));
    set_env("VIRTUAL_ENV", (g_root / "somewhere-else").string().c_str());  // does not exist, and is outside anyway
    resolve_ok(load_clean(dir, whole), "");
    unset_env("VIRTUAL_ENV");

    // Listing never checks.
    ResolveOptions listing;
    listing.interpolate = false;
    fs::create_directories(dir / ".venv");
    NATPY_CHECK_EQ(errors_of(resolve(load_clean(dir, whole), "", cli::ParsedArgs{}, listing).diagnostics), "");
}

// A position names its file through ProjectFile::sources: source 0, or one that is not in the table, is the
// pyproject.toml.
void test_position_sources() {
    const fs::path dir = new_project("position_sources");
    ProjectFile project = load_clean(dir, kProjectTable + "[tool.natpy]\nmain = \"app.main\"\ntarget = \"t\"\n");
    NATPY_REQUIRE(project.sources.size() == 1);
    NATPY_CHECK_EQ(project.sources.front(), project.file);
    NATPY_CHECK_EQ(project.file_of(Pos{3, 4}), project.file);
    NATPY_CHECK_EQ(project.file_of(Pos{3, 4, 5}), project.file);
    project.sources.push_back("recipes.toml");
    NATPY_CHECK_EQ(project.file_of(Pos{3, 4, 1}), "recipes.toml");
    NATPY_CHECK_EQ(project.file_of(Pos{3, 4, 0}), project.file);
    NATPY_CHECK(!(Pos{3, 4, 1} == Pos{3, 4, 0}));
}

// ---------------------------------------------------------------------------------------------------------------
// Recipes (project-config.md §4.9): [tool.natpy.recipes.<name>], the `recipe` key and its references
// ---------------------------------------------------------------------------------------------------------------

// A project with an application base; the tests append recipe and variant tables to it.
const std::string kRecipeHead = kProjectTable + "[tool.natpy]\nmain = \"app.main\"\n";

// A library project: its umbrella can publish recipes.
const std::string kLibraryHead = kProjectTable + "[tool.natpy]\nemit = \"library\"\n";

void test_recipe_tables() {
    const fs::path dir = new_project("recipe_tables");

    // Every key a recipe may carry, and the producer-local export-* keys, load as written.
    const std::string good = kRecipeHead + R"toml(
[tool.natpy.recipes.desktop]
target = "windows-x86_64-msvc"
windows-toolchain = "msvc"
cxx = "clang++"
cc = "${SDK}/bin/clang"
ar = "llvm-ar"
section-gc = false
lto-cache = false
include-dirs = ["${SDK}/include"]
cflags = ["-c1"]
cxxflags = ["-x1"]
ccflags = ["/W4", "/WX"]
objcflags = ["-fobjc-arc"]
ldflags = ["/SUBSYSTEM:WINDOWS"]
defines = { SDK_ON = 1, NAME = "text", FLAG = true, GONE = false }
env = { A = "b" }
env-script = ["setup", "x64"]
vcvars = "x64"
export-ldflags = ["-lx"]
export-ccflags = ["-isysroot", "${SDK}"]
export-defines = { ABI = 2 }
export-include-dirs = ["${SDK}/exported"]
inherits = "base-recipe"
publish = false

[tool.natpy.recipes.base-recipe]
)toml";
    const ProjectFile project = load_clean(dir, good);
    NATPY_REQUIRE(project.recipes.size() == 2);
    const RecipeDecl& desktop = project.recipes[0];
    NATPY_CHECK_EQ(desktop.name, "desktop");
    NATPY_CHECK_EQ(desktop.dist, "");
    NATPY_CHECK(desktop.publish.has() && !*desktop.publish.value);
    NATPY_CHECK_EQ(*desktop.inherits.value, "base-recipe");
    NATPY_CHECK_EQ(*desktop.settings.target.value, "windows-x86_64-msvc");
    NATPY_CHECK_EQ(desktop.settings.ccflags.size(), 2u);
    NATPY_CHECK_EQ(desktop.settings.defines.size(), 4u);
    NATPY_CHECK_EQ(desktop.settings.export_ldflags.size(), 1u);
    NATPY_CHECK(desktop.settings.lto_cache.has() && desktop.settings.lto_cache.value->off);
    NATPY_CHECK_EQ(desktop.pos.line, position_of(good, "[tool.natpy.recipes.desktop]").first);
    NATPY_CHECK(!project.recipes[1].publish.has());

    // A key a recipe cannot carry is an error at the key: what to build, the flavor, and the escape hatches.
    struct Refused {
        const char* line;
        const char* message;
    };
    const Refused refused[] = {
        {"sources = [\"native/a.c\"]", "'sources' cannot be set in a recipe: a recipe says how to build for a target, not what to build"},
        {"inputs = [\"x\"]", "'inputs' cannot be set in a recipe"},
        {"source-paths = [\"src\"]", "'source-paths' cannot be set in a recipe"},
        {"output = \"out\"", "'output' cannot be set in a recipe"},
        {"extra-args = [\"-x\"]", "'extra-args' cannot be set in a recipe"},
        {"libs = [\"l\"]", "'libs' cannot be set in a recipe"},
        {"lib-search = [\"l\"]", "'lib-search' cannot be set in a recipe"},
        {"link-inputs = [\"l.a\"]", "'link-inputs' cannot be set in a recipe"},
        {"main = \"x\"", "'main' cannot be set in a recipe"},
        {"emit = \"binary\"", "'emit' cannot be set in a recipe"},
        {"optimize = 3", "'optimize' cannot be set in a recipe: the flavor comes from the consumer's settings"},
        {"lto = true", "'lto' cannot be set in a recipe: the flavor comes from the consumer's settings"},
        {"sanitize = [\"address\"]", "'sanitize' cannot be set in a recipe: the flavor comes from the consumer's settings"},
        {"debug = true", "'debug' cannot be set in a recipe: the flavor comes from the consumer's settings"},
        {"backends = [\"gc\"]", "'backends' cannot be set in a recipe: the flavor comes from the consumer's settings"},
        {"stdlib-flavor = \"o0\"", "'stdlib-flavor' cannot be set in a recipe: the flavor comes from the consumer's settings"},
        {"lib-flavor = \"o0\"", "'lib-flavor' cannot be set in a recipe: the flavor comes from the consumer's settings"},
        {"ci-label = \"x\"", "'ci-label' is only valid in a [tool.natpy.variants.<name>] table, not in a recipe"},
        {"recipe = \"x\"", "'recipe' is only valid in a [tool.natpy.variants.<name>] table, not in a recipe"},
        {"venv = \"x\"", "'venv' is only valid in [tool.natpy], not in a recipe"},
        {"ccflag = [\"-x\"]", "unknown key 'ccflag' in [tool.natpy.recipes.r] (did you mean 'ccflags'?)"},
        {"lto-cache = \"dir\"", "'lto-cache' in a recipe can only be false"},
        {"ccflags = \"-x\"", "'ccflags' must be an array of strings"},
        {"publish = 1", "'publish' must be true or false"},
    };
    for (const Refused& item : refused) {
        const std::string toml = kRecipeHead + "[tool.natpy.recipes.r]\n" + item.line + "\n";
        const Loaded loaded = load(dir, toml);
        NATPY_CHECK(!loaded.project.has_value());
        // A bad value is reported at the value, any other problem at the key.
        const std::string line_text = item.line;
        const bool at_value = std::string(item.message).find("must be") != std::string::npos ||
                              std::string(item.message).find("can only be false") != std::string::npos;
        const auto where = position_of(toml, line_text);
        expect_diagnostic(__FILE__, __LINE__, loaded.diagnostics, diag::Severity::Error, where.first,
                          where.second + (at_value ? static_cast<int>(line_text.find(" = ")) + 3 : 0), item.message);
    }
    // `variants` cannot nest a recipe table either.
    const std::string nested = kRecipeHead + "[tool.natpy.recipes.r]\n[tool.natpy.recipes.r.defines]\nA = 1\n";
    NATPY_CHECK(load(dir, nested).project.has_value());

    // A recipe name is a label of its own namespace: a variant may have the same name.
    const std::string same = kRecipeHead + "[tool.natpy.recipes.x]\ntarget = \"t\"\n[tool.natpy.variants.x]\nrecipe = \"x\"\n";
    NATPY_CHECK(load(dir, same).project.has_value());
    const std::string bad_name = kRecipeHead + "[tool.natpy.recipes.\"a b\"]\ntarget = \"t\"\n";
    EXPECT_ERROR_AT_TEXT(load(dir, bad_name).diagnostics, bad_name, "\"a b\"", "recipe name 'a b' must consist of letters");
    const std::string not_table = kRecipeHead + "[tool.natpy.recipes]\nr = 3\n";
    EXPECT_ERROR_AT_TEXT(load(dir, not_table).diagnostics, not_table, "3", "recipe 'r' must be a table");
    const std::string not_recipes = kRecipeHead + "recipes = 3\n";
    EXPECT_ERROR_AT_TEXT(load(dir, not_recipes).diagnostics, not_recipes, "3", "'recipes' must be a table of recipes");
    const std::string in_variant = kRecipeHead + "[tool.natpy.variants.v]\nrecipes = {}\n";
    EXPECT_ERROR_AT_TEXT(load(dir, in_variant).diagnostics, in_variant, "recipes", "'recipes' is only valid in [tool.natpy], not in a variant");

    // Inheritance among recipes: one parent, no cycle, no variant as a parent.
    const std::string unknown = kRecipeHead + "[tool.natpy.recipes.a]\ninherits = \"zz\"\n[tool.natpy.recipes.b]\n";
    EXPECT_ERROR_AT_TEXT(load(dir, unknown).diagnostics, unknown, "\"zz\"",
                         "recipe 'a' inherits unknown recipe 'zz' (defined: a, b)");
    const std::string of_variant = kRecipeHead + "[tool.natpy.recipes.a]\ninherits = \"v\"\n[tool.natpy.variants.v]\n";
    EXPECT_ERROR_AT_TEXT(load(dir, of_variant).diagnostics, of_variant, "\"v\"",
                         "recipe 'a' inherits unknown recipe 'v' (defined: a); a recipe cannot inherit a variant");
    const std::string self = kRecipeHead + "[tool.natpy.recipes.a]\ninherits = \"a\"\n";
    EXPECT_ERROR_AT_TEXT(load(dir, self).diagnostics, self, "\"a\"", "recipe 'a' inherits itself");
    const std::string cycle = kRecipeHead +
                              "[tool.natpy.recipes.b]\ninherits = \"c\"\n"
                              "[tool.natpy.recipes.c]\ninherits = \"a\"\n"
                              "[tool.natpy.recipes.a]\ninherits = \"b\"\n";
    const Loaded cycle_loaded = load(dir, cycle);
    NATPY_CHECK(!cycle_loaded.project.has_value());
    EXPECT_ERROR_AT_TEXT(cycle_loaded.diagnostics, cycle, "\"c\"", "recipes inherit each other in a cycle: b -> c -> a -> b");

    // A published recipe (the default) ships no files: directories and programs come from variables or PATH, there is
    // no ${PROJECT_ROOT}, and "host" is not a target a consumer can share.
    const std::string published = kLibraryHead + "[tool.natpy.recipes.p]\n";
    EXPECT_ERROR_AT_TEXT(load(dir, published + "include-dirs = [\"vendor/include\"]\n").diagnostics,
                         published + "include-dirs = [\"vendor/include\"]\n", "\"vendor/include\"",
                         "recipe 'p' is published: the 'include-dirs' entry 'vendor/include' must start with '${'");
    EXPECT_ERROR_AT_TEXT(load(dir, published + "cxx = \"tools/clang++\"\n").diagnostics,
                         published + "cxx = \"tools/clang++\"\n", "\"tools/clang++\"",
                         "'cxx' 'tools/clang++' must be a program name looked up on PATH, or start with '${'");
    EXPECT_ERROR_AT_TEXT(load(dir, published + "env-script = [\"scripts/env.bat\", \"x64\"]\n").diagnostics,
                         published + "env-script = [\"scripts/env.bat\", \"x64\"]\n", "\"scripts/env.bat\"",
                         "'env-script' 'scripts/env.bat' must be a program name");
    EXPECT_ERROR_AT_TEXT(load(dir, published + "ldflags = [\"-L${PROJECT_ROOT}/lib\"]\n").diagnostics,
                         published + "ldflags = [\"-L${PROJECT_ROOT}/lib\"]\n", "\"-L${PROJECT_ROOT}/lib\"",
                         "${PROJECT_ROOT} names the producer's tree");
    EXPECT_ERROR_AT_TEXT(load(dir, published + "target = \"host\"\n").diagnostics, published + "target = \"host\"\n",
                         "\"host\"", "'target' cannot be \"host\"");
    EXPECT_ERROR_AT_TEXT(load(dir, published + "env = { P = \"${PROJECT_ROOT:-x}\" }\n").diagnostics,
                         published + "env = { P = \"${PROJECT_ROOT:-x}\" }\n", "\"${PROJECT_ROOT:-x}\"",
                         "${PROJECT_ROOT} names the producer's tree");
    // `$$` is a literal dollar sign: it escapes the reference, and does not hide a real one after it.
    NATPY_CHECK(load(dir, published + "ldflags = [\"-L$${PROJECT_ROOT}/lib\", \"$$${OTHER}\", \"${PROJECT_ROOTS}\"]\n"
                          "env = { P = \"$${PROJECT_ROOT:-x}\" }\n").project.has_value());
    const std::string unescaped = published + "ldflags = [\"-L$$${PROJECT_ROOT}/lib\"]\n";
    EXPECT_ERROR_AT_TEXT(load(dir, unescaped).diagnostics, unescaped, "\"-L$$${PROJECT_ROOT}/lib\"",
                         "${PROJECT_ROOT} names the producer's tree");
    const std::string after_escape = published + "defines = { D = \"$$ and ${PROJECT_ROOT}\" }\n";
    EXPECT_ERROR_AT_TEXT(load(dir, after_escape).diagnostics, after_escape, "\"$$ and ${PROJECT_ROOT}\"",
                         "${PROJECT_ROOT} names the producer's tree");
    // The same content is fine in a recipe that is not published, in a variant, and in the export-* keys.
    NATPY_CHECK(load(dir, published + "publish = false\ninclude-dirs = [\"vendor/include\"]\ntarget = \"host\"\n"
                          "ldflags = [\"-L${PROJECT_ROOT}/lib\"]\n").project.has_value());
    NATPY_CHECK(load(dir, published + "export-include-dirs = [\"vendor\"]\nexport-ldflags = [\"-L${PROJECT_ROOT}\"]\n")
                    .project.has_value());
    // A private helper that a published recipe inherits is published through it, so the rules reach it, and the error
    // is reported once, where the offending value stands.
    const std::string through = published + "inherits = \"helper\"\n[tool.natpy.recipes.helper]\npublish = false\n"
                                "include-dirs = [\"local/dir\"]\n";
    const Loaded through_loaded = load(dir, through);
    NATPY_CHECK(!through_loaded.project.has_value());
    EXPECT_ERROR_AT_TEXT(through_loaded.diagnostics, through, "\"local/dir\"",
                         "recipe 'p' is published: the 'include-dirs' entry 'local/dir' must start with '${'");
    const std::string through_errors = errors_of(through_loaded.diagnostics);
    NATPY_CHECK_EQ(std::count(through_errors.begin(), through_errors.end(), '\n'), 1);

    // The rules guard what an umbrella can carry, so they apply whenever some variant emits a library (the base
    // recipe when there are none), published or not, and nowhere else: a recipe of an application project is local.
    const std::string local_dirs =
        "[tool.natpy.recipes.win]\ninclude-dirs = [\"third_party/inc\"]\ntarget = \"host\"\n";
    const std::string must_start = "recipe 'win' is published: the 'include-dirs' entry 'third_party/inc' must start with '${'";
    const ProjectFile application = load_clean(dir, kRecipeHead + local_dirs);
    NATPY_CHECK(published_recipes(application).empty());
    const std::string app_variants =
        kRecipeHead + local_dirs + "[tool.natpy.variants.a]\n[tool.natpy.variants.b]\nrecipe = \"win\"\n";
    NATPY_CHECK(published_recipes(load_clean(dir, app_variants)).empty());

    const std::string with_library = app_variants + "[tool.natpy.variants.lib]\nemit = \"library\"\n";
    const Loaded mixed = load(dir, with_library);
    NATPY_CHECK(!mixed.project.has_value());
    EXPECT_ERROR_AT_TEXT(mixed.diagnostics, with_library, "\"third_party/inc\"", must_start);
    NATPY_CHECK(!load(dir, with_library + "publish = false\n").project.has_value());

    const std::string library_base = kLibraryHead + local_dirs;
    const Loaded library = load(dir, library_base);
    NATPY_CHECK(!library.project.has_value());
    EXPECT_ERROR_AT_TEXT(library.diagnostics, library_base, "\"third_party/inc\"", must_start);
    NATPY_CHECK(load(dir, library_base + "publish = false\n").project.has_value());
    // With neither `emit` nor `main` the project defaults to a library.
    NATPY_CHECK(!load(dir, kProjectTable + "[tool.natpy]\n" + local_dirs).project.has_value());
}

void test_recipe_references() {
    const fs::path dir = new_project("recipe_refs");
    const std::string head = kRecipeHead + "[tool.natpy.recipes.local]\ntarget = \"t\"\n[tool.natpy.variants.v]\n";

    // The grammar: "<recipe>" or "<distribution>:<recipe>", errors at the value.
    struct Case {
        const char* value;
        const char* message;
    };
    const Case malformed[] = {
        {"a:b:c", "'recipe' 'a:b:c' is not a recipe reference: a recipe reference has at most one ':'"},
        {":x", "'recipe' ':x' is not a recipe reference: the distribution before ':' is empty"},
        {"x:", "'recipe' 'x:' is not a recipe reference: the recipe name after ':' is empty"},
        {"x y", "'recipe' 'x y' is not a recipe reference: 'x y' is not a recipe name"},
        {"-bad:x", "'recipe' '-bad:x' is not a recipe reference: '-bad' is not a distribution name"},
        {"[x]", "'recipe' '[x]' is not a recipe reference: extras do not select recipes; write '<distribution>:<recipe>'"},
        {"natpy-stdlib[xbox-one]:xbox-one",
         "'recipe' 'natpy-stdlib[xbox-one]:xbox-one' is not a recipe reference: extras do not select recipes; write "
         "'natpy-stdlib:xbox-one'"},
    };
    for (const Case& item : malformed) {
        const std::string toml = head + "recipe = \"" + item.value + "\"\n";
        const Loaded loaded = load(dir, toml);
        NATPY_CHECK(!loaded.project.has_value());
        EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, std::string("\"") + item.value + "\"", item.message);
    }
    // The same grammar guards a recipe's `inherits`; an empty reference is refused there, while a variant's `recipe`
    // is allowed to be empty (it clears the inherited one).
    const std::string empty_inherits = kRecipeHead + "[tool.natpy.recipes.r]\ninherits = \"\"\n";
    EXPECT_ERROR_AT_TEXT(load(dir, empty_inherits).diagnostics, empty_inherits, "\"\"",
                         "'inherits' '' is not a recipe reference: it is empty");
    NATPY_CHECK(load(dir, head + "recipe = \"\"\n").project.has_value());
    const std::string not_string = head + "recipe = 3\n";
    EXPECT_ERROR_AT_TEXT(load(dir, not_string).diagnostics, not_string, "3", "'recipe' must be a string");

    // A local reference must name a recipe of the project.
    const std::string unknown = head + "recipe = \"nope\"\n";
    EXPECT_ERROR_AT_TEXT(load(dir, unknown).diagnostics, unknown, "\"nope\"",
                         "variant 'v' names unknown recipe 'nope' (defined: local)");
    NATPY_CHECK(load(dir, head + "recipe = \"local\"\n").project.has_value());

    // Another distribution's recipe needs the distribution to be one the project declares; the stdlib always is.
    NATPY_CHECK(load(dir, head + "recipe = \"natpy-stdlib:xbox-one\"\n").project.has_value());
    NATPY_CHECK(load(dir, head + "recipe = \"NatPy_Stdlib:xbox-one\"\n").project.has_value());
    const std::string undeclared = head + "recipe = \"my-game:windows-gnu\"\n";
    EXPECT_ERROR_AT_TEXT(load(dir, undeclared).diagnostics, undeclared, "\"my-game:windows-gnu\"",
                         "the recipe 'my-game:windows-gnu' comes from 'my-game', which the project does not declare");
    const std::string tail = "[tool.natpy]\nmain = \"app.main\"\n[tool.natpy.variants.v]\nrecipe = \"My_Game:windows-gnu\"\n";
    const std::string meta = "[project]\nname = \"demo\"\nversion = \"1.0\"\n";
    NATPY_CHECK(load(dir, meta + "dependencies = [\"my-game>=1\"]\n" + tail).project.has_value());
    NATPY_CHECK(load(dir, meta + "dependencies = [\"my-game[sdl]>=1\"]\n" + tail).project.has_value());
    NATPY_CHECK(load(dir, meta + "[project.optional-dependencies]\nsdk = [\"my-game\"]\n" + tail).project.has_value());
    NATPY_CHECK(load(dir, meta + "\n[dependency-groups]\nnatpy = [\"natpy-compiler>=1\", {include-group = \"x\"}]\n"
                           "dev = [\"My.Game==1\"]\n" + tail).project.has_value());
    NATPY_CHECK(!load(dir, meta + "\n[dependency-groups]\nnatpy = [\"natpy-compiler>=1\"]\n" + tail).project.has_value());
    // The project's own distribution is named without the prefix.
    const std::string own = head + "recipe = \"Demo:local\"\n";
    EXPECT_ERROR_AT_TEXT(load(dir, own).diagnostics, own, "\"Demo:local\"",
                         "'demo:local' names this project's own distribution; write the local recipe name 'local'");
    // The same for a recipe's parent.
    const std::string parent = kRecipeHead + "[tool.natpy.recipes.r]\ninherits = \"other-lib:x\"\n";
    EXPECT_ERROR_AT_TEXT(load(dir, parent).diagnostics, parent, "\"other-lib:x\"",
                         "the recipe 'other-lib:x' comes from 'other-lib', which the project does not declare");
    NATPY_CHECK(load(dir, kRecipeHead + "[tool.natpy.recipes.r]\ninherits = \"natpy-stdlib:xbox-one\"\n").project.has_value());

    // A reference to another distribution's recipe is not resolvable until the recipes are attached.
    const ProjectFile project = load_clean(dir, head + "recipe = \"natpy-stdlib:xbox-one\"\n");
    const Resolved unattached = resolve(project, "v");
    NATPY_CHECK(!unattached.variant.has_value());
    EXPECT_ERROR_AT_TEXT(unattached.diagnostics, head + "recipe = \"natpy-stdlib:xbox-one\"\n", "\"natpy-stdlib:xbox-one\"",
                         "the recipe 'natpy-stdlib:xbox-one' of variant 'v' is not loaded");
}

void test_recipe_layering() {
    const fs::path dir = new_project("recipe_layering");
    // base < recipe chain (root first) < inherits chain < variant < command line.
    const std::string toml = kRecipeHead + R"toml(target = "base-target"
ccflags = ["-base"]
defines = { D = "base", E = "base" }
env = { K = "base", P = "base" }

[tool.natpy.recipes.root]
publish = false
target = "recipe-target"
ccflags = ["-rroot"]
defines = { D = "root", R = "root" }
env = { K = "root", ROOT_ONLY = "r" }
include-dirs = ["root-inc"]

[tool.natpy.recipes.mid]
publish = false
inherits = "root"
ccflags = ["-rmid"]
defines = { D = "mid", E = false }

[tool.natpy.variants.v1]
recipe = "mid"
ccflags = ["-v1"]

[tool.natpy.variants.v2]
inherits = "v1"
ccflags = ["-v2"]
defines = { D = "v2" }

[tool.natpy.variants.v3]
inherits = "v2"
recipe = ""
target = "variant-target"

[tool.natpy.variants.v4]
inherits = "v1"
recipe = "root"

[tool.natpy.variants.plain]
)toml";
    const ProjectFile project = load_clean(dir, toml);

    const ResolvedVariant v2 = resolve_ok(project, "v2");
    NATPY_CHECK_EQ(v2.target, "recipe-target");                       // a recipe sets what the base set before it
    NATPY_CHECK_EQ(join(v2.child.ccflags), "-base|-rroot|-rmid|-v1|-v2");
    NATPY_CHECK_EQ(join(v2.child.defines), "D=v2|R=root");           // mid removed E; v2 replaced D in place
    NATPY_CHECK_EQ(join(v2.child.include_dirs), norm(dir / "root-inc"));
    std::vector<std::string> env;
    for (const auto& [name, value] : v2.env) env.push_back(name + "=" + value);
    NATPY_CHECK_EQ(join(env), "K=root|P=base|ROOT_ONLY=r");
    NATPY_CHECK_EQ(v2.recipe, "mid");                                 // `recipe` travels down `inherits`
    NATPY_REQUIRE(v2.recipes.size() == 2);
    NATPY_CHECK_EQ(v2.recipes[0].name, "root");                       // root first
    NATPY_CHECK_EQ(v2.recipes[1].name, "mid");
    NATPY_CHECK_EQ(v2.recipes[0].dist, "");
    NATPY_CHECK_EQ(v2.recipes[0].file, project.file);
    EXPECT_ROUND_TRIP(v2.child);

    // The empty string drops the inherited recipe: its settings are gone, the variant's chain stays.
    const ResolvedVariant v3 = resolve_ok(project, "v3");
    NATPY_CHECK_EQ(v3.recipe, "");
    NATPY_CHECK(v3.recipes.empty());
    NATPY_CHECK_EQ(v3.target, "variant-target");
    NATPY_CHECK_EQ(join(v3.child.ccflags), "-base|-v1|-v2");
    NATPY_CHECK_EQ(join(v3.child.defines), "D=v2|E=base");
    NATPY_CHECK(v3.child.include_dirs.empty());

    // The nearest `recipe` along the chain wins.
    const ResolvedVariant v4 = resolve_ok(project, "v4");
    NATPY_CHECK_EQ(v4.recipe, "root");
    NATPY_CHECK_EQ(join(v4.child.ccflags), "-base|-rroot|-v1");
    NATPY_CHECK_EQ(v4.recipes.size(), 1u);

    // A variant with no recipe anywhere is what it always was.
    const ResolvedVariant plain = resolve_ok(project, "plain");
    NATPY_CHECK_EQ(plain.target, "base-target");
    NATPY_CHECK(plain.recipes.empty());

    // The command line is the last layer: its flags follow the variant's, its target replaces the recipe's.
    cli::ParsedArgs args;
    args.ccflags = {"-cli"};
    args.target = "cli-target";
    give(args, {"ccflags", "target"});
    const ResolvedVariant over = resolve_ok(project, "v2", args);
    NATPY_CHECK_EQ(join(over.child.ccflags), "-base|-rroot|-rmid|-v1|-v2|-cli");
    NATPY_CHECK_EQ(over.target, "cli-target");

    // Recipe strings are expanded in the consumer's environment: its merged `env` table, then the process.
    const std::string expanded = kRecipeHead + R"toml(
[tool.natpy.recipes.sdk]
target = "sdk-target"
publish = false
include-dirs = ["${SDK_ROOT}/inc"]
defines = { SDKV = "${SDK_VER}", FROM_PROCESS = "${SDK_OTHER}" }
env = { SDK_TOOLS = "${SDK_ROOT}/tools" }
ccflags = ["-I${SDK_TOOLS}"]

[tool.natpy.variants.with-env]
recipe = "sdk"
env = { SDK_VER = "9" }

[tool.natpy.variants.override]
inherits = "with-env"
env = { SDK_VER = "10" }

[tool.natpy.variants.missing]
recipe = "sdk"
)toml";
    const ProjectFile sdk = load_clean(dir, expanded);
    const std::string sdk_root = (dir / "sdk").string();
    set_env("SDK_ROOT", sdk_root.c_str());
    set_env("SDK_OTHER", "process");
    unset_env("SDK_VER");
    const ResolvedVariant with_env = resolve_ok(sdk, "with-env");
    NATPY_CHECK_EQ(join(with_env.child.defines), "SDKV=9|FROM_PROCESS=process");
    NATPY_CHECK_EQ(join(with_env.child.include_dirs), norm(dir / "sdk" / "inc"));
    NATPY_CHECK_EQ(join(with_env.child.ccflags), "-I" + sdk_root + "/tools");
    NATPY_CHECK_EQ(join(resolve_ok(sdk, "override").child.defines), "SDKV=10|FROM_PROCESS=process");
    // An undefined variable is an error at the string in the recipe; listing expands nothing.
    const Resolved missing = resolve(sdk, "missing");
    NATPY_CHECK(!missing.variant.has_value());
    EXPECT_ERROR_AT_TEXT(missing.diagnostics, expanded, "\"${SDK_VER}\"", "undefined variable 'SDK_VER'");
    ResolveOptions listing;
    listing.interpolate = false;
    NATPY_CHECK_EQ(errors_of(resolve(sdk, "missing", cli::ParsedArgs{}, listing).diagnostics), "");
    unset_env("SDK_ROOT");
    unset_env("SDK_OTHER");

    // `recipe` is never interpolated: it decides the target, which is known before any variable is read.
    set_env("WHICH_RECIPE", "sdk");
    const std::string variable = kRecipeHead + "[tool.natpy.recipes.sdk]\ntarget = \"t\"\n"
                                 "[tool.natpy.variants.v]\nrecipe = \"${WHICH_RECIPE}\"\n";
    EXPECT_ERROR_AT_TEXT(load(dir, variable).diagnostics, variable, "\"${WHICH_RECIPE}\"", "is not a recipe reference");
    unset_env("WHICH_RECIPE");

    // A recipe can be the only source of the target, also for the base recipe of a project without variants.
    const std::string only = kRecipeHead + "[tool.natpy.recipes.r]\ntarget = \"from-recipe\"\n"
                             "[tool.natpy.variants.v]\nrecipe = \"r\"\n[tool.natpy.variants.none]\n";
    const ProjectFile only_project = load_clean(dir, only);
    NATPY_CHECK_EQ(resolve_ok(only_project, "v").target, "from-recipe");
    NATPY_CHECK(!resolve(only_project, "none").variant.has_value());
}

// ---------------------------------------------------------------------------------------------------------------
// Publishing recipes (project-config.md section 12): flattening and the recipe file text
// ---------------------------------------------------------------------------------------------------------------

void test_recipe_publishing() {
    const fs::path dir = new_project("recipe_publishing");
    const std::string toml = "[project]\nname = \"demo\"\nversion = \"1.0\"\ndependencies = [\"other-lib\"]\n" + std::string(R"toml(
[tool.natpy]
emit = "library"

[tool.natpy.recipes.base-sdk]
publish = false
target = "sdk-target"
include-dirs = ["${SDK}/include"]
defines = { A = 1, B = "two", C = true, GONE = true }
ccflags = ["/base"]
env = { PATH = "${SDK}/bin;${PATH}", "ProgramFiles(x86)" = "x" }
export-ldflags = ["-lexport"]
export-defines = { EXPORTED = 1 }

[tool.natpy.recipes.desktop]
inherits = "base-sdk"
windows-toolchain = "msvc"
vcvars = "x64"
defines = { A = 3, GONE = false }
ccflags = ["/desktop", "say \"hi\"\\ \t\u00e9"]
ldflags = ["/SUBSYSTEM:WINDOWS"]
lto-cache = false
section-gc = false
env-script = ["setup", "x64"]
export-include-dirs = ["${SDK}/exported"]

[tool.natpy.recipes.child]
inherits = "other-lib:thing"
defines = { X = false, Y = 1 }
ccflags = ["-child"]

[tool.natpy.recipes.empty]

[tool.natpy.variants.v]
target = "t"
)toml");
    const ProjectFile project = load_clean(dir, toml);

    // Sorted by name; a helper (`publish = false`) is only flattened into the recipes that inherit it.
    const std::vector<PublishedRecipe> recipes = published_recipes(project);
    std::vector<std::string> names;
    for (const PublishedRecipe& recipe : recipes) names.push_back(recipe.name);
    NATPY_CHECK_EQ(join(names), "child|desktop|empty");
    NATPY_REQUIRE(recipes.size() == 3);
    NATPY_CHECK_EQ(join(recipes[1].chain), "desktop|base-sdk");
    NATPY_CHECK_EQ(recipes[1].inherits, "");
    NATPY_CHECK_EQ(recipes[0].inherits, "other-lib:thing");

    const BuildSettings& desktop = recipes[1].settings;
    NATPY_CHECK_EQ(*desktop.target.value, "sdk-target");                       // from the helper
    NATPY_CHECK_EQ(*desktop.windows_toolchain.value, "msvc");
    NATPY_CHECK_EQ(desktop.ccflags.size(), 3u);                                // helper first
    NATPY_CHECK_EQ(desktop.ccflags[0].value, "/base");
    NATPY_CHECK(desktop.export_ldflags.empty() && desktop.export_include_dirs.empty() && desktop.export_defines.empty());
    std::vector<std::string> defines;
    for (const DefineEntry& define : desktop.defines) defines.push_back(define.name);
    NATPY_CHECK_EQ(join(defines), "A|B|C");                                    // GONE was removed; A kept its place
    // With an external parent a `false` stays: it may remove a definition of that parent.
    NATPY_CHECK_EQ(recipes[0].settings.defines.size(), 2u);
    NATPY_CHECK(recipes[0].settings.defines[0].kind == DefineEntry::Kind::Removed);

    std::string expected = std::string(R"toml(# Written by natpy for the recipes of demo; a consumer reads it, nobody edits it.
[natpy-recipes]
schema-version = 1
dist = "demo"
version = "1.0"
natpy-version = "1.12.0"

# child, flattened from: child; inherits other-lib:thing
[recipes.child]
inherits = "other-lib:thing"
ccflags = [
    "-child",
]

[recipes.child.defines]
X = false
Y = "1"

# desktop, flattened from: desktop, base-sdk
[recipes.desktop]
target = "sdk-target"
windows-toolchain = "msvc"
section-gc = false
lto-cache = false
include-dirs = [
    "${SDK}/include",
]
ccflags = [
    "/base",
    "/desktop",
    "say \"hi\"\\ \t@E@",
]
ldflags = [
    "/SUBSYSTEM:WINDOWS",
]
env-script = [
    "setup",
    "x64",
]
vcvars = "x64"

[recipes.desktop.defines]
A = "3"
B = "two"
C = true

[recipes.desktop.env]
PATH = "${SDK}/bin;${PATH}"
"ProgramFiles(x86)" = "x"

# empty, flattened from: empty
[recipes.empty]
)toml");
    expected.replace(expected.find("@E@"), 3, "\xc3\xa9");   // the file is UTF-8; this source stays ASCII
    const RecipeFileHeader header{"demo", "1.0", "1.12.0"};
    const std::string rendered = render_recipe_file(header, recipes);
    NATPY_CHECK_EQ(rendered, expected);
    NATPY_CHECK(rendered.find('\r') == std::string::npos);
    NATPY_CHECK_EQ(render_recipe_file(header, published_recipes(project)), rendered);   // deterministic

    // Quoting: the escapes TOML defines, \u for the other control characters, UTF-8 left alone.
    NATPY_CHECK_EQ(toml_quote("plain"), "\"plain\"");
    NATPY_CHECK_EQ(toml_quote("a\"b\\c"), "\"a\\\"b\\\\c\"");
    NATPY_CHECK_EQ(toml_quote(std::string("\b\t\n\f\r")), "\"\\b\\t\\n\\f\\r\"");
    NATPY_CHECK_EQ(toml_quote(std::string("\x01\x1f\x7f", 3)), "\"\\u0001\\u001F\\u007F\"");
    NATPY_CHECK_EQ(toml_quote("caf\xc3\xa9"), "\"caf\xc3\xa9\"");
    NATPY_CHECK_EQ(toml_quote(""), "\"\"");

    // A project with no recipes publishes none.
    NATPY_CHECK(published_recipes(load_clean(dir, kProjectTable + "[tool.natpy]\ntarget = \"t\"\n")).empty());
}

// ---------------------------------------------------------------------------------------------------------------
// Recipes of other distributions (project-config.md section 12): the recipe file read back, attached, merged
// ---------------------------------------------------------------------------------------------------------------

// A distribution that publishes recipes. `@E@` stands for a non-ASCII character (this source stays ASCII).
const char* const kProvider = R"toml([project]
name = "provider-lib"
version = "2.0"

[tool.natpy]
emit = "library"

[tool.natpy.recipes.base]
publish = false
target = "provided-target"
include-dirs = ["${PROV_SDK}/include"]
defines = { PROV = "from-\"provider\"", MULTI = "line1\nline2\r\b\f\\@E@", WHEN = 5 }
env = { PROV_ENV = "${PROV_SDK}/bin;${PATH}", "ProgramFiles(x86)" = "x" }
ccflags = ["/prov", "tab\there", "back\\slash"]
export-ldflags = ["-lprov"]

[tool.natpy.recipes.desktop]
inherits = "base"
windows-toolchain = "msvc"
vcvars = "x64"
ldflags = ["/SUBSYSTEM:WINDOWS"]
defines = { PROV_DESKTOP = 1 }
section-gc = false

[tool.natpy.recipes.console]
inherits = "base"
target = "console-target"
defines = { PROV = false }

[tool.natpy.variants.v]
target = "provided-target"
)toml";

std::string replace_all(std::string text, const std::string& from, const std::string& to) {
    for (std::size_t at = text.find(from); at != std::string::npos; at = text.find(from, at + to.size())) {
        text.replace(at, from.size(), to);
    }
    return text;
}

// The recipe file `dist` publishes: rendered from a project, as the umbrella wheel does.
std::string recipe_file_of(const fs::path& dir, const std::string& project_toml, const std::string& dist,
                           const std::string& version, const std::string& natpy_version = "1.12.0") {
    const ProjectFile project = load_clean(dir, replace_all(project_toml, "@E@", "\xc3\xa9"));
    return render_recipe_file({dist, version, natpy_version}, published_recipes(project));
}

// What a locator over the virtual environment answers for the distributions that are "installed".
struct Installed {
    RecipeLocation::Status status = RecipeLocation::Status::Found;
    std::string text;   // the recipe file's text
    std::string version = "2.0";
    std::vector<std::string> names;
    std::string error;
};

RecipeLocator serve(const fs::path& root, const std::map<std::string, Installed>& installed) {
    return [root, installed](const std::string& dist) {
        RecipeLocation location;
        const auto it = installed.find(dist);
        if (it == installed.end()) {
            location.status = RecipeLocation::Status::NotInstalled;
            return location;
        }
        location.status = it->second.status;
        location.version = it->second.version;
        location.names = it->second.names;
        location.error = it->second.error;
        if (location.status == RecipeLocation::Status::Found) {
            location.file = (root / "recipes" / (dist + ".toml")).string();
            write_file(location.file, it->second.text);
        }
        return location;
    };
}

const std::string kConsumerHead = "[project]\nname = \"consumer\"\nversion = \"1.0\"\ndependencies = [\"provider-lib>=2\"]\n"
                                  "[tool.natpy]\nmain = \"app.main\"\n";

std::string first_error(const diag::DiagnosticSink& sink) {
    for (const diag::Diagnostic& d : sink) {
        if (d.severity == diag::Severity::Error) return d.message;
    }
    return "";
}

bool has_stage(const diag::DiagnosticSink& sink, diag::Stage stage) {
    for (const diag::Diagnostic& d : sink) {
        if (d.severity == diag::Severity::Error && d.stage != stage) return false;
    }
    return true;
}

void test_recipe_file_reading() {
    const fs::path producer = new_project("recipe_producer");
    const fs::path consumer_dir = new_project("recipe_consumer");
    const std::string file_text = recipe_file_of(producer, kProvider, "provider-lib", "2.0");
    const std::vector<PublishedRecipe> published = published_recipes(load_clean(producer, replace_all(kProvider, "@E@", "\xc3\xa9")));
    NATPY_REQUIRE(published.size() == 2);   // console, desktop

    const std::string consumer_toml = kConsumerHead +
                                      "[tool.natpy.variants.desk]\nrecipe = \"provider-lib:desktop\"\n"
                                      "[tool.natpy.variants.cons]\nrecipe = \"Provider_Lib:console\"\n";
    ProjectFile project = load_clean(consumer_dir, consumer_toml);
    NATPY_CHECK(project.external_recipes.empty());
    NATPY_REQUIRE(external_recipe_references(project).size() == 2);
    NATPY_CHECK_EQ(external_recipe_references(project)[1].dist, "provider-lib");
    NATPY_CHECK_EQ(external_recipe_references(project)[1].name, "console");

    // Attached, the recipes carry every setting exactly as the producer flattened it, tricky strings included.
    const fs::path env_root = g_root / "recipe_env";
    diag::DiagnosticSink sink;
    Installed provided;
    provided.text = file_text;
    provided.names = {"console", "desktop"};
    NATPY_CHECK_EQ(attach_recipes(project, serve(env_root, {{"provider-lib", provided}}), "1.12.0", sink), 0);
    NATPY_CHECK_EQ(describe_all(sink), "");
    NATPY_REQUIRE(project.external_recipes.size() == 2);
    NATPY_CHECK_EQ(project.sources.size(), 2u);
    NATPY_CHECK_EQ(project.sources[1], (env_root / "recipes" / "provider-lib.toml").string());
    for (const RecipeDecl& read : project.external_recipes) {
        const auto original = std::find_if(published.begin(), published.end(),
                                           [&](const PublishedRecipe& item) { return item.name == read.name; });
        NATPY_REQUIRE(original != published.end());
        NATPY_CHECK_EQ(read.dist, "provider-lib");
        NATPY_CHECK_EQ(read.version, "2.0");
        NATPY_CHECK(read.pos.source == 1);
        const BuildSettings& a = read.settings;
        const BuildSettings& b = original->settings;
        const auto same_texts = [](const std::vector<Text>& x, const std::vector<Text>& y) {
            if (x.size() != y.size()) return false;
            for (std::size_t i = 0; i < x.size(); ++i) {
                if (x[i].value != y[i].value || x[i].pos.source != 1) return false;
            }
            return true;
        };
        NATPY_CHECK(same_texts(a.ccflags, b.ccflags));
        NATPY_CHECK(same_texts(a.ldflags, b.ldflags));
        NATPY_CHECK(same_texts(a.include_dirs, b.include_dirs));
        NATPY_CHECK_EQ(a.target.value.value_or("-"), b.target.value.value_or("-"));
        NATPY_CHECK_EQ(a.windows_toolchain.value.value_or("-"), b.windows_toolchain.value.value_or("-"));
        NATPY_CHECK_EQ(a.vcvars.value.value_or("-"), b.vcvars.value.value_or("-"));
        NATPY_CHECK_EQ(a.defines.size(), b.defines.size());
        for (std::size_t i = 0; i < a.defines.size() && i < b.defines.size(); ++i) {
            NATPY_CHECK_EQ(a.defines[i].name, b.defines[i].name);
            NATPY_CHECK(a.defines[i].kind == b.defines[i].kind);
            NATPY_CHECK_EQ(a.defines[i].value.value, b.defines[i].value.value);
        }
        NATPY_CHECK_EQ(a.env.size(), b.env.size());
        for (std::size_t i = 0; i < a.env.size() && i < b.env.size(); ++i) {
            NATPY_CHECK_EQ(a.env[i].name, b.env[i].name);
            NATPY_CHECK_EQ(a.env[i].value.value, b.env[i].value.value);
        }
    }
    const RecipeDecl* desktop = nullptr;
    for (const RecipeDecl& read : project.external_recipes) {
        if (read.name == "desktop") desktop = &read;
    }
    NATPY_REQUIRE(desktop != nullptr);
    std::string multi;
    for (const DefineEntry& define : desktop->settings.defines) {
        if (define.name == "MULTI") multi = define.value.value;
    }
    NATPY_CHECK_EQ(multi, std::string("line1\nline2\r\b\f\\\xc3\xa9"));   // control characters, backslash and UTF-8 survive
    NATPY_CHECK_EQ(desktop->settings.ccflags[2].value, "back\\slash");
    NATPY_CHECK(desktop->settings.section_gc.has() && !*desktop->settings.section_gc.value);


    // Resolving a variant merges the recipe below the variant, in the consumer's environment.
    const std::string sdk = (g_root / "prov-sdk").string();
    set_env("PROV_SDK", sdk.c_str());
    ResolveOptions building;
    building.compiler_version = "1.12.0";
    const ResolvedVariant desk = resolve_ok(project, "desk", cli::ParsedArgs{}, building);
    NATPY_CHECK_EQ(desk.target, "provided-target");
    NATPY_CHECK_EQ(desk.recipe, "provider-lib:desktop");
    NATPY_REQUIRE(desk.recipes.size() == 1);   // the helper was flattened into the file: a published recipe is a leaf
    NATPY_CHECK_EQ(desk.recipes[0].dist, "provider-lib");
    NATPY_CHECK_EQ(desk.recipes[0].name, "desktop");
    NATPY_CHECK_EQ(desk.recipes[0].version, "2.0");
    NATPY_CHECK_EQ(desk.recipes[0].file, project.sources[1]);
    NATPY_CHECK_EQ(desk.child.windows_toolchain, "msvc");
    NATPY_CHECK_EQ(desk.vcvars, "x64");
    NATPY_CHECK(desk.child.no_section_gc);
    NATPY_CHECK_EQ(join(desk.child.include_dirs), norm(g_root / "prov-sdk" / "include"));
    NATPY_CHECK_EQ(join(desk.child.ccflags), "/prov|tab\there|back\\slash");
    NATPY_CHECK_EQ(join(desk.child.ldflags), "/SUBSYSTEM:WINDOWS");
    NATPY_CHECK(desk.child.export_ldflags.empty());   // the producer's export-* keys never reach a recipe file
    NATPY_REQUIRE(desk.child.defines.size() == 4);
    NATPY_CHECK_EQ(desk.child.defines[0], "PROV=from-\"provider\"");
    NATPY_CHECK_EQ(desk.child.defines[2], "WHEN=5");
    NATPY_CHECK_EQ(desk.child.defines[3], "PROV_DESKTOP=1");
    NATPY_REQUIRE(desk.env.size() == 2);
    NATPY_CHECK_EQ(desk.env[1].first, "ProgramFiles(x86)");
    NATPY_CHECK(desk.env[0].second.rfind(sdk + "/bin;", 0) == 0);   // ${PROV_SDK} and the process's PATH
    EXPECT_ROUND_TRIP(desk.child);

    // A `false` define of a recipe removes what its parent defined; the consumer's own layers still win.
    const ResolvedVariant cons = resolve_ok(project, "cons", cli::ParsedArgs{}, building);
    NATPY_CHECK_EQ(cons.target, "console-target");
    NATPY_REQUIRE(cons.child.defines.size() == 2);
    NATPY_CHECK_EQ(cons.child.defines[1], "WHEN=5");
    unset_env("PROV_SDK");

    // Listing resolves the same variants without expanding anything.
    ResolveOptions listing;
    listing.interpolate = false;
    listing.compiler_version = "1.12.0";
    diag::DiagnosticSink listing_sink;
    const auto all = resolve_all_variants(project, cli::ParsedArgs{}, listing, listing_sink);
    NATPY_CHECK_EQ(describe_all(listing_sink), "");
    NATPY_REQUIRE(all.has_value() && all->size() == 2);
    NATPY_CHECK_EQ(join((*all)[1].child.include_dirs), "${PROV_SDK}/include");
}

// A recipe file in the virtual environment, with what the installation problems look like.
struct Attached {
    int code = 0;
    diag::DiagnosticSink sink;
    ProjectFile project;
};

Attached attach(const fs::path& dir, const std::string& toml, const RecipeLocator& locator,
                const std::string& natpy_version = "1.12.0", const std::vector<std::string>* variants = nullptr) {
    Attached out;
    out.project = load_clean(dir, toml);
    out.code = attach_recipes(out.project, locator, natpy_version, out.sink, variants);
    return out;
}

// Whether a diagnostic of the stage and severity names `needle` at line:column of the file whose name ends `file`.
bool reported_in(const diag::DiagnosticSink& sink, diag::Severity severity, diag::Stage stage, const std::string& file,
                 int line, int column, std::string_view needle) {
    for (const diag::Diagnostic& d : sink) {
        if (d.severity != severity || d.stage != stage || d.message.find(needle) == std::string::npos) continue;
        if (!d.span.has_value() || fs::path(d.span->file).filename().string() != file) continue;
        if (line != 0 && (d.span->line.value_or(0) != line || d.span->column.value_or(0) != column)) continue;
        return true;
    }
    return false;
}

void expect_reported(const char* source, int test_line, const diag::DiagnosticSink& sink, diag::Severity severity,
                     diag::Stage stage, const std::string& file, int line, int column, std::string_view needle) {
    if (!reported_in(sink, severity, stage, file, line, column, needle)) {
        natpy::test::report_failure(source, test_line,
                                    "expected a diagnostic in " + file + ":" + std::to_string(line) + ":" +
                                        std::to_string(column) + " containing \"" + std::string(needle) + "\"; got:\n" +
                                        describe_all(sink));
    }
}
#define EXPECT_IN(sink, severity, stage, file, line, column, needle) \
    expect_reported(__FILE__, __LINE__, (sink), (severity), (stage), (file), (line), (column), (needle))

void test_recipe_attach_errors() {
    const fs::path producer = new_project("recipe_producer2");
    const fs::path dir = new_project("recipe_attach");
    const fs::path env_root = g_root / "recipe_env2";
    const std::string good = recipe_file_of(producer, kProvider, "provider-lib", "2.0");
    const std::string consumer = kConsumerHead + "[tool.natpy.variants.desk]\nrecipe = \"provider-lib:desktop\"\n";
    const auto value_at = position_of(consumer, "\"provider-lib:desktop\"");
    const auto installed = [&](std::string text) {
        Installed item;
        item.text = std::move(text);
        item.names = {"console", "desktop"};
        return std::map<std::string, Installed>{{"provider-lib", item}};
    };

    // No environment, no marker, a marker without recipes, a damaged marker: installation problems (resolve stage,
    // exit 1) at the reference, each with the command that fixes it.
    RecipeLocation::Status none = RecipeLocation::Status::NoEnvironment;
    const RecipeLocator no_environment = [&](const std::string&) {
        RecipeLocation location;
        location.status = none;
        return location;
    };
    Attached a = attach(dir, consumer, no_environment);
    NATPY_CHECK_EQ(a.code, 1);
    EXPECT_IN(a.sink, diag::Severity::Error, diag::Stage::Resolve, "pyproject.toml", value_at.first, value_at.second,
              "none was found (--venv, the 'venv' key");
    EXPECT_IN(a.sink, diag::Severity::Error, diag::Stage::Resolve, "pyproject.toml", value_at.first, value_at.second,
              "run `uv sync`");
    const std::string stdlib_consumer = kConsumerHead + "[tool.natpy.variants.desk]\nrecipe = \"natpy-stdlib:desktop\"\n";
    a = attach(dir, stdlib_consumer, no_environment);
    NATPY_CHECK_EQ(a.code, 1);
    EXPECT_IN(a.sink, diag::Severity::Error, diag::Stage::Resolve, "pyproject.toml", 0, 0, "run `uv sync --group natpy`");

    a = attach(dir, consumer, serve(env_root, {}));
    NATPY_CHECK_EQ(a.code, 1);
    EXPECT_IN(a.sink, diag::Severity::Error, diag::Stage::Resolve, "pyproject.toml", value_at.first, value_at.second,
              "provider-lib is not installed: run `uv sync`");
    NATPY_CHECK(has_stage(a.sink, diag::Stage::Resolve));

    auto problem = installed(good);
    problem["provider-lib"].status = RecipeLocation::Status::NoRecipes;
    a = attach(dir, consumer, serve(env_root, problem));
    NATPY_CHECK_EQ(a.code, 1);
    EXPECT_IN(a.sink, diag::Severity::Error, diag::Stage::Resolve, "pyproject.toml", value_at.first, value_at.second,
              "provider-lib 2.0 publishes no recipes (it may predate NatPy 1.12 or define none): upgrade it, or choose a "
              "library that publishes them");
    NATPY_CHECK(first_error(a.sink).find("reinstall") == std::string::npos);   // reinstalling cannot add recipes
    problem["provider-lib"].version.clear();
    a = attach(dir, consumer, serve(env_root, problem));
    EXPECT_IN(a.sink, diag::Severity::Error, diag::Stage::Resolve, "pyproject.toml", value_at.first, value_at.second,
              "provider-lib publishes no recipes (it may predate NatPy 1.12");
    problem["provider-lib"].version = "2.0";
    problem["provider-lib"].status = RecipeLocation::Status::Unreadable;
    problem["provider-lib"].error = "the marker is not valid JSON";
    a = attach(dir, consumer, serve(env_root, problem));
    NATPY_CHECK_EQ(a.code, 1);
    EXPECT_IN(a.sink, diag::Severity::Error, diag::Stage::Resolve, "pyproject.toml", value_at.first, value_at.second,
              "cannot be read (the marker is not valid JSON): reinstall it with `uv sync --reinstall-package provider-lib`");

    // A name the distribution does not publish is the project's mistake (config stage, exit 2), with the way out.
    const std::string typo = kConsumerHead + "[tool.natpy.variants.desk]\nrecipe = \"provider-lib:desktpo\"\n";
    a = attach(dir, typo, serve(env_root, installed(good)));
    NATPY_CHECK_EQ(a.code, 2);
    EXPECT_ERROR_AT_TEXT(a.sink, typo, "\"provider-lib:desktpo\"",
                         "'provider-lib' 2.0 publishes no recipe 'desktpo' (did you mean 'desktop'?); available: console, desktop");

    // A file this natpy cannot use: the reader's errors point into the file, and the consumer is told to reinstall.
    const auto damaged = [&](const std::string& text, int line, int column, std::string_view needle) {
        const Attached item = attach(dir, consumer, serve(env_root, installed(text)));
        NATPY_CHECK_EQ(item.code, 1);
        EXPECT_IN(item.sink, diag::Severity::Error, diag::Stage::Config, "provider-lib.toml", line, column, needle);
        EXPECT_IN(item.sink, diag::Severity::Error, diag::Stage::Resolve, "pyproject.toml", value_at.first, value_at.second,
                  "is damaged or was written by a natpy this one does not read: reinstall it with `uv sync "
                  "--reinstall-package provider-lib`");
    };
    std::string tampered = replace_all(good, "schema-version = 1", "schema-version = 2");
    damaged(tampered, position_of(tampered, "2\n").first, position_of(tampered, "2\n").second,
            "recipe file schema 2 is not the one this natpy reads (1)");
    tampered = replace_all(good, "dist = \"provider-lib\"", "dist = \"someone-else\"");
    damaged(tampered, position_of(tampered, "\"someone-else\"").first, position_of(tampered, "\"someone-else\"").second,
            "the file is the recipe file of 'someone-else', not of 'provider-lib'");
    tampered = replace_all(good, "[recipes.desktop]\n", "[recipes.desktop]\nsources = [\"x.c\"]\n");
    damaged(tampered, position_of(tampered, "sources").first, position_of(tampered, "sources").second,
            "'sources' cannot be set in a recipe");
    tampered = replace_all(good, "\"${PROV_SDK}/include\"", "\"vendor/include\"");
    damaged(tampered, position_of(tampered, "\"vendor/include\"").first, position_of(tampered, "\"vendor/include\"").second,
            "must start with '${'");
    tampered = replace_all(good, "[recipes.desktop.defines]\n", "[recipes.desktop.defines]\nHERE = \"${PROJECT_ROOT}\"\n");
    damaged(tampered, position_of(tampered, "\"${PROJECT_ROOT}\"").first, position_of(tampered, "\"${PROJECT_ROOT}\"").second,
            "names the producer's tree");
    tampered = replace_all(good, "[natpy-recipes]\n", "[natpy-recipes\n");
    damaged(tampered, 0, 0, "invalid TOML");
    tampered = replace_all(good, "[natpy-recipes]\nschema-version = 1\n", "[natpy-recipes]\n");
    damaged(tampered, position_of(tampered, "[natpy-recipes]").first, position_of(tampered, "[natpy-recipes]").second,
            "has no 'schema-version'");
    tampered = replace_all(good, "[recipes.desktop]\n", "[recipes.desktop]\ninherits = \"a:b:c\"\n");
    damaged(tampered, position_of(tampered, "\"a:b:c\"").first, position_of(tampered, "\"a:b:c\"").second,
            "is not a recipe reference");

    // The version that wrote the file: the stdlib must be the compiler's own, another library only warns.
    const std::string old_file = recipe_file_of(producer, kProvider, "natpy-stdlib", "1.12.0", "1.11.0");
    Installed stdlib;
    stdlib.text = old_file;
    stdlib.version = "1.12.0";
    stdlib.names = {"console", "desktop"};
    a = attach(dir, stdlib_consumer, serve(env_root, {{"natpy-stdlib", stdlib}}));
    NATPY_CHECK_EQ(a.code, 1);
    EXPECT_IN(a.sink, diag::Severity::Error, diag::Stage::Resolve, "pyproject.toml", 0, 0,
              "the recipes of 'natpy-stdlib' were written by natpy 1.11.0, but this is natpy 1.12.0: align the "
              "natpy-compiler and natpy-stdlib pins");
    a = attach(dir, consumer, serve(env_root, installed(recipe_file_of(producer, kProvider, "provider-lib", "2.0", "1.11.0"))));
    NATPY_CHECK_EQ(a.code, 0);
    NATPY_CHECK_EQ(errors_of(a.sink), "");
    EXPECT_WARNING_AT(a.sink, value_at.first, value_at.second, "were written by natpy 1.11.0, but this is natpy 1.12.0");
    stdlib.text = recipe_file_of(producer, kProvider, "natpy-stdlib", "1.12.0", "1.12.0");
    a = attach(dir, stdlib_consumer, serve(env_root, {{"natpy-stdlib", stdlib}}));
    NATPY_CHECK_EQ(a.code, 0);
    NATPY_CHECK_EQ(describe_all(a.sink), "");
    // A marker and a file that disagree on the version.
    problem = installed(good);
    problem["provider-lib"].version = "3.0";
    a = attach(dir, consumer, serve(env_root, problem));
    NATPY_CHECK_EQ(a.code, 1);
    NATPY_CHECK(first_error(a.sink).find("is version 2.0 but 3.0 is installed") != std::string::npos);

    // The recipes a recipe builds on come from their own distribution, which the project need not declare; when that
    // distribution is missing the installation is incomplete.
    const std::string top_project = "[project]\nname = \"top-lib\"\nversion = \"1.0\"\ndependencies = [\"provider-lib\"]\n"
                                    "[tool.natpy]\nemit = \"library\"\n"
                                    "[tool.natpy.recipes.top]\ninherits = \"provider-lib:desktop\"\n"
                                    "defines = { TOP = 1 }\nccflags = [\"/top\"]\n"
                                    "[tool.natpy.variants.v]\ntarget = \"t\"\n";
    const fs::path top_dir = new_project("recipe_top");
    Installed top;
    top.text = recipe_file_of(top_dir, top_project, "top-lib", "1.0");
    top.version = "1.0";
    top.names = {"top"};
    const std::string top_consumer = "[project]\nname = \"consumer\"\nversion = \"1.0\"\ndependencies = [\"top-lib\"]\n"
                                     "[tool.natpy]\nmain = \"app.main\"\n[tool.natpy.variants.v]\nrecipe = \"top-lib:top\"\n";
    a = attach(dir, top_consumer, serve(env_root, {{"top-lib", top}, {"provider-lib", installed(good)["provider-lib"]}}));
    NATPY_CHECK_EQ(a.code, 0);
    NATPY_CHECK_EQ(describe_all(a.sink), "");
    set_env("PROV_SDK", (g_root / "prov-sdk").string().c_str());
    const ResolvedVariant chained = resolve_ok(a.project, "v");
    NATPY_REQUIRE(chained.recipes.size() == 2);
    NATPY_CHECK_EQ(chained.recipes[0].dist + ":" + chained.recipes[0].name, "provider-lib:desktop");   // root first
    NATPY_CHECK_EQ(chained.recipes[1].dist + ":" + chained.recipes[1].name, "top-lib:top");
    NATPY_CHECK_EQ(join(chained.child.ccflags), "/prov|tab\there|back\\slash|/top");
    NATPY_CHECK_EQ(chained.child.defines.back(), "TOP=1");
    unset_env("PROV_SDK");
    a = attach(dir, top_consumer, serve(env_root, {{"top-lib", top}}));
    NATPY_CHECK_EQ(a.code, 1);
    EXPECT_IN(a.sink, diag::Severity::Error, diag::Stage::Resolve, "pyproject.toml", 0, 0, "provider-lib is not installed");

    // Recipes of different distributions that build on each other form a cycle no project file shows.
    const auto cycle_project = [](const std::string& name, const std::string& other) {
        return "[project]\nname = \"" + name + "\"\nversion = \"1.0\"\ndependencies = [\"" + other + "\"]\n"
               "[tool.natpy]\nemit = \"library\"\n[tool.natpy.recipes.r]\ninherits = \"" + other + ":r\"\n"
               "[tool.natpy.variants.v]\ntarget = \"t\"\n";
    };
    Installed cycle_a;
    cycle_a.text = recipe_file_of(new_project("recipe_cycle_a"), cycle_project("a-lib", "b-lib"), "a-lib", "1.0");
    cycle_a.version = "1.0";
    cycle_a.names = {"r"};
    Installed cycle_b = cycle_a;
    cycle_b.text = recipe_file_of(new_project("recipe_cycle_b"), cycle_project("b-lib", "a-lib"), "b-lib", "1.0");
    const std::string cycle_consumer = "[project]\nname = \"consumer\"\nversion = \"1.0\"\ndependencies = [\"a-lib\"]\n"
                                       "[tool.natpy]\nmain = \"app.main\"\n[tool.natpy.variants.v]\nrecipe = \"a-lib:r\"\n";
    a = attach(dir, cycle_consumer, serve(env_root, {{"a-lib", cycle_a}, {"b-lib", cycle_b}}));
    NATPY_CHECK_EQ(a.code, 1);
    NATPY_CHECK(first_error(a.sink).find("recipes inherit each other in a cycle: a-lib:r, b-lib:r") != std::string::npos);
    a = attach(dir, cycle_consumer, serve(env_root, {{"a-lib", cycle_a}}));
    NATPY_CHECK_EQ(a.code, 1);   // b-lib is the parent and is not installed

    // What a recipe says is the consumer's to expand: a variable nobody defines is an error at its place in the file,
    // followed by a note at the reference; an expanded path that is still relative is an error too.
    a = attach(dir, consumer, serve(env_root, installed(good)));
    NATPY_CHECK_EQ(a.code, 0);
    // The include directory of `desktop` (the recipe file lists `console` first).
    const std::size_t desktop_at = good.find("[recipes.desktop]");
    NATPY_REQUIRE(desktop_at != std::string::npos);
    auto sdk_at = position_of(good.substr(desktop_at), "\"${PROV_SDK}/include\"");
    sdk_at.first += static_cast<int>(std::count(good.begin(), good.begin() + static_cast<std::ptrdiff_t>(desktop_at), '\n'));
    unset_env("PROV_SDK");
    Resolved undefined = resolve(a.project, "desk");
    NATPY_CHECK(!undefined.variant.has_value());
    EXPECT_IN(undefined.diagnostics, diag::Severity::Error, diag::Stage::Config, "provider-lib.toml", sdk_at.first,
              sdk_at.second, "undefined variable 'PROV_SDK'");
    EXPECT_IN(undefined.diagnostics, diag::Severity::Note, diag::Stage::Config, "pyproject.toml", value_at.first,
              value_at.second, "the recipe 'provider-lib:desktop' is inherited by variant 'desk'");
    set_env("PROV_SDK", "relative-sdk");
    Resolved relative = resolve(a.project, "desk");
    NATPY_CHECK(!relative.variant.has_value());
    EXPECT_IN(relative.diagnostics, diag::Severity::Error, diag::Stage::Config, "provider-lib.toml", sdk_at.first,
              sdk_at.second, "'include-dirs' 'relative-sdk/include' of a recipe is still relative after expansion");
    EXPECT_IN(relative.diagnostics, diag::Severity::Note, diag::Stage::Config, "pyproject.toml", value_at.first,
              value_at.second, "is inherited by variant 'desk'");
    // The consumer's own env table can supply the variable, and it can be a variant's.
    const std::string with_env = consumer + "env = { PROV_SDK = \"" + replace_all((g_root / "env-sdk").string(), "\\", "/") + "\" }\n";
    Attached env_attached = attach(dir, with_env, serve(env_root, installed(good)));
    NATPY_CHECK_EQ(env_attached.code, 0);
    unset_env("PROV_SDK");
    NATPY_CHECK_EQ(join(resolve_ok(env_attached.project, "desk").child.include_dirs),
                   norm(g_root / "env-sdk" / "include"));

    // A target that comes from a recipe of another distribution counts for the own-extras warning, once attached.
    const std::string library_consumer = "[project]\nname = \"libc\"\nversion = \"1.0\"\n"
                                         "dependencies = [\"provider-lib>=2\", \"otherlib[provided-target]\"]\n"
                                         "[tool.natpy]\nemit = \"library\"\n"
                                         "[tool.natpy.variants.v]\nrecipe = \"provider-lib:desktop\"\n";
    a = attach(dir, library_consumer, serve(env_root, installed(good)));
    NATPY_CHECK_EQ(a.code, 0);
    NATPY_CHECK_EQ(errors_of(a.sink), "");
    const auto dependency_at = position_of(library_consumer, "\"otherlib[provided-target]\"");
    EXPECT_WARNING_AT(a.sink, dependency_at.first, dependency_at.second, "one of this library's own target extras");
}

// Building some variants reads only the recipe files their chains use (project-config.md section 9).
void test_recipe_selection() {
    const fs::path producer = new_project("recipe_select_producer");
    const fs::path dir = new_project("recipe_select");
    const fs::path env_root = g_root / "recipe_env3";
    const std::string provider_file = recipe_file_of(producer, kProvider, "provider-lib", "2.0");
    const std::string other_file = recipe_file_of(producer, kProvider, "other-lib", "2.0");
    const auto served = [&](const std::vector<std::string>& dists) {
        std::map<std::string, Installed> installed;
        for (const std::string& dist : dists) {
            Installed item;
            item.text = dist == "other-lib" ? other_file : provider_file;
            item.names = {"console", "desktop"};
            installed[dist] = item;
        }
        return serve(env_root, installed);
    };

    // Which references a selection reads: the nearest `recipe` along the variant's `inherits` chain, or the external
    // parent where the chain of local recipes ends.
    const std::string consumer = "[project]\nname = \"consumer\"\nversion = \"1.0\"\n"
                                 "dependencies = [\"provider-lib>=2\", \"other-lib\"]\n[tool.natpy]\nmain = \"app.main\"\n"
                                 "[tool.natpy.recipes.local]\ntarget = \"t\"\n"
                                 "[tool.natpy.recipes.via]\ninherits = \"provider-lib:console\"\n"
                                 "[tool.natpy.variants.a]\nrecipe = \"local\"\n"
                                 "[tool.natpy.variants.b]\nrecipe = \"provider-lib:desktop\"\n"
                                 "[tool.natpy.variants.c]\nrecipe = \"via\"\n"
                                 "[tool.natpy.variants.d]\ninherits = \"b\"\n"
                                 "[tool.natpy.variants.e]\ninherits = \"b\"\nrecipe = \"local\"\n"
                                 "[tool.natpy.variants.f]\ninherits = \"b\"\nrecipe = \"\"\n"
                                 "[tool.natpy.variants.g]\nrecipe = \"other-lib:console\"\n";
    const ProjectFile project = load_clean(dir, consumer);
    const auto needed = [&](const std::vector<std::string>& variants) {
        std::vector<std::string> out;
        for (const ExternalRecipeRef& ref : external_recipe_references(project, variants)) {
            out.push_back(ref.dist + ":" + ref.name);
        }
        return join(out, ", ");
    };
    NATPY_CHECK_EQ(needed({"a"}), "");
    NATPY_CHECK_EQ(needed({"b"}), "provider-lib:desktop");
    NATPY_CHECK_EQ(needed({"c"}), "provider-lib:console");
    NATPY_CHECK_EQ(needed({"d"}), "provider-lib:desktop");   // inherited from b
    NATPY_CHECK_EQ(needed({"e"}), "");                       // its own local recipe replaces b's
    NATPY_CHECK_EQ(needed({"f"}), "");                       // the empty string clears it
    NATPY_CHECK_EQ(needed({"b", "d"}), "provider-lib:desktop");
    NATPY_CHECK_EQ(needed({"g", "a", "b"}), "other-lib:console, provider-lib:desktop");
    NATPY_CHECK_EQ(needed({""}), "");        // the base recipe names none
    NATPY_CHECK_EQ(needed({"nope"}), "");    // an unknown variant is reported when it is resolved
    NATPY_CHECK_EQ(needed({}), "");
    const auto via_at = position_of(consumer, "\"provider-lib:console\"");
    const std::vector<ExternalRecipeRef> via_refs = external_recipe_references(project, {"c"});
    NATPY_REQUIRE(via_refs.size() == 1);
    NATPY_CHECK(via_refs[0].pos.line == via_at.first && via_refs[0].pos.column == via_at.second);
    NATPY_CHECK_EQ(external_recipe_references(project).size(), 3u);   // the whole project: desktop, console twice

    // A variant with only a local recipe builds with no distribution installed, and one that uses an external recipe
    // is the one that reports it, at its own line.
    const std::vector<std::string> only_a = {"a"};
    Attached a = attach(dir, consumer, served({}), "1.12.0", &only_a);
    NATPY_CHECK_EQ(a.code, 0);
    NATPY_CHECK_EQ(describe_all(a.sink), "");
    NATPY_CHECK(a.project.external_recipes.empty());
    const auto desktop_at = position_of(consumer, "\"provider-lib:desktop\"");
    const std::vector<std::string> only_b = {"b"};
    a = attach(dir, consumer, served({"other-lib"}), "1.12.0", &only_b);
    NATPY_CHECK_EQ(a.code, 1);
    EXPECT_IN(a.sink, diag::Severity::Error, diag::Stage::Resolve, "pyproject.toml", desktop_at.first, desktop_at.second,
              "provider-lib is not installed: run `uv sync`");
    const std::string only_errors = errors_of(a.sink);
    NATPY_CHECK_EQ(std::count(only_errors.begin(), only_errors.end(), '\n'), 1);   // other-lib was never asked for
    a = attach(dir, consumer, served({"provider-lib"}), "1.12.0", &only_b);
    NATPY_CHECK_EQ(a.code, 0);
    NATPY_CHECK_EQ(a.project.external_recipes.size(), 2u);   // the whole file is read, but only provider-lib's
    NATPY_CHECK_EQ(a.project.sources.size(), 2u);
    const std::vector<std::string> only_g = {"g"};
    a = attach(dir, consumer, served({"provider-lib"}), "1.12.0", &only_g);
    NATPY_CHECK_EQ(a.code, 1);
    const auto other_at = position_of(consumer, "\"other-lib:console\"");
    EXPECT_IN(a.sink, diag::Severity::Error, diag::Stage::Resolve, "pyproject.toml", other_at.first, other_at.second,
              "other-lib is not installed: run `uv sync`");
    const std::vector<std::string> inheriting = {"d", "e", "f"};
    a = attach(dir, consumer, served({"provider-lib"}), "1.12.0", &inheriting);
    NATPY_CHECK_EQ(a.code, 0);
    NATPY_CHECK_EQ(describe_all(a.sink), "");
    const std::vector<std::string> through_local = {"c"};
    a = attach(dir, consumer, served({"provider-lib"}), "1.12.0", &through_local);
    NATPY_CHECK_EQ(a.code, 0);
    a = attach(dir, consumer, served({}), "1.12.0", &through_local);
    NATPY_CHECK_EQ(a.code, 1);
    EXPECT_IN(a.sink, diag::Severity::Error, diag::Stage::Resolve, "pyproject.toml", via_at.first, via_at.second,
              "provider-lib is not installed");
    // Every variant, or no selection at all, reads everything the project names.
    a = attach(dir, consumer, served({"provider-lib"}));
    NATPY_CHECK_EQ(a.code, 1);
    EXPECT_IN(a.sink, diag::Severity::Error, diag::Stage::Resolve, "pyproject.toml", other_at.first, other_at.second,
              "other-lib is not installed");
    const std::vector<std::string> every_variant = {"a", "b", "c", "d", "e", "f", "g"};
    a = attach(dir, consumer, served({"provider-lib"}), "1.12.0", &every_variant);
    NATPY_CHECK_EQ(a.code, 1);
    a = attach(dir, consumer, served({"provider-lib", "other-lib"}));
    NATPY_CHECK_EQ(a.code, 0);
    NATPY_CHECK_EQ(describe_all(a.sink), "");

    // The distribution a used recipe builds on is read; the one an unused recipe of the same file builds on is not.
    const std::string top_project = "[project]\nname = \"top-lib\"\nversion = \"1.0\"\n"
                                    "dependencies = [\"provider-lib\", \"gone-lib\"]\n[tool.natpy]\nemit = \"library\"\n"
                                    "[tool.natpy.recipes.top]\ninherits = \"provider-lib:desktop\"\n"
                                    "[tool.natpy.recipes.spare]\ninherits = \"gone-lib:console\"\n"
                                    "[tool.natpy.variants.v]\ntarget = \"t\"\n";
    Installed top;
    top.text = recipe_file_of(new_project("recipe_select_top"), top_project, "top-lib", "1.0");
    top.version = "1.0";
    top.names = {"spare", "top"};
    const auto with_top = [&](const std::vector<std::string>& dists) {
        std::map<std::string, Installed> installed = {{"top-lib", top}};
        for (const std::string& dist : dists) {
            Installed item;
            item.text = dist == "other-lib" ? other_file : provider_file;
            item.names = {"console", "desktop"};
            installed[dist] = item;
        }
        return serve(env_root, installed);
    };
    const std::string chained = "[project]\nname = \"consumer\"\nversion = \"1.0\"\n"
                                "dependencies = [\"top-lib\", \"other-lib\"]\n[tool.natpy]\nmain = \"app.main\"\n"
                                "[tool.natpy.variants.v]\nrecipe = \"top-lib:top\"\n"
                                "[tool.natpy.variants.w]\nrecipe = \"top-lib:spare\"\n"
                                "[tool.natpy.variants.x]\nrecipe = \"other-lib:console\"\n";
    const std::vector<std::string> only_v = {"v"};
    a = attach(dir, chained, with_top({"provider-lib"}), "1.12.0", &only_v);
    NATPY_CHECK_EQ(a.code, 0);
    NATPY_CHECK_EQ(describe_all(a.sink), "");
    a = attach(dir, chained, with_top({}), "1.12.0", &only_v);
    NATPY_CHECK_EQ(a.code, 1);
    const auto top_at = position_of(chained, "\"top-lib:top\"");
    EXPECT_IN(a.sink, diag::Severity::Error, diag::Stage::Resolve, "pyproject.toml", top_at.first, top_at.second,
              "provider-lib is not installed");
    const std::vector<std::string> only_w = {"w"};
    a = attach(dir, chained, with_top({"provider-lib"}), "1.12.0", &only_w);
    NATPY_CHECK_EQ(a.code, 1);
    const auto spare_at = position_of(chained, "\"top-lib:spare\"");
    EXPECT_IN(a.sink, diag::Severity::Error, diag::Stage::Resolve, "pyproject.toml", spare_at.first, spare_at.second,
              "gone-lib is not installed");
    const std::vector<std::string> only_x = {"x"};
    a = attach(dir, chained, with_top({"other-lib"}), "1.12.0", &only_x);
    NATPY_CHECK_EQ(a.code, 0);
    NATPY_CHECK(a.project.external_recipes.size() == 2u);   // other-lib's file only

    // The own-extras warning needs the target of every recipe the project names, so a partial attach leaves it out.
    const std::string library_consumer = "[project]\nname = \"libc\"\nversion = \"1.0\"\n"
                                         "dependencies = [\"provider-lib>=2\", \"otherlib[provided-target]\"]\n"
                                         "[tool.natpy]\nemit = \"library\"\n"
                                         "[tool.natpy.variants.v]\nrecipe = \"provider-lib:desktop\"\n"
                                         "[tool.natpy.variants.x]\nrecipe = \"provider-lib:console\"\n";
    const auto dependency_at = position_of(library_consumer, "\"otherlib[provided-target]\"");
    const std::vector<std::string> only_library_v = {"v"};
    a = attach(dir, library_consumer, served({"provider-lib"}), "1.12.0", &only_library_v);
    NATPY_CHECK_EQ(a.code, 0);
    NATPY_CHECK_EQ(describe_all(a.sink), "");
    const std::vector<std::string> both = {"v", "x"};
    a = attach(dir, library_consumer, served({"provider-lib"}), "1.12.0", &both);
    NATPY_CHECK_EQ(a.code, 0);
    EXPECT_WARNING_AT(a.sink, dependency_at.first, dependency_at.second, "one of this library's own target extras");
    a = attach(dir, library_consumer, served({"provider-lib"}));
    EXPECT_WARNING_AT(a.sink, dependency_at.first, dependency_at.second, "one of this library's own target extras");
}

void test_venv_setting() {
    const fs::path dir = new_project("venv_setting");
    const std::string head = kProjectTable + "[tool.natpy]\nmain = \"app.main\"\ntarget = \"t\"\n";
    cli::ParsedArgs none;
    diag::DiagnosticSink sink;
    NATPY_CHECK_EQ(resolve_venv_setting(load_clean(dir, head), none, sink).value_or("-"), "");

    // The key is expanded from the process environment (and PROJECT_ROOT) only, before any variant: no env table,
    // no VARIANT, no TARGET.
    set_env("VENV_BASE", (g_root / "venvs").string().c_str());
    const std::string keyed = head + "venv = \"${VENV_BASE}/env\"\n";
    NATPY_CHECK_EQ(resolve_venv_setting(load_clean(dir, keyed), none, sink).value_or("-"), norm(g_root / "venvs" / "env"));
    NATPY_CHECK_EQ(resolve_ok(load_clean(dir, keyed), "").venv, norm(g_root / "venvs" / "env"));
    const std::string rooted = head + "venv = \"${PROJECT_ROOT}/.env\"\n";
    NATPY_CHECK_EQ(resolve_venv_setting(load_clean(dir, rooted), none, sink).value_or("-"), norm(dir / ".env"));
    NATPY_CHECK_EQ(errors_of(sink), "");

    unset_env("VENV_BASE");
    // The error names what the key does see and why, at the value.
    const auto venv_note = [](const std::string& name, const std::string& value) {
        return "undefined variable '" + name + "' in '" + value +
               "' (the 'venv' key is expanded before any variant is resolved, so it sees only the process environment "
               "and ${PROJECT_ROOT}, not the env table, ${VARIANT} or ${TARGET}; define it in the environment, or "
               "write ${" + name + ":-default})";
    };
    const std::pair<const char*, const char*> undefined[] = {
        {"VENV_BASE", "${VENV_BASE}/env"}, {"VARIANT", "${VARIANT}"}, {"TARGET", "${TARGET}"},
        {"VARIANT", ".venv-${VARIANT}"}};
    for (const auto& [name, value] : undefined) {
        const std::string toml = head + "venv = \"" + value + "\"\n";
        diag::DiagnosticSink failed;
        NATPY_CHECK(!resolve_venv_setting(load_clean(dir, toml), none, failed).has_value());
        EXPECT_ERROR_AT_TEXT(failed, toml, std::string("\"") + value + "\"", venv_note(name, value));
    }
    // A default makes the key usable without the variable.
    const std::string defaulted = head + "venv = \".venv-${VARIANT:-main}\"\n";
    NATPY_CHECK_EQ(resolve_venv_setting(load_clean(dir, defaulted), none, sink).value_or("-"), norm(dir / ".venv-main"));
    // A variant's env table does not reach it.
    const std::string with_env = head + "venv = \"${VENV_BASE}/env\"\n[tool.natpy.variants.v]\nenv = { VENV_BASE = \"x\" }\n";
    diag::DiagnosticSink env_sink;
    NATPY_CHECK(!resolve_venv_setting(load_clean(dir, with_env), none, env_sink).has_value());
    const Resolved resolved = resolve(load_clean(dir, with_env), "v");
    NATPY_CHECK(!resolved.variant.has_value());
    EXPECT_ERROR_AT_TEXT(resolved.diagnostics, with_env, "\"${VENV_BASE}/env\"",
                         venv_note("VENV_BASE", "${VENV_BASE}/env"));

    // --venv wins over the key, and is relative to where natpy was started.
    cli::ParsedArgs given;
    given.venv = (g_root / "cli-venv").string();
    give(given, {"venv"});
    NATPY_CHECK_EQ(resolve_venv_setting(load_clean(dir, keyed), given, sink).value_or("-"), norm(g_root / "cli-venv"));
    NATPY_CHECK_EQ(errors_of(sink), "");
    // Without interpolation (a listing) the value stays as written.
    ResolveOptions listing;
    listing.interpolate = false;
    NATPY_CHECK_EQ(resolve_ok(load_clean(dir, keyed), "", cli::ParsedArgs{}, listing).venv, "${VENV_BASE}/env");
}

}  // namespace

// ---------------------------------------------------------------------------------------------------------------
// `docs` / `assets` (project-config.md §4.10)
// ---------------------------------------------------------------------------------------------------------------

std::string dests(const std::vector<AssetFile>& files) {
    std::vector<std::string> out;
    for (const AssetFile& file : files) out.push_back(file.dest);
    return join(out);
}

void test_docs_and_assets() {
    // The forms, the destination rule, the readme, `exclude`, and a variant's own lists along its `inherits` chain.
    {
        const fs::path dir = new_project("assets_ok");
        for (const char* file : {"README.md", "CHANGELOG.md", "docs/guide/intro.md", "docs/api/x.md", "docs/img/logo.png",
                                 "docs/img/skip.tmp", "data/a.bin", "data/sub/b.bin", "data/sub/c.tmp", "platform/p.md",
                                 "platform/q.md", "build/natpy/junk.md"}) {
            write_file(dir / file, std::string(file) + "\n");
        }
        const std::string toml = "[project]\nname = \"demo\"\nversion = \"1.0\"\nreadme = \"README.md\"\n\n"
                                 "[tool.natpy]\n"
                                 "emit = \"library\"\n"
                                 "target = \"t\"\n"
                                 "docs = [\"CHANGELOG.md\", \"docs/**/*.md\", { from = \"docs/img\", include = [\"*.png\"], "
                                 "to = \"img\" }, \"README.md\"]\n"
                                 "assets = [{ from = \"data\", include = \"**\", exclude = [\"**/*.tmp\"], to = \"data\" }]\n"
                                 "[tool.natpy.variants.base]\n"
                                 "docs = [\"platform/p.md\"]\n"
                                 "[tool.natpy.variants.child]\n"
                                 "inherits = \"base\"\n"
                                 "docs = [\"platform/q.md\"]\n"
                                 "assets = [\"data/sub/b.bin\"]\n";
        const ProjectFile project = load_clean(dir, toml);
        NATPY_CHECK_EQ(dests(project.files.docs), "CHANGELOG.md|README.md|api/x.md|guide/intro.md|img/logo.png");
        NATPY_CHECK_EQ(dests(project.files.assets), "data/a.bin|data/sub/b.bin");
        NATPY_CHECK_EQ(project.files.docs[1].source, norm(dir / "README.md"));
        NATPY_CHECK_EQ(project.files.docs[3].source, norm(dir / "docs/guide/intro.md"));
        NATPY_REQUIRE(project.variants.size() == 2);
        NATPY_CHECK_EQ(dests(project.variants[0].files.docs), "p.md");
        NATPY_CHECK(project.variants[0].files.assets.empty());
        NATPY_CHECK_EQ(dests(project.variants[1].files.docs), "p.md|q.md");
        NATPY_CHECK_EQ(dests(project.variants[1].files.assets), "b.bin");
        // The umbrella's lists are not merged into a variant: the variant's payload carries only its own chain.
        const ResolvedVariant child = resolve_ok(project, "child");
        NATPY_CHECK(child.files == project.variants[1].files);
    }

    // The shape of the entries: reported while reading, before any file is looked for.
    {
        const fs::path dir = new_project("assets_shape");
        const std::string toml = kProjectTable +
                                 "[tool.natpy]\n"
                                 "emit = \"library\"\n"
                                 "docs = [\"/abs.md\", \"a/../x.md\", \"\", 5, { include = [] }, "
                                 "{ from = \"a\", to = \"../up\", include = \"*\" }, { nope = 1, include = \"*\" }, "
                                 "{ from = \"a\" }, { to = \"a:b\", include = \"*\" }]\n"
                                 "assets = \"x\"\n"
                                 "[tool.natpy.recipes.r]\n"
                                 "docs = [\"x.md\"]\n";
        const Loaded loaded = load(dir, toml);
        NATPY_CHECK(!loaded.project.has_value());
        EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "\"/abs.md\"", "'docs' pattern '/abs.md' must be relative");
        EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "\"a/../x.md\"", "must not contain '..'");
        EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "\"\", 5", "'docs' pattern must not be empty");
        EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "5,", "'docs' entries must be patterns or tables, found an integer");
        EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "[] }", "'docs' 'include' must name at least one pattern");
        EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "\"../up\"", "'docs' 'to' '../up' must not contain '..'");
        EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "nope", "unknown key 'nope' in a 'docs' entry");
        EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "{ from = \"a\" }", "a 'docs' table needs 'include'");
        EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "\"a:b\"", "'docs' 'to' 'a:b' must not contain ':'");
        EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "\"x\"\n", "'assets' must be an array");
        EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "docs = [\"x.md\"]", "'docs' is not a recipe key");
    }

    // The files: patterns that select nothing, a directory, build output, and two files at one place.
    {
        const fs::path dir = new_project("assets_files");
        for (const char* file : {"docs/a.md", "a/x.md", "b/x.md", "c/X.md", "build/natpy/junk.md", "dist/w.md"}) {
            write_file(dir / file, "x\n");
        }
        std::string toml = kProjectTable +
                           "[tool.natpy]\n"
                           "emit = \"library\"\n"
                           "docs = [\"nothing*.md\", \"docs\", { from = \"missing\", include = \"*\" }, \"build/**\", "
                           "\"a/x.md\", \"b/x.md\", { from = \"c\", include = \"X.md\" }, "
                           "{ from = \"docs\", include = \"*.md\", exclude = [\"a.md\"] }, \"dist/*.md\"]\n";
        const Loaded loaded = load(dir, toml);
        NATPY_CHECK(!loaded.project.has_value());
        EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "\"nothing*.md\"", "'docs' pattern 'nothing*.md' matches no file");
        EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "\"docs\",", "'docs' entry 'docs' is a directory; write 'docs/**'");
        EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "\"missing\"", "'docs' 'from' 'missing' is not a directory");
        EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "\"build/**\"", "selects 'build/natpy/junk.md', which is build output");
        EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "\"dist/*.md\"", "selects 'dist/w.md', which is build output");
        EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "\"b/x.md\"", "already lands as 'x.md'");
        EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "\"X.md\"", "(they differ only in case)");
        EXPECT_ERROR_AT_TEXT(loaded.diagnostics, toml, "\"*.md\", exclude", "'docs' pattern '*.md' matches no file below 'docs'");
    }

    // An application has no wheel for them: a warning, and the project still loads.
    {
        const fs::path dir = new_project("assets_app");
        write_file(dir / "notes.md", "x\n");
        const std::string toml = kProjectTable +
                                 "[tool.natpy]\n"
                                 "docs = [\"notes.md\"]\n"
                                 "main = \"app\"\n"
                                 "[tool.natpy.variants.app]\n"
                                 "assets = [\"notes.md\"]\n";
        const Loaded loaded = load(dir, toml);
        NATPY_REQUIRE(loaded.project.has_value());
        EXPECT_WARNING_AT(loaded.diagnostics, position_of(toml, "\"notes.md\"").first,
                          position_of(toml, "\"notes.md\"").second, "ship in the umbrella wheel, which only a library has");
        EXPECT_WARNING_AT(loaded.diagnostics, 9, 11, "variant 'app' builds no library");
        NATPY_CHECK(!loaded.project->files.docs.empty());
        NATPY_CHECK(loaded.project->variants[0].files == natpy::project::AssetFiles{});
    }
}

// `linkage`, `deploy`, `runtime-files` and `binary-ldflags`, and a shared variant's default output (shared-libraries.md).
void test_shared_linkage_keys() {
    const fs::path dir = new_project("shared_keys");
    const std::string head = kProjectTable + "[tool.natpy]\nmain = \"app.main\"\ntarget = \"linux-x86_64\"\n"
                             "ldflags = [\"-L/x\"]\nbinary-ldflags = [\"-Wl,-e,start\"]\n"
                             "runtime-files = [\"vendor/libz.so\"]\n";
    const ProjectFile project = load_clean(dir, head + "[tool.natpy.variants.app]\nlinkage = \"shared\"\n"
                                                       "deploy = false\n"
                                                       "[tool.natpy.variants.lib]\nemit = \"shared\"\n");
    const ResolvedVariant app = resolve_ok(project, "app");
    NATPY_CHECK_EQ(app.child.linkage, "shared");
    NATPY_CHECK(app.child.no_deploy);
    NATPY_CHECK_EQ(join(app.child.ldflags), "-L/x|-Wl,-e,start");          // a program takes binary-ldflags
    NATPY_CHECK_EQ(join(app.child.runtime_files), norm(dir / "vendor" / "libz.so"));
    NATPY_CHECK_EQ(app.flavor, "o0-shared");
    EXPECT_ROUND_TRIP(app.child);

    // A shared library never gets a program's link options, and is named as natpy names it.
    const ResolvedVariant lib = resolve_ok(project, "lib");
    NATPY_CHECK_EQ(join(lib.child.ldflags), "-L/x");
    NATPY_CHECK_EQ(lib.flavor, "o0-shared");
    NATPY_CHECK_EQ(fs::path(lib.output).filename().string(), "lib" + lib.lib_name + ".so");

    // emit = "shared" is shared whatever `linkage` a recipe sets; an unknown linkage is a type error at the value.
    const ProjectFile both =
        load_clean(dir, head + "linkage = \"static\"\n[tool.natpy.variants.lib]\nemit = \"shared\"\n");
    const ResolvedVariant inherited = resolve_ok(both, "lib");
    NATPY_CHECK_EQ(inherited.flavor, "o0-shared");
    NATPY_CHECK(!given(inherited.child, "linkage"));
    // An Android library takes the static flavor (shared-libraries.md §3f).
    const ProjectFile android = load_clean(dir, kProjectTable + "[tool.natpy]\nmain = \"app.main\"\n"
                                                "[tool.natpy.variants.lib]\nemit = \"shared\"\n"
                                                "target = \"android-arm64-v8a\"\n");
    const ResolvedVariant so = resolve_ok(android, "lib");
    NATPY_CHECK_EQ(so.flavor, "o0");
    NATPY_CHECK_EQ(fs::path(so.output).filename().string(), "lib" + so.lib_name + ".so");
    const Loaded bad = load(dir, head + "linkage = \"dynamic\"\n");
    NATPY_CHECK(describe_all(bad.diagnostics).find("'linkage' must be 'static' or 'shared'") != std::string::npos);
}

// ---------------------------------------------------------------------------------------------------------------
// What the topic tests above leave: every key with a value of the wrong type, and the rarer spellings of each value
// ---------------------------------------------------------------------------------------------------------------

// The project must be refused, with every one of `needles` among its errors.
void expect_refused(const char* file, int line, const fs::path& dir, const std::string& toml,
                    std::initializer_list<const char*> needles) {
    const Loaded loaded = load(dir, toml);
    const std::string errors = errors_of(loaded.diagnostics);
    if (loaded.project.has_value()) natpy::test::report_failure(file, line, "the project was accepted:\n" + toml);
    for (const char* needle : needles) {
        if (errors.find(needle) == std::string::npos) {
            natpy::test::report_failure(file, line, "expected \"" + std::string(needle) + "\" among:\n" + errors);
        }
    }
}
#define EXPECT_REFUSED(dir, toml, ...) expect_refused(__FILE__, __LINE__, (dir), (toml), {__VA_ARGS__})

void test_wrong_types_everywhere() {
    const fs::path dir = new_project("wrong_types");
    const auto lines = [](std::initializer_list<const char*> keys, const std::string& value) {
        std::string out;
        for (const char* key : keys) out += std::string(key) + " = " + value + "\n";
        return out;
    };
    const auto expect_each = [&](const std::string& toml, std::initializer_list<const char*> keys, const std::string& what) {
        const Loaded loaded = load(dir, toml);
        NATPY_CHECK(!loaded.project.has_value());
        const std::string errors = errors_of(loaded.diagnostics);
        for (const char* key : keys) {
            if (errors.find("'" + std::string(key) + "' " + what) == std::string::npos) {
                NATPY_CHECK_EQ(errors, "'" + std::string(key) + "' " + what);
            }
        }
    };
    const auto tool_strings = {"emit", "main", "entry-name", "output", "target", "windows-toolchain", "linkage",
                               "bundle-id", "cxx", "cc", "ar", "stdlib-flavor", "vcvars", "lib-name", "version-source",
                               "out-dir", "wheel-dir", "venv", "default-variant"};
    expect_each(kProjectTable + "[tool.natpy]\n" + lines(tool_strings, "1.5"), tool_strings, "must be a string, found a float");
    const auto tool_lists = {"source-paths", "inputs", "libs", "include-dirs", "sources", "sanitize", "backends",
                             "env-script", "cxxflags", "plain-dependencies"};
    expect_each(kProjectTable + "[tool.natpy]\n" + lines(tool_lists, "2024-01-02"), tool_lists,
                "must be an array of strings, found a date or time");
    const auto variant_strings = {"inherits", "recipe", "ci-label", "wheel-group"};
    expect_each(kProjectTable + "[tool.natpy.variants.v]\n" + lines(variant_strings, "07:32:00"), variant_strings,
                "must be a string, found a date or time");
    const auto project_strings = {"name", "version", "description", "requires-python"};
    expect_each("[project]\n" + lines(project_strings, "1979-05-27T07:32:00Z") + "[tool.natpy]\n", project_strings,
                "must be a string, found a date or time");
    const auto project_lists = {"license-files", "keywords", "classifiers", "dependencies", "dynamic"};
    expect_each("[project]\n" + lines(project_lists, "true") + "[tool.natpy]\n", project_lists,
                "must be an array of strings, found a boolean");

    // The entries of nested tables.
    EXPECT_REFUSED(dir,
                   "[project]\nname = \"demo\"\nlicense = { text = 1 }\nauthors = [{ name = 1, email = \"nobody\" }]\n"
                   "urls = { Home = 1, \"\" = \"https://x.example\", Docs = \"\" }\n[tool.natpy]\n",
                   "'text' must be a string", "'name' must be a string", "'nobody' is not a valid email address",
                   "'Home' must be a string", "url '' needs a label", "url 'Docs' needs a label");
    EXPECT_REFUSED(dir,
                   kProjectTable + "[tool.natpy]\nenv = { \"\" = \"x\" }\ndocs = [{ from = 1, include = 2 }]\n"
                                   "visual-studio = { version = true, args = 1 }\n",
                   "'' is not a valid environment variable name", "'from' must be a string",
                   "'include' must be an array of strings", "'version' must be a string", "'args' must be a string");
    EXPECT_REFUSED(dir, kProjectTable + "[tool.natpy.variants.v]\nfile-groups = [{ globs = 1 }, { globs = [\"*.py\"] }]\n",
                   "'globs' must be an array of strings", "must set at least one of 'optimize'");
    EXPECT_REFUSED(dir, kProjectTable + "[tool.natpy]\nvisual-studio = { version = \"2019\" }\n",
                   "'visual-studio.version' must be 2022, 2026 or \"auto\", found '2019'");
    for (const char* version : {"\"auto\"", "\"2022\"", "2022", "2026"}) {
        const ProjectFile project = load_clean(dir, kProjectTable + "[tool.natpy]\nvisual-studio = { version = " + version + " }\n");
        NATPY_CHECK_EQ(project.base.vs_version.value.value_or(""), replace_all(version, "\"", ""));
    }

    // Names: a label takes no character above 'z', a variant's name may hold '_' and is never empty.
    EXPECT_REFUSED(dir, kProjectTable + "[tool.natpy]\ntarget = \"a{\"\n[tool.natpy.variants.\"\"]\n",
                   "'target' must be \"host\" or a label", "variant name '' must consist of");
    EXPECT_REFUSED(dir, kProjectTable + "[tool.natpy]\ntarget = \"\"\n[tool.natpy.variants.a_b]\nrecipe = \"provider-lib:\"\n"
                                   "[tool.natpy.variants.c]\nrecipe = \"provider-lib[x]:\"\n",
                   "'target' must be \"host\" or a label", "the recipe name after ':' is empty",
                   "extras do not select recipes; write '<distribution>:<recipe>'");
    // A group whose only setting is `override-flags` is complete; [dependency-groups] is uv's, whatever it holds.
    load_clean(dir, "dependency-groups = 3\n" + kProjectTable +
                        "[tool.natpy.variants.v]\nfile-groups = [{ globs = [\"*.py\"], override-flags = [\"-O1\"] }]\n");
}

void test_project_metadata_forms() {
    const fs::path dir = new_project("metadata_forms");
    for (const char* name : {"notes.txt", "notes.markdown", "LICENSE"}) write_file(dir / name, "text\n");
    const auto with = [](const std::string& lines) { return "[project]\nname = \"demo\"\n" + lines + "\n[tool.natpy]\n"; };

    for (const char* license : {"GPL-2.0+", "DocumentRef-a:LicenseRef-b", "(MIT)", "MIT WITH Some-exception"}) {
        NATPY_CHECK_EQ(load_clean(dir, with("license = \"" + std::string(license) + "\"")).project.license_expression, license);
    }
    for (const char* license : {"(MIT", "(MIT}", "AND", "OR MIT", "WITH", "MIT WITH"}) {
        EXPECT_REFUSED(dir, with("license = \"" + std::string(license) + "\""), "must be an SPDX license expression");
    }
    for (const char* range : {"\\t>=3.12 ,\\t<4\\t", "==3.*", "~=3.1_2", "!=1!3.0+a-b "}) load_clean(dir, with("requires-python = \"" + std::string(range) + "\""));
    for (const char* range : {">=", ">=3,", ">=3/4"}) {
        EXPECT_REFUSED(dir, with("requires-python = \"" + std::string(range) + "\""), "is not a version specifier");
    }
    EXPECT_REFUSED(dir, with("description = \"a\\rb\""), "'description' must be a single line");

    NATPY_CHECK_EQ(load_clean(dir, with("readme = \"notes.txt\"")).project.readme_content_type, "text/plain");
    load_clean(dir, with("readme = { file = \"LICENSE\", content-type = \" \\ttext/plain\\t ; charset=UTF-8\" }"));
    EXPECT_REFUSED(dir, with("readme = { file = \"LICENSE\", content-type = \" ;x\" }"), "the readme content type must be");
    NATPY_CHECK_EQ(load_clean(dir, with("readme = \"notes.markdown\"")).project.readme_content_type, "text/markdown");
    const std::string outside = (g_root / "outside.md").generic_string();
    for (const std::string& readme : {std::string(), outside}) {
        EXPECT_REFUSED(dir, with("readme = \"" + readme + "\""), "must be a file inside the project directory");
    }
    NATPY_CHECK_EQ(join(load_clean(dir, with("license-files = [\"LICENSE\", \"LIC*\"]")).project.license_files), "LICENSE");
    EXPECT_REFUSED(dir, with("license-files = [\"\", \"" + outside + "\"]"), "entry '' must be relative to",
                   "outside.md' must be relative to");
}

void test_recipe_declarations() {
    const fs::path dir = new_project("recipe_declarations");
    EXPECT_REFUSED(dir, kProjectTable + "[tool.natpy.recipes.r]\nassets = [\"a\"]\nlto-cache = 3\ninherits = 4\n",
                   "'assets' is not a recipe key", "'lto-cache' must be a path or false", "'inherits' must be a string");
    EXPECT_REFUSED(dir, kProjectTable + "[tool.natpy.variants.v]\nrecipe = \"none\"\n",
                   "names unknown recipe 'none' (the project defines no recipes)");
    // A cycle is reported once, also when the checks that follow walk the same chains.
    EXPECT_REFUSED(dir,
                   "[project]\nname = \"demo\"\nversion = \"1.0+local\"\n[tool.natpy.variants.v]\ninherits = \"w\"\nrecipe = \"r\"\n"
                   "[tool.natpy.variants.w]\ninherits = \"v\"\n[tool.natpy.recipes.r]\ninherits = \"r\"\n",
                   "variants inherit each other in a cycle: v -> w -> v", "recipe 'r' inherits itself");
    // One mistake in a helper that two published recipes share is one error.
    const Loaded shared = load(dir, kProjectTable +
                                        "[tool.natpy]\nemit = \"library\"\ntarget = \"t\"\n"
                                        "[tool.natpy.recipes.base]\npublish = false\ninclude-dirs = [\"inc\"]\n"
                                        "[tool.natpy.recipes.a]\npublish = true\ninherits = \"base\"\n"
                                        "[tool.natpy.recipes.b]\ninherits = \"base\"\n");
    NATPY_CHECK_EQ(shared.diagnostics.size(), std::size_t{1});
    EXPECT_ERROR(shared.diagnostics, "the 'include-dirs' entry 'inc' must start with '${'");
    // A define a published recipe overrides stands once, and one it removes stays removed for the external parent.
    const ProjectFile project = load_clean(
        dir, "[project]\nname = \"demo\"\nversion = \"1.0\"\ndependencies = [\"provider-lib\"]\n[tool.natpy]\nemit = \"library\"\n"
             "target = \"t\"\n[tool.natpy.recipes.base]\npublish = false\ninherits = \"provider-lib:desktop\"\n"
             "defines = { A = 1, B = 1 }\n[tool.natpy.recipes.r]\ninherits = \"base\"\ndefines = { A = false, C = 2, D = true }\n"
             "section-gc = true\nenv = { A-1 = \"x\", \"A{B\" = \"y\", \"A:B\" = \"z\" }\n");
    const std::vector<PublishedRecipe> published = published_recipes(project);
    NATPY_REQUIRE(published.size() == 1);
    NATPY_CHECK_EQ(published[0].inherits, "provider-lib:desktop");
    const std::string text = render_recipe_file({"demo", "1.0", "1.12.0"}, published);
    NATPY_CHECK(text.find("[recipes.r.defines]\nA = false\nB = \"1\"\nC = \"2\"\nD = true\n") != std::string::npos);
    NATPY_CHECK(text.find("A-1 = \"x\"\n\"A{B\" = \"y\"\n\"A:B\" = \"z\"\n") != std::string::npos);
    NATPY_CHECK(text.find("section-gc = true\n") != std::string::npos);
    // The recipes of the base recipe (no variant): none.
    NATPY_CHECK(variant_recipes(project, "").empty());
}

void test_asset_rules() {
    const fs::path dir = new_project("asset_rules");
    for (const char* file : {"docs/a.md", "docs/deep/er/b.md", "docs/c\tz.md", "gen/x.bin"}) {
#if defined(_WIN32)
        if (std::string_view(file).find('\t') != std::string_view::npos) continue;
#endif
        write_file(dir / file, "x\n");
    }
    const std::string head = kProjectTable + "[tool.natpy]\nemit = \"library\"\ntarget = \"t\"\n";
    const auto files = [&](const std::string& docs) { return dests(load_clean(dir, head + "docs = " + docs + "\n").files.docs); };
    NATPY_CHECK_EQ(files("[\"./docs/a.md\"]"), "a.md");
    NATPY_CHECK_EQ(files("[{ from = \"\", to = \"\", include = [\"docs/**/*.md\"], exclude = [\"docs/deep/*/z.md\", \"docs/c*\"] }]"),
                   "docs/a.md|docs/deep/er/b.md");
    EXPECT_REFUSED(dir, head + "docs = [\"./\"]\n", "pattern './' names no file");
#if !defined(_WIN32)
    EXPECT_REFUSED(dir, head + "docs = [\"docs/c*.md\"]\n", "cannot be stored in a wheel: it contains a control character");
#endif
    // The build tree may lie elsewhere, named by an absolute path.
    EXPECT_REFUSED(dir, head + "out-dir = \"" + (dir / "gen").generic_string() + "\"\nassets = [\"gen/*.bin\"]\n",
                   "which is build output");

    // What ships nowhere is ignored with a warning: `docs`/`assets` of a program, of the project and of a variant.
    const std::string program = kProjectTable + "[tool.natpy]\nmain = \"app.main\"\ntarget = \"t\"\n";
    EXPECT_WARNING_AT(load(dir, program + "assets = [\"docs/a.md\"]\n").diagnostics, 0, 0, "they are ignored");
    for (const char* key : {"docs", "assets"}) {
        EXPECT_WARNING_AT(load(dir, program + "[tool.natpy.variants.v]\n" + key + " = [\"docs/a.md\"]\n").diagnostics, 0, 0,
                          "variant 'v' builds no library");
    }
    // An inherited list is not the variant's own to warn about, and an unpublished variant of a wheel group has a
    // payload wheel of its own.
    NATPY_CHECK_EQ(warnings_of(load(dir, head + "[tool.natpy.variants.lib]\ndocs = [\"docs/a.md\"]\n[tool.natpy.variants.app]\n"
                                               "inherits = \"lib\"\nemit = \"binary\"\nmain = \"app.main\"\n")
                                   .diagnostics),
                   "");
    const ProjectFile grouped = load_clean(dir, head + "[tool.natpy.variants.v]\nwheel-group = \"g\"\npublish = false\n"
                                                       "docs = [\"docs/a.md\"]\n");
    NATPY_CHECK_EQ(dests(grouped.variants.front().files.docs), "a.md");
}

void test_resolution_corners() {
    const fs::path dir = new_project("corners");
    const ResolveOptions listing{false, "", {}, ""};
    const std::string head = kProjectTable + "[tool.natpy]\ntarget = \"t\"\n";

    // A listing leaves what holds a variable as written and makes every other path absolute.
    ProjectFile project = load_clean(dir, head + "main = \"${NATPY_TEST_MAIN}\"\nemit = \"binary\"\nvenv = \"env\"\n"
                                                 "cxx = \"${NATPY_TEST_IN}/c++\"\ncc = \"tools/cc\"\ninputs = [\"ui\", \"..\", \"${NATPY_TEST_IN}/x\"]\nlibs = [\"/\"]\n");
    const ResolvedVariant listed = resolve_ok(project, "", {}, listing);
    NATPY_CHECK_EQ(join(listed.child.inputs), "ui|" + norm(dir.parent_path()) + "|${NATPY_TEST_IN}/x");
    NATPY_CHECK_EQ(listed.venv, norm(dir / "env"));
    NATPY_CHECK_EQ(listed.child.cxx, "${NATPY_TEST_IN}/c++");
    NATPY_CHECK_EQ(listed.child.cc, norm(dir / "tools" / "cc"));
    NATPY_CHECK_EQ(join(listed.child.lib_paths), norm(dir.root_path()));

    // Every switch in both positions, and a bundle identifier.
    project = load_clean(dir, head + "main = \"m\"\nembed-source = false\nno-stdlib = true\nnative-numbers = true\n"
                                     "noexcept-inference = false\nforward-decl-imports = false\nrtti = true\n"
                                     "line-directives = true\npch = true\ndeploy = true\nsection-gc = true\n"
                                     "bundle-id = \"org.example.lib\"\n");
    const cli::ParsedArgs child = resolve_ok(project, "").child;
    EXPECT_ROUND_TRIP(child);
    NATPY_CHECK(child.native_numbers && !child.noexcept_inference && !child.forward_decl_imports && child.rtti && child.no_stdlib);
    NATPY_CHECK_EQ(child.lib_bundle_id, "org.example.lib");
    for (const char* name : {"embed_source", "no_line_directives", "no_pch", "no_deploy", "no_section_gc"}) NATPY_CHECK(!given(child, name));
    project = load_clean(dir, head + "main = \"m\"\nbundle-id = \"not an id\"\n");
    EXPECT_ERROR(resolve(project, "").diagnostics, "'bundle-id' must be a bundle identifier");

    // -c of a program needs no entry module; --entry-name of a shared library needs a --main.
    cli::ParsedArgs args;
    args.emit = "cpp";
    args.compile_only = true;
    give(args, {"emit", "compile_only"});
    NATPY_CHECK_EQ(resolve_ok(load_clean(dir, head + "emit = \"binary\"\n"), "", args).child.emit, "cpp");
    NATPY_CHECK_EQ(resolve_ok(load_clean(dir, "[project]\nname = \"demo\"\ndynamic = [\"version\"]\n[tool.natpy]\ntarget = \"t\"\n"),
                              "", args)
                       .version,
                   "");
    project = load_clean(dir, head + "emit = \"shared\"\n");
    args = {};
    args.entry_name = "start";
    give(args, {"entry_name"});
    const Resolved ignored = resolve(project, "", args);
    EXPECT_WARNING_AT(ignored.diagnostics, 0, 0, "--entry-name is ignored by the project");
    NATPY_CHECK_EQ(warnings_of(resolve(project, "", args, listing).diagnostics), "");
    args.main_module = "app";
    give(args, {"main_module", "check"});   // a switch that was named but is off changes nothing
    NATPY_CHECK_EQ(resolve_ok(project, "", args).child.entry_name, "start");
    args = {};
    give(args, {"check"});
    NATPY_CHECK_EQ(resolve_ok(load_clean(dir, head), "", args).version, "1.0");

    // A library is named the way its target and toolchain name one.
    const auto library_name = [&](const char* emit, const char* target, const char* toolchain) {
        cli::ParsedArgs cli;
        cli.emit = emit;
        cli.target = target;
        cli.windows_toolchain = toolchain;
        give(cli, {"emit", "target", "windows_toolchain"});
        return fs::path(resolve_ok(project, "", cli).output).filename().string();
    };
    NATPY_CHECK_EQ(library_name("shared", "x86_64-pc-windows-msvc", "msvc"), "demo.dll");
    NATPY_CHECK_EQ(library_name("shared", "x86_64-pc-windows-msvc", "clang-cl"), "demo.dll");
    NATPY_CHECK_EQ(library_name("shared", "x86_64-w64-windows-gnu", "mingw"), "libdemo.dll");
    NATPY_CHECK_EQ(library_name("shared", "arm64-apple-macosx", "msvc"), "libdemo.dylib");
    NATPY_CHECK_EQ(library_name("static", "x86_64-pc-windows-msvc", "msvc"), "demo.lib");
    NATPY_CHECK_EQ(library_name("static", "x86_64-pc-windows-msvc", "clang-cl"), "demo.lib");
    NATPY_CHECK_EQ(library_name("static", "x86_64-w64-windows-gnu", "mingw"), "libdemo.a");
    NATPY_CHECK_EQ(library_name("static", "arm64-apple-macosx", "msvc"), "libdemo.a");

    // An environment inside the inputs is reported once, however many ways name it.
    fs::create_directories(dir / ".venv");
    project = load_clean(dir, head + "main = \"m\"\ninputs = [\".\"]\nvenv = \".venv\"\n");
    NATPY_CHECK_EQ(resolve(project, "").diagnostics.size(), std::size_t{1});
    fs::remove_all(dir / ".venv");

    // Payload wheels of two targets that meet in one name, and a base recipe published without any variant.
    const auto all = [&](const std::string& toml) {
        diag::DiagnosticSink sink;
        const auto variants = resolve_all_variants(load_clean(dir, toml), {}, listing, sink);
        return std::make_pair(variants.has_value(), errors_of(sink));
    };
    NATPY_CHECK(all(head).first);
    const auto clash = all(kProjectTable + "[tool.natpy.variants.a]\ntarget = \"x\"\nwheel-group = \"y-z\"\n"
                                           "[tool.natpy.variants.b]\ntarget = \"x-y\"\nwheel-group = \"z\"\n");
    NATPY_CHECK(!clash.first);
    NATPY_CHECK(clash.second.find("variants 'a' and 'b' would both be packed as 'demo-x-y-z'") != std::string::npos);
    load_clean(dir, "[project]\nname = \"demo\"\nversion = \"1.0\"\n[tool.natpy]\nversion-source = \"project\"\n");
}

void test_recipe_file_damage() {
    const fs::path dir = new_project("recipe_damage");
    const fs::path env_root = g_root / "recipe_damage_env";
    const std::string header = "[natpy-recipes]\nschema-version = 1\ndist = \"provider-lib\"\nversion = \"2.0\"\nnatpy-version = \"1.12.0\"\n";
    const auto consumer = [](const std::string& recipe) {
        return kConsumerHead + "[tool.natpy.variants.desk]\nrecipe = \"" + recipe + "\"\n";
    };
    const auto install = [](std::initializer_list<std::pair<const char*, std::string>> texts, const char* version = "2.0") {
        std::map<std::string, Installed> installed;
        for (const auto& [dist, text] : texts) {
            Installed item;
            item.text = text;
            item.version = version;
            installed[dist] = item;
        }
        return installed;
    };
    const auto expect = [&](const std::string& text, std::initializer_list<const char*> needles) {
        const Attached a = attach(dir, consumer("provider-lib:desktop"), serve(env_root, install({{"provider-lib", text}})));
        NATPY_CHECK_EQ(a.code, 1);
        for (const char* needle : needles) NATPY_CHECK(errors_of(a.sink).find(needle) != std::string::npos);
    };
    expect("natpy-recipes = 1\n", {"'natpy-recipes' must be a table"});
    expect("recipes = 1\nstray = 2\n", {"'recipes' must be a table of recipes", "unknown key 'stray' in a recipe file",
                                        "the file has no [natpy-recipes] table"});
    expect("[natpy-recipes]\nschema-version = \"1\"\ndist = 3\nother = 1\n",
           {"'schema-version' must be an integer, found a string", "'dist' must be a string", "unknown key 'other'",
            "has no 'version'"});
    expect(header + "[recipes]\n\"bad name\" = {}\nplain = 1\n[recipes.r]\nexport-ldflags = [\"-lm\"]\npublish = true\n",
           {"recipe name 'bad name' must consist of", "recipe 'plain' must be a table",
            "'export-ldflags' cannot be set in a recipe file", "'publish' is only valid in a [tool.natpy.variants.<name>]"});
    expect(header + "[recipes.r]\ncflag = [\"-g\"]\n", {"unknown key 'cflag' in recipe 'r' (did you mean 'cflags'?)"});

    // A recipe file that vanished, and one from a marker that names no version.
    const RecipeLocator vanished = [&](const std::string&) {
        RecipeLocation location;
        location.file = (env_root / "gone.toml").string();
        return location;
    };
    NATPY_CHECK(errors_of(attach(dir, consumer("provider-lib:desktop"), vanished).sink).find("cannot read the recipe file") !=
                std::string::npos);
    const std::string script = header + "[recipes.desktop]\nenv-script = [\"setup.sh\", \"arg\"]\ninclude-dirs = [\"${NATPY_TEST_IN}/inc\"]\n"
                               "target = \"t\"\n";
    Attached a = attach(dir, consumer("provider-lib:desktop"), serve(env_root, install({{"provider-lib", script}}, "")));
    NATPY_CHECK_EQ(describe_all(a.sink), "");
    NATPY_REQUIRE(a.project.external_recipes.size() == 1);
    for (const Text& text : *a.project.external_recipes[0].settings.env_script.value) NATPY_CHECK_EQ(text.pos.source, 1);
    NATPY_CHECK_EQ(variant_recipes(a.project, "desk").size(), std::size_t{1});
    NATPY_CHECK_EQ(join(resolve_ok(a.project, "desk", {}, ResolveOptions{false, "", {}, ""}).child.include_dirs),
                   "${NATPY_TEST_IN}/inc");

    // Names nobody publishes: one of an empty file, and a parent missing from the recipe's own file.
    a = attach(dir, consumer("provider-lib:desktop"), serve(env_root, install({{"provider-lib", header}})));
    NATPY_CHECK_EQ(a.code, 2);
    NATPY_CHECK(errors_of(a.sink).find("publishes no recipe 'desktop'; available: none") != std::string::npos);
    a = attach(dir, consumer("provider-lib:desktop"),
               serve(env_root, install({{"provider-lib", header + "[recipes.desktop]\ninherits = \"lost\"\n"}})));
    NATPY_CHECK_EQ(a.code, 1);
    NATPY_CHECK(errors_of(a.sink).find("inherits 'provider-lib:lost', which 'provider-lib' does not publish") != std::string::npos);
    // A recipe of one distribution that inherits itself through another of the same file.
    a = attach(dir, consumer("provider-lib:desktop"),
               serve(env_root, install({{"provider-lib", header + "[recipes.desktop]\ninherits = \"other\"\n"
                                                                  "[recipes.other]\ninherits = \"desktop\"\n"}})));
    NATPY_CHECK(errors_of(a.sink).find("recipes inherit each other in a cycle: provider-lib:desktop, provider-lib:other") !=
                std::string::npos);
    // Two distributions that build on each other's recipes without a cycle: the first is used again once it is read.
    const std::string second = replace_all(header, "provider-lib", "second-lib");
    a = attach(dir, consumer("provider-lib:desktop"),
               serve(env_root, install({{"provider-lib", header + "[recipes.desktop]\ninherits = \"second-lib:mid\"\n"
                                                                  "[recipes.root]\ntarget = \"deep\"\n"},
                                        {"second-lib", second + "[recipes.mid]\ninherits = \"provider-lib:root\"\n"}})));
    NATPY_CHECK_EQ(describe_all(a.sink), "");
    NATPY_CHECK_EQ(resolve_ok(a.project, "desk", [] {
                       cli::ParsedArgs check;
                       check.check = true;
                       check.main_module = "app";
                       give(check, {"check", "main_module"});
                       return check;
                   }()).target,
                   "deep");
    // Asked for a name that only another distribution's file could suggest.
    const std::string two = "[project]\nname = \"consumer\"\nversion = \"1.0\"\ndependencies = [\"provider-lib\", \"second-lib\"]\n"
                            "[tool.natpy]\nmain = \"app\"\n[tool.natpy.variants.a]\nrecipe = \"provider-lib:nope\"\n"
                            "[tool.natpy.variants.b]\nrecipe = \"second-lib:mid\"\n";
    a = attach(dir, two, serve(env_root, install({{"provider-lib", header + "[recipes.root]\ntarget = \"t\"\n"},
                                                  {"second-lib", second + "[recipes.mid]\ntarget = \"t\"\n"}})));
    NATPY_CHECK(errors_of(a.sink).find("publishes no recipe 'nope'; available: root\n") != std::string::npos);
}

// Files that cannot be read and directories that are gone.
void test_unreadable_places() {
    std::string error;
    NATPY_CHECK(!declares_tool_natpy((g_root / "missing.toml").string(), error));
    NATPY_CHECK(error.find("cannot read") != std::string::npos);
    // Nothing above the system's temporary directory is a project.
    NATPY_CHECK_EQ(find_project_file((g_root / "nowhere" / "").string()), "");
#if !defined(_WIN32)
    const ProjectFile project = load_clean(new_project("gone_cwd"), kProjectTable + "[tool.natpy]\ntarget = \"t\"\n");
    const fs::path before = fs::current_path();
    const fs::path gone = g_root / "gone";
    fs::create_directories(gone);
    fs::current_path(gone);
    fs::remove(gone);
    cli::ParsedArgs args;
    args.out_dir = "out";
    give(args, {"out_dir"});
    EXPECT_ERROR(resolve(project, "", args).diagnostics, "unexpected failure: ");
    NATPY_CHECK_EQ(find_project_file("."), "");
    fs::current_path(before);
#endif
}

int main() {
    // A directory of its own per run: the mingw and MSVC test legs can run at the same time on one machine.
    g_root = fs::temp_directory_path() / ("natpy_pyproject_test_" + std::to_string(std::random_device{}()));
    std::error_code ec;
    fs::remove_all(g_root, ec);

    test_discovery();
    test_shared_linkage_keys();
    test_consumer_example();
    test_stdlib_project();
    test_typo_key_position();
    test_file_forms();
    test_type_errors();
    test_malformed_documents();
    test_damaged_documents();
    test_scopes();
    test_inherits();
    test_project_metadata();
    test_project_metadata_errors();
    test_build_system_and_own_extras_warnings();
    test_precedence_matrix();
    test_cli_paths_and_emit();
    test_lowered_options();
    test_entry_name();
    test_exported_compile_settings();
    test_defines_and_env_merge();
    test_visual_studio_key();
    test_interpolation();
    test_interpolation_forms();
    test_interpolation_errors();
    test_empty_expansions();
    test_lazy_interpolation();
    test_wheel_group();
    test_duplicate_target_flavor();
    test_extras_collision();
    test_flavor_extras();
    test_host_target();
    test_objc_sources();
    test_source_globs();
    test_file_groups();
    test_paths_and_inputs();
    test_backends_and_defaults();
    test_versions();
    test_uv_sync_args();
    test_venv_outside_inputs();
    test_position_sources();
    test_recipe_tables();
    test_recipe_references();
    test_recipe_layering();
    test_recipe_publishing();
    test_recipe_file_reading();
    test_recipe_attach_errors();
    test_recipe_selection();
    test_venv_setting();
    test_docs_and_assets();
    test_wrong_types_everywhere();
    test_project_metadata_forms();
    test_recipe_declarations();
    test_asset_rules();
    test_resolution_corners();
    test_recipe_file_damage();
    test_unreadable_places();

    fs::remove_all(g_root, ec);
    return natpy::test::finish("pyproject_test");
}
