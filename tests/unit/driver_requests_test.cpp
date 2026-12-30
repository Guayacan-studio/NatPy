// driver_requests_test.cpp -- what a build decides before it runs anything: the refusals of a command line and the
// entry function (src/driver/request_checks.{h,cpp}), the settings every compile and link shares and --host-flags
// (backend_settings.{h,cpp}, host_flags.{h,cpp}), and the configuration of a Visual Studio project (vs_project.{h,cpp}).

#include <algorithm>
#include <filesystem>
#include <iostream>
#include <map>
#include <set>
#include <sstream>
#include <string>
#include <vector>

#include "../../src/cli/args.h"
#include "../../src/codegen/cpp_text.h"
#include "../../src/discovery/module_map.h"
#include "../../src/driver/backend_settings.h"
#include "../../src/driver/host_flags.h"
#include "../../src/driver/request_checks.h"
#include "../../src/driver/vs_project.h"
#include "test_check.h"
#include "test_files.h"

namespace fs = std::filesystem;
namespace backend = natpy::backend;
using namespace natpy::driver;
using natpy::cli::Config;
using natpy::diagnostics::DiagnosticSink;
using natpy::diagnostics::Severity;
using natpy::test::read;
using natpy::test::TempDir;
using natpy::test::write;

namespace {

using Names = std::vector<std::string>;

bool contains(const std::string& text, const std::string& part) { return text.find(part) != std::string::npos; }
bool has(const Names& list, const std::string& item) { return std::find(list.begin(), list.end(), item) != list.end(); }

std::string messages(const DiagnosticSink& sink) {
    std::string text;
    for (const auto& diagnostic : sink) {
        text += std::string(natpy::diagnostics::severity_name(diagnostic.severity)) + ": " + diagnostic.message + "\n";
    }
    return text;
}

Config library() {
    Config config;
    config.emit = "library";
    config.lib_name = "lib";
    config.target = "macos-universal";
    return config;
}

Config shared_library() {
    Config config = library();
    config.emit = "shared";
    config.linkage = "shared";
    return config;
}

void refused(const Config& config, const std::string& expected) {
    const DiagnosticSink sink = check_request(config);
    NATPY_CHECK(natpy::diagnostics::has_errors(sink));
    if (!contains(messages(sink), expected)) NATPY_CHECK_EQ(messages(sink), expected);
}

void accepted(const Config& config) { NATPY_CHECK_EQ(messages(check_request(config)), std::string()); }

void test_names_and_linkage() {
    accepted(Config{});
    accepted(library());
    Config config = library();
    config.lib_name.clear();
    refused(config, "--emit library requires --lib-name");
    config = Config{};
    config.no_stdlib = true;
    accepted(config);
    config.stdlib_flavor = "o0";
    refused(config, "--stdlib-flavor has no meaning with --no-stdlib");

    accepted(shared_library());
    config = shared_library();
    config.lib_name.clear();
    refused(config, "--emit shared requires --lib-name");
    config.emit = "binary";
    accepted(config);  // a program that links shared libraries has no name
    config = shared_library();
    config.lib_name = "a-b";
    refused(config, "must be an identifier");
    config = library();
    config.linkage = "shared";
    accepted(config);
    config.embed_source = true;
    refused(config, "--embed-source cannot be combined with --linkage shared");
    config = shared_library();
    config.target = "switch";
    refused(config, "shared linkage is not designed for target 'switch'");
    config.target = "android-arm64-v8a";
    refused(config, "NatPy libraries link statically for target 'android-arm64-v8a'");
    config.linkage = "static";
    accepted(config);
    config.lib_name = "a-b";
    refused(config, "must be an identifier");

    // -o names a framework exactly on an iOS-family target.
    config = shared_library();
    config.output = "out/libx.dylib";
    accepted(config);
    config.output = "out/X.framework";
    refused(config, "names a framework, which only an iOS");
    config.target = "ios-arm64";
    accepted(config);
    config.output = "out/libx.dylib";
    refused(config, "is a framework, so -o names its directory");
}

void test_native_inputs() {
    TempDir dir;
    const auto file = [&](const std::string& name) {
        write(dir.path() / name, "");
        return (dir.path() / name).string();
    };
    const std::string c = file("a.c");
    const std::string archive = file("x/libx.a");
    const std::string same_name = file("y/libx.a");
    const std::string object = file("x.o");
    const std::string dylib = file("libd.dylib");
    const std::string gone = (dir.path() / "gone.c").string();

    Config config;
    config.extra_sources = {c};
    config.link_inputs = {archive, same_name, object, dylib};
    config.runtime_files = {dylib};
    accepted(config);
    config.extra_sources = {file("a.rs"), gone};
    refused(config, "a.rs' has an unsupported extension");
    refused(config, "gone.c': no such file");
    config = Config{};
    config.native_archives = {gone};
    refused(config, "link input '" + gone + "': no such file");
    // A run that stops before the backend opens none of them.
    config.extra_sources = {gone};
    config.runtime_files = {gone};
    config.check_only = true;
    accepted(config);
    config.check_only = false;
    config.compile_only = true;
    accepted(config);
    config.compile_only = false;
    refused(config, "--runtime-file '" + gone + "': no such file");

    config = library();
    config.link_inputs = {archive, object};
    accepted(config);
    config.link_inputs = {archive, same_name};
    refused(config, "have the same file name, and a bundle's slot holds one file per name");
    config.link_inputs = {dylib};
    refused(config, "a static library bundle cannot link a shared library");
    config.link_inputs = {c};
    refused(config, "takes static archives (.a, .lib) and object files");
    config.linkage = "shared";
    config.link_inputs = {dylib, c};
    accepted(config);

    config = library();
    config.runtime_files = {dylib};
    refused(config, "--runtime-file needs an output that loads it");
    config.linkage = "shared";
    accepted(config);
    config.runtime_files = {dylib, file("z/libd.dylib")};
    refused(config, "both would be placed in one directory");
    config = Config{};
    config.emit = "static";
    config.runtime_files = {dylib};
    refused(config, "--runtime-file needs an output that loads it");
    // Its archive needs a name, and holds objects.
    config.runtime_files.clear();
    refused(config, "--emit static requires -o <file> or --lib-name <name>");
    config.compile_only = true;
    accepted(config);
    config.compile_only = false;
    config.lib_name = "x";
    accepted(config);
    config.lib_name.clear();
    config.output = "x.a";
    config.link_inputs = {object};
    accepted(config);
    config.link_inputs = {archive};
    refused(config, "--emit static archives objects (.o, .obj) only");
    config.link_inputs = {dylib};
    refused(config, "link this file into the program that uses the library");

    config = library();
    config.embed_source = true;
    accepted(config);
    config.link_inputs = {archive};
    refused(config, "--embed-source cannot be combined with --extra-source");
    config.link_inputs.clear();
    config.extra_sources = {c};
    refused(config, "--embed-source cannot be combined with --extra-source");

    // cl.exe has no Objective-C front end, whatever names it.
    config = Config{};
    config.extra_sources = {file("a.m"), file("b.mm"), c};
    accepted(config);
    config.cxx = file("vs/cl.exe");
    refused(config, "b.mm': Objective-C sources need a Clang or GCC toolchain");
    config = Config{};
    config.emit_vcxproj = "vs";
    config.windows_toolchain = "msvc";
    config.extra_sources = {file("a.m")};
    refused(config, "Objective-C sources need a Clang or GCC toolchain");
}

void test_exports() {
    Config config = library();
    config.export_defines = {"A=1", "B"};
    config.export_include_dirs = {"${SDK}/include"};
    accepted(config);
    config.export_defines = {"1BAD"};
    refused(config, "exported define '1BAD'");
    config.compile_only = true;
    accepted(config);
    config = library();
    config.export_include_dirs = {"include"};
    refused(config, "exported include directory 'include' of library 'lib' is a relative path");
    config = library();
    config.export_ccflags = {"-I/opt/sdk"};
    config.export_include_dirs = {"/opt/sdk"};
    const std::string warnings = messages(check_request(config));
    NATPY_CHECK(contains(warnings, "warning: exported ccflag '-I/opt/sdk'"));
    NATPY_CHECK(contains(warnings, "warning: exported include directory '/opt/sdk'"));
    NATPY_CHECK(!contains(warnings, "error"));
    config.strict_exports = true;
    refused(config, "so the consumer's environment supplies it (--strict-exports)");
}

void test_windows_toolchains() {
    NATPY_CHECK_EQ(sanitizer_refusal("mingw", {"thread"}), std::string());
    NATPY_CHECK_EQ(sanitizer_refusal("msvc", {"address"}), std::string());
    NATPY_CHECK(contains(sanitizer_refusal("msvc", {"address", "undefined"}), "MSVC supports only -fsanitize=address, not"));
    NATPY_CHECK_EQ(sanitizer_refusal("clang-cl", {"address", "undefined"}), std::string());
    NATPY_CHECK(contains(sanitizer_refusal("clang-cl", {"thread"}), "address and undefined, not 'thread'"));
    NATPY_CHECK_EQ(clang_cl_driver_refusal(""), std::string());
    NATPY_CHECK_EQ(clang_cl_driver_refusal("llvm/clang++.exe"), std::string());
    NATPY_CHECK(contains(clang_cl_driver_refusal("llvm/Clang-CL.exe"), "pass --cxx " +
                                                                           (fs::path("llvm") / "clang++.exe").string()));

    Config config;
    config.emit_vcxproj = "vs";
    refused(config, "it needs --windows-toolchain msvc or clang-cl");
    config.windows_toolchain = "msvc";
    accepted(config);
    config.emit = "static";  // named after the project when nothing else names it
    accepted(config);
    config.emit = "binary";
    config.cxx = "C:/vs/cl.exe";
    accepted(config);
    config.cxx = "g++";
    refused(config, "--cxx 'g++' is not cl.exe");
    config.windows_toolchain = "clang-cl";
    refused(config, "--cxx 'g++' cannot be used");
    config.cxx.clear();
    accepted(config);
#if defined(_WIN32)
    Config build;
    build.windows_toolchain = "clang-cl";
    build.cxx = "llvm/clang-cl.exe";
    refused(build, "drives clang++");
    build.cxx = "llvm/clang++.exe";
    accepted(build);
#endif
    config.check_only = true;
    config.compile_only = true;
    config.sanitizers = {"thread"};
    refused(config, "cannot be combined with --check");
    refused(config, "cannot be combined with -c / --emit cpp");
    refused(config, "clang-cl supports only");
}

void test_entry_point() {
    using natpy::sema::ResolvedInterface;
    using natpy::sema::TypeCategory;
    std::map<std::string, ResolvedInterface> interfaces;
    auto& main = interfaces["app.main"].functions["__main__"];
    main.return_type.category = TypeCategory::Value;
    main.return_type.id.name = "int";
    interfaces["util"];
    const std::set<std::string> both = {"app.main", "util"};

    Config config;
    NATPY_CHECK_EQ(find_entry_point(config, {"app.main"}, interfaces).module, std::string("app.main"));
    NATPY_CHECK(contains(find_entry_point(config, both, interfaces).refusal, "--main <module> is required"));
    config.main_module = "app.main";
    NATPY_CHECK_EQ(find_entry_point(config, both, interfaces).module, std::string("app.main"));
    config.main_module = "other";
    NATPY_CHECK(contains(find_entry_point(config, both, interfaces).refusal, "'other' is not one of the input modules"));
    config.main_module = "util";
    NATPY_CHECK(contains(find_entry_point(config, both, interfaces).refusal, "has no `__main__() -> int` function"));

    // Exactly `__main__() -> int`.
    config.main_module = "app.main";
    const auto original = main;
    const auto wrong = [&](auto change) {
        change(main);
        NATPY_CHECK(contains(find_entry_point(config, both, interfaces).refusal, "must have exactly the signature"));
        main = original;
    };
    wrong([](auto& f) { f.params.emplace_back(); });
    wrong([](auto& f) { f.returns_none = true; });
    wrong([](auto& f) { f.return_type.nullable = true; });
    wrong([](auto& f) { f.return_type.category = TypeCategory::Reference; });
    wrong([](auto& f) { f.return_type.id.name = "float"; });
    wrong([](auto& f) { f.return_type.id.module = "util"; });

    // A library has an entry function only when it is shared and given --main.
    config = library();
    NATPY_CHECK(find_entry_point(config, both, interfaces).warning.empty());
    config.main_module = "app.main";
    config.linkage = "shared";
    NATPY_CHECK_EQ(find_entry_point(config, both, interfaces).module, std::string("app.main"));
    config.linkage = "static";
    config.entry_name = "run";
    EntryPoint entry = find_entry_point(config, both, interfaces);
    NATPY_CHECK(entry.module.empty() && contains(entry.warning, "--emit library generates no entry function"));
    config.emit = "static";  // no library of its own, however it links others
    config.linkage = "shared";
    NATPY_CHECK(contains(find_entry_point(config, both, interfaces).warning, "--emit static generates no entry function"));
    config = shared_library();
    config.entry_name = "run";
    NATPY_CHECK(contains(find_entry_point(config, both, interfaces).warning, "generates an entry function only with --main"));
    config.main_module = "app.main";
    NATPY_CHECK_EQ(find_entry_point(config, both, interfaces).module, std::string("app.main"));
    config.entry_name = "main";
    NATPY_CHECK(contains(find_entry_point(config, both, interfaces).refusal, "the host's own main would collide"));
    for (const char* taken : {"natpy_lib_init", "natpy_lib_shutdown"}) {
        config.entry_name = taken;
        NATPY_CHECK(contains(find_entry_point(config, both, interfaces).refusal, "already one of the library's C entry"));
    }
}

LoadedLibraryBundle bundle(const std::string& name) {
    LoadedLibraryBundle loaded;
    loaded.manifest.name = name;
    loaded.include_dir = "/b/" + name + "/include";
    loaded.link_dir = "/b/" + name + "/lib";
    loaded.slot.link = {"lib" + name + ".a"};
    return loaded;
}

void test_backend_settings() {
    const RuntimeIncludeDirs runtime = {"/rt", "/sgcl", ""};
    LoadedLibraryBundle a = bundle("a");
    a.slot.exports = {{}, {"-fA"}, {"FROM_A"}, {"/sdk", "/rt"}};
    Config config;
    config.target = "macos-universal";
    config.include_dirs = {"/user"};
    config.no_gc = true;
    RunResult result;
    auto settings = backend_settings(config, {a}, runtime, "out", false, result);
    NATPY_REQUIRE(settings.has_value());
    NATPY_CHECK((settings->include_dirs == Names{"/rt", "/sgcl", "out", "/b/a/include", "/sdk", "/user"}));
    NATPY_CHECK((settings->compile_flags.cxx == Names{"-fA", "-DFROM_A", "-DNATPY_RT_NO_GC"}));
    NATPY_CHECK(settings->format == ObjectFormat::MachO && !settings->apple_embedded);

    // A shared build's own exports, spelled for its object format; a host's build has none.
    config.linkage = "shared";
    config.lib_name = "my-lib";
    config.target = "windows-x86_64-gnu";
    settings = backend_settings(config, {}, runtime, "out", true, result);
    NATPY_CHECK(has(settings->compile_flags.cxx, "-DNATPY_BUILDING_my_lib") &&
                has(settings->compile_flags.cxx, "-DNATPY_RT_BUILDING"));
    settings = backend_settings(config, {}, runtime, "", true, result);
    NATPY_CHECK(!has(settings->compile_flags.cxx, "-DNATPY_RT_BUILDING"));
    config.lib_name.clear();
    config.target = "linux-arm64";
    config.no_gc = false;
    settings = backend_settings(config, {}, runtime, "out", false, result);
    NATPY_CHECK(has(settings->compile_flags.cxx, "-fPIC"));

    // A Visual Studio project is built by cl.exe, wherever natpy runs.
    config = Config{};
    config.emit_vcxproj = "vs";
    settings = backend_settings(config, {}, runtime, "out", false, result);
    NATPY_CHECK(settings->msvc_abi && settings->toolchain.cxx_path == "cl.exe");

    a.slot.exports.include_dirs = {"${NATPY_TEST_UNSET_VARIABLE}/include"};
    NATPY_CHECK(!backend_settings(config, {a}, runtime, "out", false, result).has_value());
    NATPY_CHECK_EQ(result.exit_code, 2);
    NATPY_CHECK(contains(messages(result.diagnostics), "NATPY_TEST_UNSET_VARIABLE"));
}

void test_host_flags() {
    Config config;
    config.ldflags = {"-lm"};
    config.flto = true;
    BackendSettings settings;
    settings.include_dirs = {"/rt"};
    settings.toolchain.compiler_type = backend::CompilerType::Clang;
    RunResult result;
    auto flags = host_flags(config, {bundle("a")}, settings, result);
    NATPY_REQUIRE(flags.has_value());
    NATPY_CHECK((flags->compile == Names{"-std=c++20", "-I/rt"}));
    NATPY_CHECK((flags->link == Names{"-L/b/a/lib", "-la", "-lm", "-flto=thin"}));
    settings.toolchain.compiler_type = backend::CompilerType::GCC;
    NATPY_CHECK_EQ(host_flags(config, {}, settings, result)->link.back(), std::string("-flto"));
    settings.toolchain.compiler_type = backend::CompilerType::MSVC;
    settings.msvc_abi = true;
    flags = host_flags(config, {}, settings, result);
    NATPY_CHECK(has(flags->compile, "/I/rt") && has(flags->compile, "/std:c++20") && flags->link.back() == "/LTCG");
    // clang-cl
    settings.toolchain.compiler_type = backend::CompilerType::Clang;
    settings.toolchain.msvc_target = true;
    flags = host_flags(config, {}, settings, result);
    NATPY_CHECK(flags->link[0] == backend::kClangMsvcTarget && has(flags->compile, "-fms-runtime-lib=dll"));

    // Shared libraries are linked already, and come with the files to place beside the host.
    config.linkage = "shared";
    LoadedLibraryBundle shared = bundle("s");
    shared.slot.runtime = {"libs.so"};
    settings = {};
    flags = host_flags(config, {shared}, settings, result);
    NATPY_CHECK(!has(flags->link, "-flto") && has(flags->link, "-Wl,--export-dynamic"));
    NATPY_CHECK_EQ(flags->runtime.size(), std::size_t{1});
    LoadedLibraryBundle clash = bundle("t");
    clash.slot.runtime = {"libs.so"};
    NATPY_CHECK(!host_flags(config, {shared, clash}, settings, result).has_value());
    NATPY_CHECK(contains(messages(result.diagnostics), "they share a file name"));
    clash.slot.link.clear();
    NATPY_CHECK(!host_flags(config, {clash}, settings, result).has_value());
}

// The whole mode, over a scratch install and bundles.
void test_run_host_flags() {
    TempDir dir;
    const std::string exe = (dir.path() / "bin" / "natpy").string();
    BundleManifest manifest;
    manifest.name = "lib";
    manifest.version = "1";
    manifest.flavor = "o0";
    manifest.compat.std_version = "c++20";
    manifest.slots = {{"t", "gc", {"liblib.a"}, {}, {}, {}}};
    const fs::path lib = dir.path() / "lib-1+o0.natpylib";
    const auto store = [&] { write(lib / kBundleManifestFile, manifest_text(manifest)); };
    store();
    fs::create_directories(lib / "lib" / "t" / "gc");

    Config config;
    config.target = "t";
    config.no_stdlib = true;
    config.lib_paths = {lib.string()};
    std::string printed;
    const auto run = [&](int exit_code) {
        std::ostringstream out;
        std::streambuf* const console = std::cout.rdbuf(out.rdbuf());
        const RunResult result = run_host_flags(config, exe);
        std::cout.rdbuf(console);
        printed = out.str();
        NATPY_CHECK_EQ(result.exit_code, exit_code);
        return messages(result.diagnostics);
    };
    // The working directory of the tests is the repository, whose own headers would be found.
    const fs::path cwd = fs::current_path();
    fs::current_path(dir.path());
    NATPY_CHECK(contains(run(3), "NatPy runtime headers not found"));
    write(dir.path() / "runtime" / "include" / "natpy_rt" / "object.h", "");
    write(dir.path() / "third_party" / "sgcl" / "sgcl" / "sgcl.h", "");
    fs::current_path(cwd);
    NATPY_CHECK_EQ(run(0), std::string());
    NATPY_CHECK(contains(printed, "compile: -std=c++20") && contains(printed, "\nlink: ") &&
                contains(printed, "-llib") && contains(printed, "\nruntime: \n"));
    config.host_flags_json = true;
    run(0);
    NATPY_CHECK(contains(printed, "{\"compile\": [\"-std=c++20\", ") && contains(printed, "\"runtime\": []}\n"));

    manifest.slots[0].exports.ccflags = {"${NATPY_TEST_UNSET_VARIABLE}"};
    store();
    run(2);
    manifest.slots[0].exports = {{"${NATPY_TEST_UNSET_VARIABLE}"}, {}, {}, {}};
    store();
    run(2);
    manifest.embeds_source = true;
    store();
    config.no_gc = true;
    NATPY_CHECK(contains(run(1), "has no compiled slot for this target and backend, so a host cannot link it"));
    config.no_gc = false;
    config.linkage = "shared";
    run(1);  // a static bundle in a shared link
    manifest.compat.shared = true;
    manifest.dependencies = {{"gone", "1", "h"}};
    store();
    config.lib_search = {};
    NATPY_CHECK(contains(run(1), "gone"));
    manifest.dependencies = {{"lib", "0.9", "h"}};
    store();
    NATPY_CHECK(contains(run(1), "but this build links 1"));
    config.target = "switch";
    NATPY_CHECK(contains(run(2), "shared linkage is not designed"));
}

// The inputs of a project of two modules, `app` and the package `pkg`.
struct ProjectInputs {
    Config config;
    std::string exe = "natpy";
    std::string out_dir = "out";
    backend::EmitKind kind = backend::EmitKind::Binary;
    backend::CxxInvokeRequest base;
    std::vector<backend::CxxInvokeRequest> compiles;
    backend::CxxInvokeRequest link;
    std::string pch = "out/natpy_pch_gc.h";
    Names emitted = {"app", "pkg"};
    std::map<std::string, natpy::discovery::ModuleEntry> modules;
    DiagnosticSink sink;

