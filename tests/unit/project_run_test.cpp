// project_run_test.cpp -- project mode without a compiler (src/project/project_mode.{h,cpp} and what it is made of): how
// an invocation selects a project, the environment of a variant's children (build_environment.{h,cpp}), the check of the
// installed libraries, the children and what follows them, the wheels (project_wheels.{h,cpp}), --emit-vcxproj, git
// versions and --list-docs (installed_docs.{h,cpp}). This program is its own child natpy: started with arguments it
// writes what a natpy would, or fails the way NATPY_TEST_CHILD asks for. tests/harness/test_project_mode_e2e.py runs the
// real one.

#include <algorithm>
#include <cstdlib>
#include <filesystem>
#include <iostream>
#include <map>
#include <optional>
#include <sstream>
#include <string>
#include <vector>

#include "../../src/backend/process.h"
#include "../../src/backend/vcxproj.h"
#include "../../src/cli/args.h"
#include "../../src/cli/config.h"
#include "../../src/driver/bundle_manifest.h"
#include "../../src/driver/flavor.h"
#include "../../src/driver/native_build.h"
#include "../../src/project/build_environment.h"
#include "../../src/project/files.h"
#include "../../src/project/git_version.h"
#include "../../src/project/installed_docs.h"
#include "../../src/project/project_mode.h"
#include "../../src/project/umbrella_marker.h"
#include "test_check.h"
#include "test_files.h"

namespace fs = std::filesystem;
namespace backend = natpy::backend;
namespace cli = natpy::cli;
namespace driver = natpy::driver;
using namespace natpy::project;
using natpy::test::read;
using natpy::test::TempDir;
using natpy::test::write;