    ProjectInputs() {
        config.emit_vcxproj = "vs";
        config.windows_toolchain = "msvc";
        config.vs_version = "2022";
        config.main_module = "app";
        modules["app"].file_path = "src/app.py";
        modules["pkg"].file_path = "src/pkg/__init__.py";
        base.include_dirs = {"rt"};
        for (const char* module : {"app", "pkg"}) {
            backend::CxxInvokeRequest compile = base;
            compile.emit_kind = backend::EmitKind::Object;
            compile.source_files = {"out/" + std::string(module) + "/__init__.cpp"};
            compile.output = "out/" + std::string(module) + "/__init__.o";
            compiles.push_back(compile);
            link.source_files.push_back(compile.output);
        }
        link.source_files.push_back("deps/x.lib");
        link.ldflags = {"kernel32.lib", "/LIBPATH:libs"};
        link.output = "bin/app";
    }
    VsProjectInputs view() {
        return {config, exe, out_dir, kind, base, compiles, link, pch, emitted, modules};
    }
    backend::vs::Configuration configuration() {
        sink.clear();
        return vs_configuration(view(), sink);
    }
};

void test_vs_configuration() {
    const std::string cwd = fs::current_path().string();
    const auto absolute = [&](const std::string& path) { return (fs::path(cwd) / path).lexically_normal().string(); };
    ProjectInputs in;
    auto c = in.configuration();
    NATPY_CHECK_EQ(c.name, std::string("natpy"));
    NATPY_CHECK_EQ(c.configuration_type, std::string("Application"));
    NATPY_CHECK_EQ(c.output, absolute("bin/app.exe"));
    NATPY_CHECK_EQ(c.debug_dir, cwd);
    NATPY_REQUIRE(c.units.size() == 2);
    NATPY_CHECK_EQ(c.units[1].source, absolute("out/pkg/__init__.cpp"));
    NATPY_CHECK_EQ(c.units[1].object, (fs::path("pkg") / "__init__.obj").string());
    NATPY_CHECK(has(c.link.dependencies, absolute("deps/x.lib")) && has(c.link.dependencies, "kernel32.lib"));
    NATPY_CHECK(c.link.library_dirs == Names{absolute("libs")});
    NATPY_REQUIRE(c.python_sources.size() == 2);
    NATPY_CHECK_EQ(c.python_sources[0].second, std::string("app.py"));
    NATPY_CHECK_EQ(c.python_sources[1].second, std::string("pkg/__init__.py"));
    NATPY_CHECK(in.sink.empty());

    // The precompiled header is a unit of its own; an extension given stays.
    in.base.msvc_pch_header = "natpy_pch_gc.h";
    in.kind = backend::EmitKind::Shared;
    in.link.output = "bin/lib";
    c = in.configuration();
    NATPY_CHECK(c.units.size() == 3 && c.units[0].pch_create);
    NATPY_CHECK(c.configuration_type == "DynamicLibrary" && c.output == absolute("bin/lib.dll"));
    in.link.output = "bin/lib.xdl";
    NATPY_CHECK_EQ(in.configuration().output, absolute("bin/lib.xdl"));

    // A static library: the archive -o names, else one in the output directory or the project's own.
    in.kind = backend::EmitKind::Static;
    in.config.emit = "static";
    in.config.output = "bin/x.lib";
    NATPY_CHECK_EQ(in.configuration().output, absolute("bin/x.lib"));
    in.config.output.clear();
    in.config.vs_config_name = "debug";
    NATPY_CHECK_EQ(in.configuration().output, absolute("out/__msbuild__/debug/app.lib"));
    in.config.emit = "library";
    in.config.output = "bundles";
    NATPY_CHECK_EQ(in.configuration().output, absolute("bundles/app.lib"));

    // The debugger's environment feeds MSBuild's search paths.
    in = ProjectInputs();
    in.config.vs_debug_env = {"Include=C:\\i;;C:\\j", "LIB=C:\\l", "Path=C:\\p", "X=1", "FLAG"};
    in.config.vs_debug_dir = "run";
    c = in.configuration();
    NATPY_CHECK((c.include_path == Names{"C:\\i", "C:\\j"} && c.library_path == Names{"C:\\l"}));
    NATPY_CHECK((c.executable_path == Names{"C:\\p"} && c.debug_env == Names{"Path=C:\\p", "X=1", "FLAG"}));
    NATPY_CHECK_EQ(c.debug_dir, absolute("run"));

    // Consoles need their game configuration, and only they take one.
    in.config.vs_platform = "Gaming.Xbox.Scarlett.x64";
    in.configuration();
    NATPY_CHECK(contains(messages(in.sink), "has no MicrosoftGame.config"));
    in.kind = backend::EmitKind::Shared;
    in.configuration();
    NATPY_CHECK(in.sink.empty());
    in.config.vs_game_config = "MicrosoftGame.config";
    in.configuration();
    NATPY_CHECK(in.sink.empty());
    in.config.vs_platform = "x64";
    in.configuration();
    NATPY_CHECK(contains(messages(in.sink), "applies to the GDK's Gaming.* platforms, not 'x64'"));

    in = ProjectInputs();
    in.config.windows_toolchain = "clang-cl";
    NATPY_CHECK_EQ(in.configuration().toolset, std::string(backend::vs::kClangClToolset));
    in.config.windows_toolchain = "msvc";
    in.config.vs_version = "2047";
    in.configuration();
    // Said only on a machine without Visual Studio.
    std::string note;
    backend::vs::toolset_for_version("2047", note);
    NATPY_CHECK_EQ(messages(in.sink), note.empty() ? std::string() : "note: " + note + "\n");
}

void test_vs_project_files() {
    Config config;
    NATPY_CHECK_EQ(vs_project_name(config), std::string("natpy"));
    config.main_module = "app";
    NATPY_CHECK_EQ(vs_project_name(config), std::string("app"));
    config.main_module = "pkg.app";
    NATPY_CHECK_EQ(vs_project_name(config), std::string("app"));
    config.lib_name = "lib";
    NATPY_CHECK_EQ(vs_project_name(config), std::string("lib"));
    config.vs_project_name = "Named";
    NATPY_CHECK_EQ(vs_project_name(config), std::string("Named"));
    NATPY_CHECK_EQ(absolute_string(""), std::string());

    const std::string abs = absolute_string("out/a.cpp");
    NATPY_CHECK_EQ(absolute_line_resets("#line 3 \"a.py\"\nx\n#line 9 \"a.cpp\"\n// \"a.cpp\"\n", "a.cpp", "out/a.cpp"),
                   "#line 3 \"a.py\"\nx\n#line 9 \"" + natpy::codegen::escape_line_directive_path(abs) + "\"\n// \"a.cpp\"\n");
    NATPY_CHECK((vs_regeneration_arguments({"--color", "on", "a.py", "--error-format", "json", "-v"}) ==
                 Names{"--error-format", "msvc", "a.py", "-v"}));

    TempDir dir;
    ProjectInputs in;
    in.config.emit_vcxproj = (dir.path() / "vs").string();
    in.config.invocation = {"a.py"};
    std::string project;
    NATPY_CHECK_EQ(write_visual_studio_project(in.view(), in.sink, project), std::string());
    NATPY_CHECK_EQ(project, (dir.path() / "vs" / "app.vcxproj").lexically_normal().string());
    NATPY_CHECK(contains(read(project), "natpy.rsp"));
    NATPY_CHECK(contains(read(dir.path() / "vs" / "natpy" / "natpy.rsp"), "a.py"));
    in.config.vs_regen = "own.rsp";
    NATPY_CHECK_EQ(write_visual_studio_project(in.view(), in.sink, project), std::string());
    NATPY_CHECK(contains(read(project), "own.rsp"));
    in.config.vs_regen.clear();
    write(dir.path() / "file", "");
    in.config.emit_vcxproj = (dir.path() / "file").string();
    NATPY_CHECK(contains(write_visual_studio_project(in.view(), in.sink, project), "cannot write the regeneration command"));
}

// Which files the inputs name, as `name=path shown in diagnostics`.
std::string discovered(const Names& roots, const Names& inputs) {
    std::string out;
    for (const auto& [name, entry] : natpy::discovery::discover_modules(roots, inputs)) {
        NATPY_CHECK_EQ(name, entry.dotted_name);
        out += name + "=" + fs::path(entry.display_path).generic_string() + " ";
    }
    return out;
}

void test_module_discovery() {
    TempDir dir;
    const fs::path base = fs::canonical(dir.path());
    for (const char* file : {"src/app.py", "src/pkg/__init__.py", "src/pkg/a.py", "src/pkg.py", "src/pkg/notes.txt", "lib/app.py",
                             "lib/only.py", "loose/one.py", "loose/a..b.py"}) {
        write(base / file, "");
    }
    const std::string src = (base / "src").string(), lib = (base / "lib").string(), loose = (base / "loose").string();
    NATPY_CHECK_EQ(natpy::discovery::dotted_name_to_path("a.b", "r"), (fs::path("r") / "a" / "b.py").string());
    NATPY_CHECK_EQ(natpy::discovery::path_to_dotted_name(src + "/pkg/__init__.py", src), "pkg");
    NATPY_CHECK_EQ(natpy::discovery::path_to_dotted_name(src + "/pkg/notes.txt", src), "");
    NATPY_CHECK_EQ(natpy::discovery::path_to_dotted_name(lib + "/app.py", src), "");
    // The first root wins, and a package over a module, in whatever order they are found.
    NATPY_CHECK_EQ(discovered({src, lib}, {lib, src}), "app=app.py only=only.py pkg=pkg/__init__.py pkg.a=pkg/a.py ");
    NATPY_CHECK_EQ(discovered({src, lib}, {src, lib}), discovered({src, lib}, {lib, src}));
    // A dotted name; one that no root has is left for the import graph to report.
    NATPY_CHECK_EQ(discovered({lib, src}, {"pkg", "only", "app", "none"}), "app=app.py only=only.py pkg=pkg/__init__.py ");
    // Outside every root a directory is one of its own, and a lone file is shown by its full path.
    NATPY_CHECK_EQ(discovered({src}, {loose}), "one=one.py ");
    NATPY_CHECK_EQ(discovered({}, {loose + "/one.py", src + "/pkg/notes.txt"}), "one=" + (base / "loose" / "one.py").generic_string() + " ");
}

}  // namespace

int main() {
    test_names_and_linkage();
    test_native_inputs();
    test_exports();
    test_windows_toolchains();
    test_entry_point();
    test_backend_settings();
    test_host_flags();
    test_run_host_flags();
    test_vs_configuration();
    test_vs_project_files();
    test_module_discovery();
    return natpy::test::finish("driver_requests_test");
}