namespace {

using Words = std::vector<std::string>;

std::string g_self;   // this program

bool contains(const std::string& text, const std::string& part) { return text.find(part) != std::string::npos; }

void set_env(const char* name, const std::string& value) {
#if defined(_WIN32)
    _putenv_s(name, value.c_str());
#else
    if (value.empty()) unsetenv(name);
    else setenv(name, value.c_str(), 1);
#endif
}

cli::ParsedArgs parse(const Words& words) {
    Words storage{"natpy"};
    storage.insert(storage.end(), words.begin(), words.end());
    std::vector<char*> argv;
    for (std::string& word : storage) argv.push_back(word.data());
    const cli::ArgsResult parsed = cli::parse_args(static_cast<int>(argv.size()), argv.data());
    if (!parsed.ok) NATPY_CHECK_EQ(parsed.error_message, "");
    return parsed.args;
}

// ---------------------------------------------------------------------------------------------------------------
// The child natpy
// ---------------------------------------------------------------------------------------------------------------

int play_child(int argc, char** argv) {
    const std::string asked = env_text("NATPY_TEST_CHILD");
    const cli::ArgsResult parsed = cli::parse_args(argc, argv);
    const cli::ParsedArgs& args = parsed.args;
    if (!parsed.ok || (asked == "fail" && !args.bundle_merge) || (asked == "fail-merge" && args.bundle_merge)) return 3;
    if (args.bundle_merge) {
        const fs::path merged = fs::path(args.output) / fs::path(args.inputs.front()).filename();
        fs::create_directories(merged);
        for (const std::string& input : args.inputs) {
            if (asked != "hollow") fs::copy(input, merged, fs::copy_options::recursive | fs::copy_options::overwrite_existing);
        }
        if (asked == "locked") fs::permissions(merged / "lib", fs::perms::none);
    } else if (!args.emit_vcxproj.empty()) {
        backend::vs::Configuration config;
        config.name = args.vs_config_name;
        return backend::vs::write_project(args.emit_vcxproj, args.vs_project_name, config).empty() ? 0 : 1;
    } else if (args.check || args.compile_only || asked == "idle") {
        return 0;
    } else if (args.emit == "library") {
        write(fs::path(driver::library_bundle_dir(cli::build_config(args))) / "lib" / (args.no_gc ? "no_gc" : "gc"), "x");
    } else {
        write(args.output + (asked == "exe" ? ".exe" : ""), "program\n");
    }
    return 0;
}

// Asks the children of the runs in its scope to behave as `how` says.
struct ChildPlays {
    explicit ChildPlays(const char* how) { set_env("NATPY_TEST_CHILD", how); }
    ~ChildPlays() { set_env("NATPY_TEST_CHILD", ""); }
};

// ---------------------------------------------------------------------------------------------------------------
// Running project mode
// ---------------------------------------------------------------------------------------------------------------

struct Ran {
    int code = 0;
    std::string messages;   // the diagnostics, one per line
    std::string out, err;
};

// What `body` prints.
template <typename Body>
void capture(Ran& ran, Body&& body) {
    std::ostringstream out, err;
    std::streambuf* const cout_before = std::cout.rdbuf(out.rdbuf());
    std::streambuf* const cerr_before = std::cerr.rdbuf(err.rdbuf());
    body();
    std::cout.rdbuf(cout_before);
    std::cerr.rdbuf(cerr_before);
    ran.out = out.str();
    ran.err = err.str();
}

Ran run(const fs::path& dir, Words words, const std::string& self = g_self) {
    words.insert(words.begin(), {"--project", dir.string()});
    const cli::ParsedArgs args = parse(words);
    std::string usage_error;
    const std::optional<std::string> file = natpy::project_mode::select_project(args, usage_error);
    NATPY_CHECK_EQ(usage_error, "");
    NATPY_REQUIRE(file.has_value());
    Ran ran;
    capture(ran, [&] {
        const driver::RunResult result = natpy::project_mode::run(*file, args, cli::build_config(args), self);
        ran.code = result.exit_code;
        for (const auto& diagnostic : result.diagnostics) {
            ran.messages += std::string(natpy::diagnostics::severity_name(diagnostic.severity)) + ": " + diagnostic.message;
            if (diagnostic.span.has_value() && diagnostic.span->line.has_value()) {
                ran.messages += " @" + fs::path(diagnostic.span->file).filename().string() + ":" + std::to_string(*diagnostic.span->line);
            }
            ran.messages += "\n";
        }
    });
    return ran;
}

void expect(const char* file, int line, const Ran& ran, int code, const std::string& part) {
    if (ran.code != code || !contains(ran.messages + ran.out + ran.err, part)) {
        natpy::test::report_failure(file, line, "expected exit " + std::to_string(code) + " and \"" + part + "\", got exit " +
                                                    std::to_string(ran.code) + "\n" + ran.messages + ran.out + ran.err);
    }
}
#define EXPECT(ran, code, part) expect(__FILE__, __LINE__, (ran), (code), (part))

// A project directory with a source tree.
fs::path project(const TempDir& root, const std::string& name, const std::string& tool, const std::string& meta = "") {
    const fs::path dir = root.path() / name;
    write(dir / "src" / "app.py", "x: int = 1\n");
    write(dir / "pyproject.toml", "[project]\nname = \"" + name + "\"\n" + (contains(meta, "version") ? "" : "version = \"1.0\"\n") +
                                      meta + "[tool.natpy]\n" + tool);
    return dir;
}

const std::string kLibrary = "emit = \"library\"\ntarget = \"t1\"\n";

// ---------------------------------------------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------------------------------------------

void test_selection() {
    TempDir root;
    const fs::path natpy_dir = project(root, "natpy", "");
    const fs::path other = root.path() / "other";
    const fs::path broken = root.path() / "broken";
    const fs::path empty = root.path() / "empty";
    write(other / "pyproject.toml", "[project]\nname = \"x\"\n");
    write(broken / "pyproject.toml", "[project\n");
    fs::create_directories(empty);

    std::string error;
    Ran ran;
    const auto select = [&](const fs::path& cwd, const Words& words) {
        const fs::path before = fs::current_path();
        fs::current_path(cwd);
        std::optional<std::string> file;
        capture(ran, [&] { file = natpy::project_mode::select_project(parse(words), error); });
        fs::current_path(before);
        return file.has_value() ? fs::path(*file).parent_path().filename().string() : std::string();
    };
    // Found above the working directory when nothing names an input; another tool's file leaves the run classic.
    NATPY_CHECK_EQ(select(natpy_dir / "src", {}), "natpy");
    NATPY_CHECK_EQ(select(natpy_dir, {"app.py"}), "");
    NATPY_CHECK_EQ(select(natpy_dir, {"--bundle-merge"}), "");
    NATPY_CHECK_EQ(select(empty, {}), "");
    NATPY_CHECK_EQ(ran.err, "");
    NATPY_CHECK_EQ(select(other, {}), "");
    NATPY_CHECK(contains(ran.err, "declares no [tool.natpy] table, so it is not a NatPy project"));
    NATPY_CHECK_EQ(select(broken, {}), "");
    NATPY_CHECK(contains(ran.err, "is not valid TOML ("));
    NATPY_CHECK_EQ(error, "");
    // The options that select it.
    NATPY_CHECK_EQ(select(natpy_dir, {"--list-variants"}), "natpy");
    NATPY_CHECK_EQ(select(empty, {"--project", natpy_dir.string()}), "natpy");
    NATPY_CHECK_EQ(select(empty, {"--project", "../natpy/pyproject.toml"}), "natpy");
    const auto refused = [&](const fs::path& cwd, const Words& words, const std::string& part) {
        NATPY_CHECK_EQ(select(cwd, words), "");
        if (!contains(error, part)) NATPY_CHECK_EQ(error, part);
    };
    refused(natpy_dir, {"--variant", "v", "--bundle-merge"}, "--bundle-merge cannot be combined with project mode (--variant)");
    refused(natpy_dir, {"--emit", "wheel", "--list-variants", "app.py"},
            "project mode (--list-variants, --emit wheel) takes no input modules, found 'app.py'");
    refused(natpy_dir, {"--variant", ""}, "--variant needs the name of a variant");
    refused(natpy_dir, {"--project", "nowhere"}, "--project 'nowhere' is neither a pyproject.toml nor a directory holding one");
    refused(natpy_dir, {"--project", ""}, "--project '' is neither");
    refused(empty, {"--emit", "umbrella-wheel"}, "there is no pyproject.toml at or above");
    refused(other, {"--list-variants"}, "declares no [tool.natpy] table");
    refused(broken, {"--list-variants"}, "is not valid TOML");
}

backend::ToolchainHost host_of(backend::HostPlatform platform, std::map<std::string, std::string> variables) {
    return {platform, [variables](const char* name) {
                const auto it = variables.find(name);
                return it == variables.end() ? std::nullopt : std::optional<std::string>(it->second);
            }};
}

void test_build_environment() {
    using Host = backend::HostPlatform;
    // What a shell prints besides variables is not one.
    const std::string text = "Setting up\r\n=C:=C:\\\r\nPath=C:\\a;b=c\r\n\r\nhello world=1\nx\x01=1\nquo\"te=1\nProgramFiles(x86)=p\nlast=";
    NATPY_CHECK(parse_environment(text, Host::Windows) ==
                (EnvList{{"Path", "C:\\a;b=c"}, {"ProgramFiles(x86)", "p"}, {"last", ""}}));
    NATPY_CHECK(parse_environment("A_1=x\n1B=y\nBASH_FUNC%%=z\n\nplain\n", Host::Linux) == (EnvList{{"A_1", "x"}}));

    std::string error;
    const auto windows = capture_command({"C:\\s d\\env.bat", "x64", ""}, host_of(Host::Windows, {{"COMSPEC", "C:\\cmd.exe"}}), error);
    NATPY_REQUIRE(windows.has_value());
    NATPY_CHECK(*windows == (Words{"C:\\cmd.exe", "/d", "/s", "/c",
                                   "chcp 65001 >nul & call \"C:\\s d\\env.bat\" x64 \"\" >nul && set"}));
    NATPY_CHECK_EQ(capture_command({"a"}, host_of(Host::Windows, {}), error)->front(), "cmd");
    ResolvedVariant variant;
    variant.env_script = {"env.bat", "say \"hi\""};
    BuildEnvironment built = build_environment(variant, host_of(Host::Windows, {}), false);
    NATPY_CHECK_EQ(built.failed_key, "env-script");
    NATPY_CHECK(contains(built.error, "contains a double quote"));

    TempDir root;
    variant.work_dir = root.path().string();
    // `vcvars` needs a Visual Studio, and only Windows looks for one.
    variant.env_script.clear();
    variant.vcvars = "x64";
    variant.env = {{"A", "1"}, {"a", "2"}};
    built = build_environment(variant, host_of(Host::Linux, {}), false);
    NATPY_CHECK(built.variables == (EnvList{{"A", "1"}, {"a", "2"}}));
    const std::string program_files = (root.path() / "none").string();
    built = build_environment(variant, host_of(Host::Windows, {{"ProgramFiles(x86)", program_files}}), false);
    NATPY_CHECK_EQ(built.failed_key, "vcvars");
    NATPY_CHECK(contains(built.error, "vswhere found no Visual Studio"));
#if !defined(_WIN32)
    const auto script = [&](const std::string& name, const std::string& body) {
        const fs::path path = root.path() / name;
        write(path, "#!/bin/sh\n" + body);
        fs::permissions(path, fs::perms::owner_all);
        return path.string();
    };
    // A Windows of shell scripts: vswhere finds an installation, whose vcvarsall.bat cmd.exe runs.
    const fs::path vs = root.path() / "vs";
    const auto windows_with = [&](const std::string& files, const std::string& comspec) {
        script(files + "/Microsoft Visual Studio/Installer/vswhere.exe", "echo '" + vs.string() + "'\n");
        return host_of(Host::Windows, {{"ProgramFiles(x86)", (root.path() / files).string()}, {"COMSPEC", comspec}, {"SAME", "1"}});
    };
    const std::string cmd = script("cmd", "printf 'SAME=1\\r\\nPath=new\\r\\nVC=on\\r\\n'\n");
    built = build_environment(variant, windows_with("pf1", cmd), false);
    NATPY_CHECK(contains(built.error, "has no VC\\Auxiliary\\Build\\vcvarsall.bat"));
    write(vs / "VC" / "Auxiliary" / "Build" / "vcvarsall.bat", "");
    variant.env = {{"PATH", "mine"}, {"XC", "2"}};
    built = build_environment(variant, windows_with("pf2", cmd), false);
    NATPY_CHECK_EQ(built.error, "");
    NATPY_CHECK(built.variables == (EnvList{{"Path", "mine"}, {"VC", "on"}, {"XC", "2"}}));
    built = build_environment(variant, windows_with("pf3", script("cmd1", "exit 1\n")), false);
    NATPY_CHECK_EQ(built.failed_key, "vcvars");

    // env-script on this host.
    const backend::ToolchainHost here = backend::this_host();
    variant.vcvars.clear();
    variant.env = {{"FROM_TABLE", "$x"}};
    variant.env_script = {script("env.sh", "export NATPY_TEST_ARG=$1; echo noise\n"), "a b"};
    built = build_environment(variant, here, false);
    NATPY_CHECK(std::find(built.variables.begin(), built.variables.end(), std::pair<std::string, std::string>("NATPY_TEST_ARG", "a b")) !=
                built.variables.end());
    NATPY_CHECK_EQ(built.variables.back().first, "FROM_TABLE");
    const auto fails = [&](const std::string& body, const std::string& part) {
        variant.env_script = {script("bad.sh", body)};
        built = build_environment(variant, here, false);
        NATPY_CHECK_EQ(built.failed_key, "env-script");
        if (!contains(built.error, part)) NATPY_CHECK_EQ(built.error, part);
    };
    fails("exit 4\n", "exited with code 4");
    NATPY_CHECK(!contains(built.error, "command failed"));
    fails("echo no SDK >&2; exit 4\n", "exited with code 4:\nno SDK");
    fails("head -c 4000 /dev/zero | tr '\\0' z >&2; exit 1\n", ":\n...zzz");
    fails("env() { :; }\n", "printed no environment");
    variant.work_dir = (root.path() / "gone").string();
    fails("", "cannot run ");
#endif
}

void test_children() {
    TempDir root;
    const std::string program = "main = \"app\"\ntarget = \"host\"\n";
    const fs::path app = project(root, "app", program);
    Ran ran = run(app, {});
    EXPECT(ran, 0, "wrote ");
    NATPY_CHECK(fs::is_regular_file(app / "build" / "natpy" / "default" / "gc" / "natpy.rsp"));
    ran = run(app, {"--error-format", "json"});
    EXPECT(ran, 0, "{\"type\":\"artifact\",\"kind\":\"binary\",\"path\":");
    EXPECT(run(app, {"--check"}), 0, "");
    NATPY_CHECK_EQ(run(app, {"-c"}).err, "");
    ran = run(app, {"-v", "--color", "off", "--out-dir", (root.path() / "o").string()});
    EXPECT(ran, 0, "running: ");
    // A path with `\\` is quoted in the log.
    NATPY_CHECK(contains(ran.err, "--color off @") || contains(ran.err, "--color off '@"));
    {
        const ChildPlays play("exe");
        EXPECT(run(app, {"-o", (root.path() / "bin" / "tool").string()}), 0, "tool.exe");
    }

    {
        const ChildPlays play("idle");
        EXPECT(run(app, {"--variant", "default", "-o", (root.path() / "bin" / "none").string()}), 0, "none");
    }

    // A child that fails, one that cannot start, and places that cannot be written.
    {
        const ChildPlays play("fail");
        EXPECT(run(app, {}), 3, "variant default backend gc failed (exit 3); replay: natpy @");
        ran = run(app, {"--error-format", "json"});
        EXPECT(ran, 3, "note: variant default backend gc failed (exit 3)");
        NATPY_CHECK_EQ(ran.err, "");
    }
    EXPECT(run(app, {}, (root.path() / "no-natpy").string()), 4, "cannot start the child natpy ");
    write(root.path() / "file", "");
    EXPECT(run(app, {"--out-dir", (root.path() / "file").string()}), 1, "cannot create ");
    fs::create_directories(root.path() / "o2" / "default" / "gc" / "natpy.rsp");
    EXPECT(run(app, {"--out-dir", (root.path() / "o2").string()}), 1, "cannot write ");

    // A shared library is reported per backend, the no_gc one under its own name; a base recipe picks its environment.
    const fs::path shared = project(root, "sha", "emit = \"shared\"\ntarget = \"host\"\nbackends = [\"no_gc\"]\nenv = { A = \"1\" }\n");
    ran = run(shared, {"-v"});
    EXPECT(ran, 0, "_no_gc.");
    NATPY_CHECK(contains(ran.err, "  env A=1"));
    EXPECT(run(shared, {"--error-format", "json", "--variant", "default"}), 0, "\"kind\":\"shared\"");
    EXPECT(run(project(root, "shgc", "emit = \"shared\"\ntarget = \"host\"\n"), {}), 0, "shgc.");

    // What the project itself gets wrong.
    EXPECT(run(project(root, "bad", "stray = 1\n"), {}), 2, "unknown key 'stray'");
    const std::string two = program + "[tool.natpy.variants.a]\n[tool.natpy.variants.b]\n";
    EXPECT(run(project(root, "two", two), {}), 2, "several variants (a, b) but no 'default-variant'");
    EXPECT(run(app, {"--variant", "x"}), 2, "unknown variant 'x'");
    EXPECT(run(app, {"--emit", "wheel"}), 2, "--emit wheel needs a library variant, but variant 'default' is a binary");
    EXPECT(run(project(root, "two", two), {"--variant", "b", "--emit", "wheel"}), 2, "variant 'b' is a binary");
    EXPECT(run(project(root, "venv", program + "venv = \"${NATPY_TEST_UNSET}\"\n"), {}), 2, "undefined variable");
    const fs::path script = project(root, "script", program + "env-script = [\"no-such-script\"]\n");
    EXPECT(run(script, {}), 2, "env-script: ");
#if !defined(_WIN32)
    const fs::path vcvars = project(root, "vcvars", program + "vcvars = \"x64\"\n");
    EXPECT(run(vcvars, {}), 0, "'vcvars' only applies on Windows");
#endif
}

void test_library_bundles() {
    TempDir root;
    const fs::path lib = project(root, "lib", kLibrary);
    const fs::path tree = lib / "build" / "natpy" / "default";
    write(tree / "gc" / "lib-0.9+o0.natpylib" / "old", "");
    write(tree / "lib-1.0+o0.natpylib" / "old", "");
    Ran ran = run(lib, {"--no-stdlib"});
    EXPECT(ran, 0, "wrote ");
    const fs::path merged = tree / "lib-1.0+o0.natpylib";
    NATPY_CHECK(fs::exists(merged / "lib" / "gc") && fs::exists(merged / "lib" / "no_gc") && !fs::exists(merged / "old"));
    NATPY_CHECK(!fs::exists(tree / "gc" / "lib-0.9+o0.natpylib"));
    EXPECT(run(lib, {"--no-stdlib", "-v", "--error-format", "json"}), 0, "\"kind\":\"bundle\"");
    EXPECT(run(lib, {"--no-stdlib", "--check"}), 0, "");

    // The wheel, whose version an index has to take.
    ran = run(lib, {"--no-stdlib", "--emit", "wheel", "--lib-version", "1.0+dev"});
    EXPECT(ran, 0, "the version '1.0+dev' has a local segment");
    NATPY_CHECK(fs::exists(lib / "dist" / "lib_t1_o0-1.0+dev-py3-none-any.whl"));
    EXPECT(run(lib, {"--no-stdlib", "--emit", "wheel", "--check"}), 0, "");
    write(root.path() / "file", "");
    EXPECT(run(lib, {"--no-stdlib", "--emit", "wheel", "-o", (root.path() / "file").string()}), 1, "error: ");
    const auto playing = [&](const char* how, const Words& words, int code, const std::string& part) {
        const ChildPlays play(how);
        EXPECT(run(lib, words), code, part);
    };
    playing("idle", {"--no-stdlib"}, 1, "backend gc of variant default did not produce ");
    playing("fail-merge", {"--no-stdlib"}, 3, "variant default failed to merge its backends (exit 3)");
    playing("fail-merge", {"--no-stdlib", "--emit", "wheel"}, 3, "failed to merge");
    playing("hollow", {"--no-stdlib", "--emit", "wheel"}, 1, "holds no files");
#if !defined(_WIN32)
    // A bundle that cannot be replaced, and one that cannot be read.
    playing("locked", {"--no-stdlib", "--emit", "wheel"}, 1, "cannot read the bundle ");
    fs::permissions(merged / "lib", fs::perms::owner_all);
    fs::permissions(tree, fs::perms::owner_read | fs::perms::owner_exec);
    EXPECT(run(lib, {"--no-stdlib"}), 1, "cannot remove the stale bundle ");
    fs::permissions(tree, fs::perms::owner_all);
    // Neither may one of a backend's survive, nor a directory that cannot tell.
    write(tree / "gc" / "lib-0.9+o0.natpylib" / "old", "");
    fs::permissions(tree / "gc" / "lib-0.9+o0.natpylib", fs::perms::owner_read | fs::perms::owner_exec);
    EXPECT(run(lib, {"--no-stdlib"}), 1, "cannot remove the stale bundle ");
    fs::permissions(tree / "gc" / "lib-0.9+o0.natpylib", fs::perms::owner_all);
    fs::permissions(tree / "gc", fs::perms::owner_write | fs::perms::owner_exec);
    EXPECT(run(lib, {"--no-stdlib"}), 1, "cannot read ");
    fs::permissions(tree / "gc", fs::perms::owner_all);
#endif

    // The variants of a wheel group are built together, whichever of them is asked for.
    const std::string group = "emit = \"library\"\nno-stdlib = true\n[tool.natpy.variants.a]\ntarget = \"t1\"\nwheel-group = \"g\"\n"
                              "[tool.natpy.variants.b]\ninherits = \"a\"\noptimize = 3\n"
                              "[tool.natpy.variants.other]\ninherits = \"a\"\ntarget = \"t2\"\n"
                              "[tool.natpy.variants.program]\ninherits = \"a\"\nemit = \"binary\"\nmain = \"app\"\n"
                              "[tool.natpy.variants.alone]\ninherits = \"a\"\npublish = false\n";
    const fs::path grouped = project(root, "grouped", group);
    const Words wheel = {"--emit", "wheel", "--variant", "b"};
    EXPECT(run(grouped, wheel), 0, "grouped_t1_g-1.0-py3-none-any.whl");
    NATPY_CHECK(fs::exists(grouped / "build" / "natpy" / "a") && !fs::exists(grouped / "build" / "natpy" / "other"));
    EXPECT(run(grouped, {"--emit", "wheel", "--variant", "alone"}), 0, "grouped_t1_o0-1.0-py3-none-any.whl");
    EXPECT(run(grouped, {"--emit", "wheel", "--variant", "b", "--check"}), 0, "");
    EXPECT(run(grouped, {"--emit", "wheel", "--variant", "b", "-O", "3"}), 2, "both build flavor 'o3'");
    {
        const ChildPlays play("fail");
        EXPECT(run(grouped, wheel), 3, "failed (exit 3)");
    }
    const std::string untargeted = "emit = \"library\"\nno-stdlib = true\n[tool.natpy.variants.a]\ntarget = \"t1\"\nwheel-group = \"g\"\n";
    EXPECT(run(project(root, "g2", untargeted + "[tool.natpy.variants.b]\nwheel-group = \"g\"\n"),
               {"--emit", "wheel", "--variant", "a"}),
           2, "no target for variant 'b'");
    EXPECT(run(project(root, "g3", untargeted + "[tool.natpy.variants.b]\ninherits = \"a\"\noptimize = 2\ncxxflags = [\"${NATPY_TEST_UNSET}\"]\n"),
               {"--emit", "wheel", "--variant", "a"}),
           2, "undefined variable");
}

// Writes a bundle `scan_bundle_dir` accepts.
void install_bundle(const fs::path& dir, const std::string& name, const std::string& distribution) {
    driver::BundleManifest manifest;
    manifest.name = name;
    manifest.version = "1.0";
    manifest.flavor = "o0";
    manifest.distribution = distribution;
    write(dir / (name + "-1.0+o0.natpylib") / driver::kBundleManifestFile, driver::manifest_text(manifest));
}

void test_installed_libraries() {
    TempDir root;
    const std::string deps = "dependencies = [\"Dep.Lib>=1\", \"dep-lib\", \"numpy\"]\n";
    const std::string tool = "main = \"app\"\ntarget = \"t1\"\nplain-dependencies = [\"numpy\"]\n";
    const fs::path app = project(root, "app", tool, deps);
    const fs::path venv = app / ".venv";
    EXPECT(run(app, {}), 1, "dep-lib is not installed (or not a NatPy library): no virtual environment was found");
    fs::create_directories(venv);
    EXPECT(run(app, {}), 1, "dep-lib is not installed (or not a NatPy library): run `uv sync`");
    const fs::path marker_file = venv / "lib" / "natpy" / "dists" / "dep-lib.json";
    write(marker_file, "{");
    EXPECT(run(app, {}), 1, "is not a valid marker: ");
#if !defined(_WIN32)
    fs::permissions(marker_file, fs::perms::none);
    EXPECT(run(app, {}), 1, "cannot read '");
    fs::permissions(marker_file, fs::perms::owner_all);
#endif
    UmbrellaMarker marker;
    marker.dist = "dep-lib";
    write(marker_file, render_marker(marker));
    EXPECT(run(app, {}), 1, "dep-lib[t1] is not available: dep-lib publishes no target but not 't1'");
    marker.version = "2.0";
    marker.lib_name = "dep";
    marker.targets = {{"t2", "t2", {"o0"}, {"x"}}, {"t1", "t1", {}, {}}};
    write(marker_file, render_marker(marker));
    EXPECT(run(app, {"--target", "t3"}), 1, "dep-lib 2.0 publishes t2, t1 but not 't3'");
    EXPECT(run(app, {}), 1, "but no bundle of it is in ");
    marker.targets[1].flavors = {"o2", "o3"};
    write(marker_file, render_marker(marker));
    EXPECT(run(app, {}), 1, "dep-lib[t1] is not available at flavor 'o0': dep-lib 2.0 publishes 't1' at o2, o3, but not o0");
    EXPECT(run(app, {"--lib-flavor", "other=o3"}), 1, "is not available at flavor 'o0'");
    EXPECT(run(app, {"--lib-flavor", "o3"}), 1, "add dep-lib[t1] to your dependencies and run `uv sync`");
    write(app / "pyproject.toml", read(app / "pyproject.toml") + "[project.optional-dependencies]\nt1 = []\n");
    EXPECT(run(app, {"--lib-flavor", "dep=o3"}), 1, "run `uv sync --extra t1`");
    const fs::path bundles = venv / "lib" / "natpy" / "bundles" / "t1";
    install_bundle(bundles, "renamed", "Dep_Lib");
    EXPECT(run(app, {"--lib-flavor", "dep=o3"}), 0, "wrote ");
    fs::remove_all(bundles);
    install_bundle(bundles, "dep", "");
    EXPECT(run(app, {"--lib-flavor", "dep=o3"}), 0, "wrote ");

    // The stdlib, once the environment holds its marker, unless something serves the target.
    marker.lib_name = "natpy_stdlib";
    write(venv / "lib" / "natpy" / "dists" / "natpy-stdlib.json", render_marker(marker));
    const Words flavored = {"--lib-flavor", "dep=o3"};
    const auto with = [&](const Words& more) {
        Words words = flavored;
        words.insert(words.end(), more.begin(), more.end());
        return run(app, words);
    };
    EXPECT(with({}), 1, "natpy-compiler[t1] is not available at flavor 'o0'");
    EXPECT(with({"--stdlib-flavor", "o2"}), 1, "natpy-compiler[t1] is not installed: ");
    EXPECT(with({"--no-stdlib"}), 0, "wrote ");
    install_bundle(root.path() / "search", "natpy_stdlib", "");
    EXPECT(with({"--lib-search", (root.path() / "none").string(), "--lib-search", (root.path() / "search").string()}), 0, "wrote ");
    install_bundle(bundles, "natpy_stdlib", "");
    EXPECT(with({}), 0, "wrote ");
    const fs::path hosted = project(root, "hosted", "main = \"app\"\ntarget = \"host\"\n");
    EXPECT(run(hosted, {"--venv", venv.string()}), 0, "wrote ");

    // The recipes a distribution publishes.
    const std::string consumer = "main = \"app\"\ntarget = \"t1\"\n[tool.natpy.variants.v]\nrecipe = \"dep-lib:r\"\n";
    const fs::path user = project(root, "user", consumer, "dependencies = [\"dep-lib\"]\n");
    const Words in_venv = {"--venv", venv.string(), "--lib-flavor", "dep=o3"};
    EXPECT(run(user, {}), 1, "the recipes of 'dep-lib' are read from the project's virtual environment, but none was found");
    EXPECT(run(user, in_venv), 1, "dep-lib 2.0 publishes no recipes");
    marker.lib_name = "dep";
    marker.recipes = {"r"};
    write(marker_file, render_marker(marker));
    EXPECT(run(user, in_venv), 1, "dep-lib.toml' is missing");
    const fs::path recipes = venv / "lib" / "natpy" / "recipes" / "dep-lib.toml";
    const std::string header = "[natpy-recipes]\nschema-version = 1\ndist = \"dep-lib\"\nversion = \"2.0\"\nnatpy-version = \"1\"\n[recipes.r]\n";
    write(recipes, header + "section-gc = false\nenv-script = [\"no-such-script\"]\n");
    Ran ran = run(user, in_venv);
    EXPECT(ran, 2, "error: env-script: ");
    NATPY_CHECK(contains(ran.messages, "@dep-lib.toml:8"));
    NATPY_CHECK(contains(ran.messages, "note: the recipe 'dep-lib:r' is inherited by variant 'v' @pyproject.toml:"));
    write(recipes, header + "section-gc = false\n");
    EXPECT(run(user, {"-v", "--venv", venv.string(), "--lib-flavor", "dep=o3"}), 0, "recipe dep-lib:r 2.0 from ");
    EXPECT(run(user, {"--list-variants", "--venv", venv.string()}), 0, "\"recipes\":[{\"dist\":\"dep-lib\",\"name\":\"r\",\"version\":\"2.0\"}]");
    write(marker_file, "{");
    EXPECT(run(user, in_venv), 1, "is not a valid marker");
    fs::remove(marker_file);
    EXPECT(run(user, in_venv), 1, "dep-lib is not installed: run `uv sync`");
    const std::string own = "main = \"app\"\ntarget = \"t1\"\n[tool.natpy.recipes.mine]\nenv-script = [\"no-such-script\"]\n"
                            "[tool.natpy.variants.v]\nrecipe = \"mine\"\n";
    const fs::path local = project(root, "local", own);
    EXPECT(run(local, {}), 2, "@pyproject.toml:8");
    write(local / "pyproject.toml", read(local / "pyproject.toml") + "env-script = [\"no-such-script\"]\n");
    ran = run(local, {});
    EXPECT(ran, 2, "@pyproject.toml:11");
    NATPY_CHECK(!contains(ran.messages, "note: "));
    const fs::path chained = project(root, "chained", "main = \"app\"\ntarget = \"t1\"\n[tool.natpy.recipes.top]\n[tool.natpy.recipes.mine]\n"
                                                     "inherits = \"top\"\n[tool.natpy.variants.v]\nrecipe = \"mine\"\n");
    EXPECT(run(chained, {"-v", "--check"}), 0, "recipe mine from ");
    EXPECT(run(chained, {"--list-variants"}), 0, "\"name\":\"top\",\"version\":\"\"},{");
    EXPECT(run(project(root, "v2", "main = \"app\"\ntarget = \"t1\"\nvenv = \"${NATPY_TEST_UNSET}\"\n[tool.natpy.variants.v]\n"
                                   "recipe = \"natpy-stdlib:r\"\n"),
               {}),
           2, "undefined variable");
}

void test_listing_and_umbrella() {
    TempDir root;
    const fs::path mixed = project(root, "mixed",
                                   "[tool.natpy.ci]\ndefault-label = \"mac\"\nindex-url = \"https://i.example\"\n"
                                   "[tool.natpy.variants.app]\nemit = \"shared\"\ntarget = \"t1\"\n"
                                   "[tool.natpy.variants.lib]\ntarget = \"t1\"\n"
                                   "[tool.natpy.variants.alone]\ntarget = \"t2\"\npublish = false\n");
    Ran ran = run(mixed, {"--list-variants"});
    EXPECT(ran, 0, "\"umbrella_wheel\":\"mixed-1.0-py3-none-any.whl\"");
    for (const char* part : {"\"default_variant\":null", "\"emit\":\"library\",\"lib_name\":\"mixed\"", "\"extras\":[\"t1\"]",
                             "\"index_url\":\"https://i.example\",\"publish_url\":null", "\"publish\":false", "\"linkage\":\"shared\""}) {
        if (!contains(ran.out, part)) NATPY_CHECK_EQ(ran.out, part);
    }
    EXPECT(run(project(root, "app", "main = \"app\"\ntarget = \"t1\"\n"), {"--list-variants"}), 0, "\"emit\":\"binary\"");
    EXPECT(run(project(root, "exe", "emit = \"binary\"\nmain = \"app\"\ntarget = \"t1\"\n"), {"--list-variants"}), 0,
           "\"umbrella_wheel\":\"\"");
    EXPECT(run(project(root, "none", ""), {"--list-variants"}), 2, "no target for the project");
    // A warning about the version goes to stderr; stdout holds the document alone.
    const fs::path dynamic = project(root, "dyn", kLibrary, "dynamic = [\"version\"]\n");
    EXPECT(run(dynamic, {"--list-variants"}), 2, "the version of the library is dynamic");
    EXPECT(run(dynamic, {"--list-variants", "--check"}), 0, "\"umbrella_wheel\":\"\"");

    EXPECT(run(project(root, "none", ""), {"--emit", "umbrella-wheel"}), 2, "no target for the project");
    EXPECT(run(root.path() / "app", {"--emit", "umbrella-wheel"}), 2, "no variant has emit = \"library\"");
    EXPECT(run(mixed, {"--emit", "umbrella-wheel", "--check"}), 0, "");
    NATPY_CHECK(!fs::exists(mixed / "dist"));
    ran = run(mixed, {"--emit", "umbrella-wheel", "--lib-version", "2.0+x"});
    EXPECT(ran, 0, "publish a release version (a tag)\n");
    write(root.path() / "file", "");
    EXPECT(run(mixed, {"--emit", "umbrella-wheel", "-o", (root.path() / "file").string()}), 1, "error: ");

    // Everything an umbrella carries; the requirements are stored uncompressed enough to read only through the marker,
    // so the metadata is checked by package_test and by the end-to-end script.
    const fs::path full = project(
        root, "full",
        "plain-dependencies = [\"numpy\"]\ndocs = [\"guide.md\"]\nassets = [\"logo.png\"]\n"
        "[tool.natpy.recipes.r]\nsection-gc = false\n[tool.natpy.variants.a]\ntarget = \"t1\"\n"
        "[tool.natpy.variants.b]\ntarget = \"t1\"\noptimize = 3\nno-stdlib = true\n",
        "description = \"All of it\"\nreadme = \"README.md\"\nlicense-files = [\"LICENSE\"]\ndependencies = [\"dep>=1\", \"numpy\"]\n"
        "optional-dependencies = { t1 = [\"extra1\"], dev = [\"pytest\"] }\n");
    write(full / "guide.md", "g");
    write(full / "logo.png", "l");
    write(full / "LICENSE", "MIT");
    EXPECT(run(full, {"--emit", "umbrella-wheel"}), 2, "readme file 'README.md' does not exist");
    write(full / "README.md", "# Full\n");
    ran = run(full, {"--emit", "umbrella-wheel", "--error-format", "json"});
    EXPECT(ran, 0, "\"kind\":\"wheel\"");
    EXPECT(run(full, {"--list-variants"}), 0, "\"recipes\":[\"r\"]}");
#if !defined(_WIN32)
    fs::permissions(full / "README.md", fs::perms::none);
    EXPECT(run(full, {"--emit", "umbrella-wheel"}), 2, "cannot read the readme 'README.md'");
#endif
    // No published library, and none that uses the stdlib.
    EXPECT(run(project(root, "quiet", kLibrary + "no-stdlib = true\n[tool.natpy.variants.v]\npublish = false\n"),
               {"--emit", "umbrella-wheel"}),
           0, "quiet-1.0-py3-none-any.whl");
    EXPECT(run(root.path() / "quiet", {"--emit", "umbrella-wheel", "--check"}), 0, "");
    EXPECT(run(project(root, "hushed", kLibrary + "[tool.natpy.variants.v]\npublish = false\nwheel-group = \"g\"\n"),
               {"--emit", "umbrella-wheel"}),
           0, "hushed-1.0-py3-none-any.whl");
    EXPECT(run(project(root, "pair", kLibrary + "[tool.natpy.variants.a]\nwheel-group = \"g\"\n[tool.natpy.variants.b]\n"
                                                "inherits = \"a\"\noptimize = 3\n",
                       "description = \"Both of them\"\n"),
               {"--emit", "umbrella-wheel"}),
           0, "pair-1.0-py3-none-any.whl");
    EXPECT(run(root.path() / "pair", {"--emit", "wheel", "--variant", "a"}), 0, "wrote ");
}

void test_visual_studio() {
    TempDir root;
    const std::string base = "main = \"app\"\ntarget = \"x86_64-pc-windows-msvc\"\n";
    const fs::path dir = project(root, "game",
                                 base + "[tool.natpy.variants.msvc]\nwindows-toolchain = \"msvc\"\nenv = { SDK = \"1\" }\n"
                                        "visual-studio = { version = 2022, platform = \"x64\", args = \"-w\", env = { DBG = \"2\" }, "
                                        "game-config = \"g.config\", gdk-edition = \"240600\", working-dir = \"data\" }\n"
                                        "[tool.natpy.variants.lib]\nemit = \"library\"\nwindows-toolchain = \"clang-cl\"\nno-stdlib = true\n"
                                        "[tool.natpy.variants.mingw]\n");
    const fs::path out = root.path() / "vs";
    Ran ran = run(dir, {"--emit-vcxproj", out.string(), "--vs-debug-env", "MORE=3"});
    EXPECT(ran, 0, "game.vcxproj");
    for (const char* config : {"msvc", "lib-gc", "lib-no_gc"}) {
        NATPY_CHECK(fs::exists(out / "natpy" / (std::string(config) + ".json")));
        NATPY_CHECK(contains(read(out / "natpy" / (std::string(config) + ".regen.rsp")), "--vs-backend"));
    }
    const std::string rsp = read(dir / "build" / "natpy" / "msvc" / "gc" / "natpy.rsp");
    for (const char* part : {"--vs-version\n2022", "--vs-platform\nx64", "-w", "SDK=1", "DBG=2", "MORE=3", "g.config", "240600", "data"}) {
        if (!contains(rsp, part)) NATPY_CHECK_EQ(rsp, part);
    }
    // One configuration again, as the project's own build asks for it; the command line wins over the project.
    EXPECT(run(dir, {"--emit-vcxproj", out.string(), "--variant", "lib", "--vs-backend", "no_gc", "--vs-version", "2026"}), 0,
           "game.vcxproj");
    NATPY_CHECK(contains(read(dir / "build" / "natpy" / "lib" / "no_gc" / "natpy.rsp"), "2026"));

    EXPECT(run(dir, {"--emit-vcxproj", out.string(), "--vs-backend", "gc"}), 0, "game.vcxproj");
    EXPECT(run(dir, {"--emit-vcxproj", out.string(), "--emit", "wheel"}), 2, "cannot be combined with --emit wheel");
    EXPECT(run(dir, {"--emit-vcxproj", out.string(), "--variant", "mingw"}), 2, "variant 'mingw' does not build with MSVC or clang-cl");
    EXPECT(run(dir, {"--emit-vcxproj", out.string(), "--variant", "none"}), 2, "unknown variant");
    const fs::path plain = project(root, "plain", base);
    EXPECT(run(plain, {"--emit-vcxproj", out.string()}), 2, "no variant builds with MSVC or clang-cl");
    EXPECT(run(plain, {"--emit-vcxproj", out.string(), "--variant", "default"}), 2, "variant 'default' does not build with MSVC");
    write(plain / "pyproject.toml", read(plain / "pyproject.toml") + "windows-toolchain = \"msvc\"\n");
    EXPECT(run(plain, {"--emit-vcxproj", (root.path() / "vs2").string()}), 0, "plain.vcxproj");
    // Places and children that fail.
    write(root.path() / "file", "");
    EXPECT(run(plain, {"--emit-vcxproj", (root.path() / "file").string()}), 1, "failed (exit 1)");
    fs::create_directories(root.path() / "vs3" / "natpy" / "default.regen.rsp");
    EXPECT(run(plain, {"--emit-vcxproj", (root.path() / "vs3").string()}), 1, "default.regen.rsp: ");  // and why
    fs::create_directories(root.path() / "vs4" / "plain.vcxproj");
    EXPECT(run(plain, {"--emit-vcxproj", (root.path() / "vs4").string()}), 1, "failed (exit 1)");
    const fs::path needy = project(root, "needy", base + "windows-toolchain = \"msvc\"\n", "dependencies = [\"dep\"]\n");
    EXPECT(run(needy, {"--emit-vcxproj", out.string()}), 1, "dep is not installed");
    const fs::path scripted = project(root, "scripted", base + "windows-toolchain = \"msvc\"\nenv-script = [\"no-such-script\"]\n");
    EXPECT(run(scripted, {"--emit-vcxproj", out.string()}), 2, "env-script: ");
}

void test_git_versions() {
#if !defined(_WIN32)
    // A `git` that answers what each case needs.
    TempDir root;
    const std::string path = env_text("PATH");
    const auto describe = [&](const std::string& body, std::string& error, std::string& warning) {
        const fs::path git = root.path() / "git";
        write(git, "#!/bin/sh\n" + body);
        fs::permissions(git, fs::perms::owner_all);
        set_env("PATH", root.path().string() + ":" + path);
        const std::optional<std::string> version = git_describe_version(root.path().string(), false, error, warning);
        set_env("PATH", path);
        return version.value_or("");
    };
    std::string error, warning;
    NATPY_CHECK_EQ(describe("echo 'warning: slow'\necho ' v1.2 '\necho 'hint: x'\necho\n", error, warning), "1.2");
    NATPY_CHECK_EQ(describe("printf v1.2-3-gabc1234", error, warning), "1.2.post3+gabc1234");
    NATPY_CHECK_EQ(error + warning, "");
    NATPY_CHECK_EQ(describe("echo abc1234\n", error, warning), "0+gabc1234");
    NATPY_CHECK(contains(warning, "no tag is reachable"));
    NATPY_CHECK_EQ(describe("exit 0\n", error, warning), "");
    NATPY_CHECK(contains(error, "git describe printed nothing"));
    describe("echo nightly\n", error, warning);
    NATPY_CHECK(contains(error, "cannot be a version"));
    describe("exit 128\n", error, warning);
    NATPY_CHECK(error.ends_with("(exit 128)"));
    describe("echo 'fatal: not a git repository'; exit 128\n", error, warning);
    NATPY_CHECK(error.ends_with("(exit 128): fatal: not a git repository"));
    set_env("PATH", (root.path() / "none").string());
    NATPY_CHECK(!git_describe_version(root.path().string(), false, error, warning).has_value());
    set_env("PATH", path);
    NATPY_CHECK(contains(error, "needs git on PATH"));

    // One answer serves every variant, and its warning is given once.
    const fs::path lib = project(root, "gitlib",
                                 "version-source = \"git\"\nno-stdlib = true\n[tool.natpy.variants.a]\ntarget = \"t1\"\n"
                                 "[tool.natpy.variants.b]\ntarget = \"t2\"\n",
                                 "dynamic = [\"version\"]\n");
    write(root.path() / "git", "#!/bin/sh\necho abc1234\n");
    set_env("PATH", root.path().string() + ":" + path);
    Ran ran = run(lib, {"--list-variants"});
    EXPECT(ran, 0, "\"version\":\"0+gabc1234\"");
    NATPY_CHECK(contains(ran.err, "no tag is reachable"));
    ran = run(lib, {"--emit", "wheel", "--variant", "a", "--require-tag", "v1"});
    EXPECT(ran, 2, "--require-tag: ");
    EXPECT(run(lib, {"--variant", "a", "--emit", "wheel"}), 0, "wrote ");
    write(lib / "pyproject.toml", read(lib / "pyproject.toml") + "wheel-group = \"g\"\n");
    ran = run(lib, {"--variant", "b", "--emit", "wheel"});
    EXPECT(ran, 0, "wrote ");
    NATPY_CHECK_EQ(ran.messages.find("no tag is reachable"), ran.messages.rfind("no tag is reachable"));
    set_env("PATH", path);
#endif
}

#if !defined(_WIN32)
void test_gone_directory() {
    TempDir root;
    const fs::path before = fs::current_path();
    fs::create_directories(root.path() / "gone");
    fs::current_path(root.path() / "gone");
    fs::remove(root.path() / "gone");
    NATPY_CHECK_EQ(current_directory(), ".");
    fs::current_path(before);
}
#endif

void test_listed_docs() {
    TempDir root;
    const fs::path venv = root.path() / "venv";
    const fs::path natpy_dir = venv / "lib" / "natpy";
    UmbrellaMarker marker;
    marker.dist = "mylib";
    marker.version = "2.0";
    marker.targets = {{"t1", "t1", {"o0", "o3"}, {"mylib-t1-g", "mylib-t1-g"}}, {"t2", "t2", {"o0", "o3"}, {"mylib-t2-o0", "mylib-t2-o3"}}, {"t3", "t3", {"o0"}, {"mylib-t3-o0"}}};
    write(natpy_dir / "dists" / "mylib.json", render_marker(marker));
    write(natpy_dir / "dists" / "damaged.json", "{");
    write(natpy_dir / "dists" / "nameless.json", "{}");
    for (const char* file : {"docs/mylib-t1-g/a.md", "assets/mylib-t3-o0/k.png", "docs/stray/b.md", "docs/stray/deep/c.md", "assets/stray/i.png", "assets/art/j.png",
                             "docs/loose.md"}) {
        write(natpy_dir / file, "x");
    }
    fs::create_directories(natpy_dir / "docs" / "mylib-t2-o0");
    const fs::path prefix = root.path() / "prefix";
    write(prefix / "lib" / "natpy" / "docs" / "natpy" / "manual.md", "x");
    write(prefix / "lib" / "natpy" / "docs" / "natpy" / "spec.md", "x");
    DocsListing listing = list_installed_docs(venv.string(), prefix.string(), "1.0");
    const std::string text = render_docs_text(listing);
    for (const char* part : {"natpy 1.0  ", "(2 docs)", "mylib 2.0\n  t1 o3  ", "    a.md\n", "stray  ", "(2 docs, 1 asset)",
                             "  deep/c.md\n", "  assets in ", "art  "}) {
        if (!contains(text, part)) NATPY_CHECK_EQ(text, part);
    }
    NATPY_CHECK(!contains(text, "t2") && !contains(text, "loose"));
    const std::string json = render_docs_json(listing);
    for (const char* part : {"\"dist\":\"art\",\"version\":null,\"docs_dir\":null", "\"target\":\"t1\",\"flavor\":\"o3\"",
                             "\"docs\":[\"b.md\",\"deep/c.md\"]"}) {
        if (!contains(json, part)) NATPY_CHECK_EQ(json, part);
    }
    // natpy's own docs come from the environment when it holds them.
    write(natpy_dir / "docs" / "natpy" / "own.md", "x");
    NATPY_CHECK(!contains(render_docs_text(list_installed_docs(venv.string(), prefix.string(), "1.0")), "manual.md"));

    // Which environment: --venv, a project's key, the variables, <root>/.venv, natpy's own.
    const fs::path before = fs::current_path();
    const auto list = [&](const fs::path& cwd, const Words& words, const std::string& exe) {
        fs::current_path(cwd);
        Ran ran;
        capture(ran, [&] { ran.code = run_list_docs(parse(words), exe, "1.0"); });
        fs::current_path(before);
        return ran;
    };
    const fs::path empty = root.path() / "empty";
    fs::create_directories(empty);
    EXPECT(list(empty, {"--list-docs"}, ""), 2, "no virtual environment found");
    EXPECT(list(empty, {"--list-docs-json"}, (prefix / "bin" / "natpy").string()), 0, "{\"schema_version\":1,\"venv\":null,");
    EXPECT(list(root.path(), {"--list-docs", "--venv", "venv"}, ""), 0, "stray  ");
    EXPECT(list(empty, {"--list-docs", "--venv", "nowhere"}, ""), 2, "(--venv) does not exist; looking for another");
    write(venv / "pyvenv.cfg", "");
    EXPECT(list(empty, {"--list-docs"}, (venv / "bin" / "natpy").string()), 0, "stray  ");
    const fs::path keyed = project(root, "keyed", "target = \"t1\"\nvenv = \"../venv\"\n");
    EXPECT(list(keyed / "src", {"--list-docs"}, ""), 0, "stray  ");
    EXPECT(list(empty, {"--list-docs", "--project", "../keyed"}, ""), 0, "stray  ");
    EXPECT(list(empty, {"--list-docs", "--project", "../keyed/pyproject.toml"}, ""), 0, "stray  ");
    write(keyed / "pyproject.toml", read(keyed / "pyproject.toml") + "stray = 1\n");
    EXPECT(list(keyed, {"--list-docs"}, ""), 2, "no virtual environment found");
    for (const char* name : {"UV_PROJECT_ENVIRONMENT", "VIRTUAL_ENV"}) {
        set_env(name, venv.string());
        EXPECT(list(empty, {"--list-docs"}, ""), 0, "stray  ");
        set_env(name, "");
    }
    set_env("UV_PROJECT_ENVIRONMENT", "../venv");
    EXPECT(list(empty, {"--list-docs"}, ""), 0, "stray  ");
    set_env("UV_PROJECT_ENVIRONMENT", "");
}

}  // namespace

int main(int argc, char** argv) {
    if (argc > 1) return play_child(argc, argv);
    g_self = backend::current_executable_path(argv[0]);
    for (const char* name : {"UV_PROJECT_ENVIRONMENT", "VIRTUAL_ENV", "NATPY_TEST_UNSET", "NATPY_TEST_CHILD"}) set_env(name, "");
    test_selection();
    test_build_environment();
    test_children();
    test_library_bundles();
    test_installed_libraries();
    test_listing_and_umbrella();
    test_visual_studio();
    test_git_versions();
    test_listed_docs();
#if !defined(_WIN32)
    test_gone_directory();
#endif
    return natpy::test::finish("project_run_test");
}
