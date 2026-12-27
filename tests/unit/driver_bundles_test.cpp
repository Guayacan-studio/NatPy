// driver_bundles_test.cpp -- the library bundles of a build without a compiler: the manifest's reader and writer
// (src/driver/bundle_manifest.{h,cpp}), flavors and link compatibility (flavor.{h,cpp}), loading a bundle and what it
// adds to a build (library_bundle.{h,cpp}), merging bundles (bundle_merge.{h,cpp}) and deploying their run-time files
// (deployment.{h,cpp}). The end-to-end library-bundle scripts of tests/harness cover real ones.

#include <algorithm>
#include <filesystem>
#include <fstream>
#include <optional>
#include <string>
#include <vector>

#include "../../src/driver/atomic_file.h"
#include "../../src/driver/bundle_manifest.h"
#include "../../src/driver/bundle_merge.h"
#include "../../src/driver/deployment.h"
#include "../../src/driver/driver.h"
#include "../../src/driver/flavor.h"
#include "../../src/driver/library_bundle.h"
#include "../../src/sema/interface_io.h"
#include "test_check.h"
#include "test_files.h"

namespace fs = std::filesystem;
using namespace natpy::driver;
using natpy::cli::Config;
using natpy::diagnostics::DiagnosticSink;
using natpy::test::read;
using natpy::test::TempDir;
using natpy::test::write;

namespace {

using Names = std::vector<std::string>;

bool contains(const std::string& text, const std::string& part) { return text.find(part) != std::string::npos; }

// Every message of `sink` in one text.
std::string messages(const DiagnosticSink& sink) {
    std::string text;
    for (const auto& diagnostic : sink) text += diagnostic.message + "\n";
    return text;
}

constexpr const char* kTarget = "test-target";

Config config_for(const std::string& target = kTarget) {
    Config config;
    config.target = target;
    config.version = "1.2.0";
    config.no_stdlib = true;
    return config;
}

BundleManifest manifest_of(const std::string& name) {
    BundleManifest manifest;
    manifest.name = name;
    manifest.version = "1.0";
    manifest.flavor = "o0";
    manifest.compiler_version = "1.2.0";
    manifest.compat.std_version = "c++20";
    manifest.modules = {{name, "7"}, {name + ".part", "8"}};
    BundleSlot slot;
    slot.platform = kTarget;
    slot.backend = "gc";
    slot.link = {"lib" + name + ".a"};
    manifest.slots = {slot};
    return manifest;
}

// Writes the bundle directory of `manifest` under `parent`: its manifest, interfaces, headers, sources and slot files.
fs::path write_bundle(const fs::path& parent, const BundleManifest& manifest) {
    const fs::path dir = parent / (manifest.name + "-" + manifest.version + "+" + manifest.flavor + ".natpylib");
    write(dir / kBundleManifestFile, manifest_text(manifest));
    for (const BundleModule& module : manifest.modules) {
        std::string path = module.dotted_name;
        std::replace(path.begin(), path.end(), '.', '/');
        natpy::sema::ResolvedInterface iface;
        iface.dotted_name = module.dotted_name;
        write(dir / "interfaces" / (path + ".ntpi"), natpy::sema::serialize_interface(iface));
        write(dir / "include" / (path + ".h"), "// " + module.dotted_name);
        if (manifest.embeds_source) write(dir / "src" / (path + ".cpp"), "// " + module.dotted_name);
    }
    for (const BundleSlot& slot : manifest.slots) {
        for (const Names* files : {&slot.link, &slot.runtime, &slot.debug}) {
            for (const std::string& file : *files) {
                write(dir / "lib" / slot.platform / slot.backend / file, file + " of " + slot.platform + slot.backend);
            }
        }
    }
    return dir;
}

// A whole --check through the driver over bundles that share a module: the first one given wins.
void test_overlapping_bundles() {
    TempDir dir;
    const std::string first = write_bundle(dir.path(), manifest_of("one")).string();
    BundleManifest other = manifest_of("two");
    other.modules = {{"one", "9"}, {"two", "9"}};
    const std::string second = write_bundle(dir.path(), other).string();
    write(dir.path() / "src" / "app.py", "import one\nimport two\n\n\ndef f() -> int:\n    return 1\n");
    Config config = config_for();
    config.check_only = true;
    config.lib_paths = {first, second};
    config.source_paths = {(dir.path() / "src").string()};
    config.inputs = config.source_paths;
    config.out_dir = (dir.path() / "out").string();
    const RunResult result = run(config, "");
    NATPY_CHECK_EQ(messages(result.diagnostics), "");
    NATPY_CHECK_EQ(result.exit_code, 0);
}

void test_manifest_round_trip() {
    TempDir dir;
    BundleManifest manifest = manifest_of("lib");
    std::string why;

    // What a bundle does not have is not written, and the schema is the oldest that describes it.
    const std::string plain = manifest_text(manifest);
    NATPY_CHECK(contains(plain, "\"schema_version\": 2,"));
    for (const char* key : {"distribution", "dependencies", "headers_fingerprint", "runtime", "debug", "ldflags",
                            "ccflags", "defines", "include_dirs"}) {
        NATPY_CHECK(!contains(plain, std::string("\"") + key + "\""));
    }
    for (Names SlotExports::* member : {&SlotExports::ccflags, &SlotExports::defines, &SlotExports::include_dirs}) {
        BundleManifest exporting = manifest;
        exporting.slots[0].exports.*member = {"X"};
        NATPY_CHECK(contains(manifest_text(exporting), "\"schema_version\": 3,"));
    }

    manifest.distribution = "dist-\"q\"";
    manifest.headers_fingerprint = "abc";
    manifest.dependencies = {{"a", "1", "h"}, {"b", "2", ""}};
    manifest.embeds_source = true;
    manifest.compat.shared = true;
    manifest.compat.lto = true;
    manifest.compat.sanitizers = {"address", "undefined"};
    manifest.compat.toolchain = {"clang", 19, 1951};
    manifest.compat.crt = "md";
    manifest.traits = {"3", true, false, false};
    manifest.slots[0].runtime = {"lib.so", "x.dat"};
    manifest.slots[0].debug = {"lib.pdb"};
    manifest.slots[0].exports = {{"-lm"}, {"-fA"}, {"D=1"}, {"${SDK}/include"}};
    manifest.slots.push_back({"other", "no_gc", {"l.a"}, {}, {}, {}});
    write(dir.path() / kBundleManifestFile, manifest_text(manifest));
    const std::optional<BundleManifest> back = read_bundle_manifest(dir.path(), why);
    NATPY_REQUIRE(back.has_value());
    NATPY_CHECK_EQ(manifest_text(*back), manifest_text(manifest));
    NATPY_CHECK(contains(manifest_text(*back), "\"schema_version\": 4,"));
    NATPY_CHECK_EQ(back->slots.size(), std::size_t{2});
    NATPY_CHECK_EQ(back->dependencies[0].headers, std::string("h"));

    // What cannot be read, and what this compiler cannot use.
    NATPY_CHECK(!read_bundle_manifest(dir.path() / "none", why).has_value());
    NATPY_CHECK_EQ(why, std::string("missing natpylib-manifest.json"));
    const std::pair<const char*, const char*> bad[] = {
        {"{", "malformed natpylib-manifest.json: "},
        {"3", "is not a JSON object"},
        {R"({"schema_version": 99, "name": "x", "modules": []})", "schema_version 99, written by a newer natpy"},
        {R"({"modules": []})", "names no library"},
        {R"({"name": "x", "modules": 3})", "has no 'modules' array"}};
    for (const auto& [text, expected] : bad) {
        write(dir.path() / kBundleManifestFile, text);
        NATPY_CHECK(!read_bundle_manifest(dir.path(), why).has_value());
        NATPY_CHECK(contains(why, expected));
    }
}

void test_flavors() {
    Config config;
    config.optimize = "3";
    config.lib_name = "x";
    config.lib_version = "2";
    NATPY_CHECK_EQ(flavor_id(config), std::string("o3"));
    NATPY_CHECK_EQ(library_bundle_dir(config).generic_string(), std::string("./x-2+o3.natpylib"));
    config.flto = true;
    config.linkage = "shared";
    config.sanitizers = {"undefined", "thread", "address", "memory"};
    config.output = "out";
    NATPY_CHECK_EQ(library_bundle_dir(config).generic_string(),
                   std::string("out/x-2+o3-lto-asan-memory-tsan-ubsan-shared.natpylib"));
    const BundleCompat compat = compat_from_config(config, {"msvc", 1944}, true);
    NATPY_CHECK(compat.lto && compat.shared && compat.crt == "md" && compat.sanitizers[0] == "address");
    NATPY_CHECK_EQ(compat_from_config(config, {}, false).crt, std::string());
    const BundleTraits traits = traits_from_config(config);
    NATPY_CHECK(traits.opt == "3" && !traits.debug && traits.refcount_opt && traits.line_directives);
    NATPY_CHECK(contains(traits_to_json({"0", true, true, true}), "\"g\": true, \"refcount_opt\": true"));

    // The banners of the compilers natpy knows.
    const auto banner = [](const char* text) {
        const ToolchainIdentity id = parse_version_banner(text);
        return id.family + " " + std::to_string(id.major);
    };
    NATPY_CHECK_EQ(banner("Apple clang version 17.0.0 (clang-1700.6.3.2)"), std::string("apple-clang 17"));
    NATPY_CHECK_EQ(banner("Ubuntu clang version 18.1.3 (1ubuntu1)"), std::string("clang 18"));
    NATPY_CHECK_EQ(banner("g++ (Debian 14.2.0-19) 14.2.0"), std::string("gcc 14"));
    NATPY_CHECK_EQ(banner("x86_64-linux-gnu-gcc (GCC)"), std::string("gcc 0"));
    NATPY_CHECK_EQ(banner("clang"), std::string("clang 0"));
    NATPY_CHECK_EQ(banner("tcc 0.9"), std::string(" 0"));
    NATPY_CHECK_EQ(parse_msvc_compatibility_version("\"-cc1\" \"-fms-compatibility-version=19.51.36257\" x"), 1951);
    NATPY_CHECK_EQ(parse_msvc_compatibility_version("\"-cc1\""), 0);
    NATPY_CHECK_EQ(parse_msvc_compatibility_version("-fms-compatibility-version=odd"), 0);
    NATPY_CHECK(detect_toolchain_identity({}).family.empty());

    // The compiler is asked, in the way its family answers.
    natpy::backend::ResolvedToolchain rt;
    rt.compiler_type = natpy::backend::CompilerType::MSVC;
    NATPY_CHECK_EQ(detect_toolchain_identity(rt).family, std::string("msvc"));
#if !defined(_WIN32)
    TempDir dir;
    const fs::path compiler = dir.path() / "clang++";
    write(compiler, "#!/bin/sh\ncase \"$1\" in --version) echo clang version 20.1.0;; "
                    "*) echo '\"-fms-compatibility-version=19.51.36257\"';; esac\n");
    fs::permissions(compiler, fs::perms::owner_all);
    rt = {};
    rt.cxx_path = compiler.string();
    rt.msvc_target = true;
    const ToolchainIdentity id = detect_toolchain_identity(rt);
    NATPY_CHECK(id.family == "clang" && id.major == 20 && id.msvc_stl == 1951);
#endif
    NATPY_CHECK(!host_triple(natpy::backend::WindowsToolchain::Mingw).empty());
#if defined(_WIN32)
    NATPY_CHECK_EQ(host_triple(natpy::backend::WindowsToolchain::Mingw), std::string("windows-x86_64-gnu"));
    NATPY_CHECK_EQ(host_triple(natpy::backend::WindowsToolchain::Msvc), std::string("windows-x86_64-msvc"));
    NATPY_CHECK_EQ(host_triple(natpy::backend::WindowsToolchain::ClangCl), std::string("windows-x86_64-clangcl"));
#endif
    NATPY_CHECK_EQ(slot_target(Config{}), host_triple(natpy::backend::WindowsToolchain::Mingw));
}

void test_compat_mismatch() {
    const auto why = [](const BundleCompat& bundle, const BundleCompat& consumer) {
        return compat_mismatch(bundle, consumer).value_or("");
    };
    BundleCompat a;
    a.std_version = "c++20";
    NATPY_CHECK_EQ(why(a, a), std::string());

    BundleCompat shared = a;
    shared.shared = true;
    NATPY_CHECK(contains(why(shared, a), "is a shared library but this build links statically"));
    NATPY_CHECK(contains(why(a, shared), "is static but this build links shared"));

    // LTO bitcode ties an archive to the compiler that wrote it; a shared library's ends at its own boundary.
    BundleCompat lto = a;
    lto.lto = true;
    lto.toolchain = {"clang", 18};
    NATPY_CHECK(contains(why(lto, a), "has no -flto"));
    BundleCompat other = lto;
    NATPY_CHECK_EQ(why(lto, other), std::string());
    other.toolchain.major = 19;
    NATPY_CHECK(contains(why(lto, other), "produced by clang 18 but this build uses clang 19"));
    other.toolchain.major = 0;  // unknown
    NATPY_CHECK_EQ(why(lto, other), std::string());
    NATPY_CHECK_EQ(why(other, lto), std::string());
    other.toolchain = {"gcc", 18};
    NATPY_CHECK(contains(why(lto, other), "but this build uses gcc 18"));
    lto.shared = other.shared = true;
    NATPY_CHECK_EQ(why(lto, other), std::string());

    BundleCompat asan = a;
    asan.sanitizers = {"address", "undefined"};
    NATPY_CHECK(contains(why(asan, a), "uses {address,undefined} but this build uses {none}"));

    // An older MSVC toolset lacks what newer STL headers reference.
    BundleCompat msvc = a;
    msvc.toolchain = {"msvc", 1944};
    BundleCompat older = msvc;
    older.toolchain.major = 1938;
    NATPY_CHECK(contains(why(msvc, older), "built with MSVC 1944 but this build links MSVC 1938"));
    NATPY_CHECK_EQ(why(older, msvc), std::string());
    older.toolchain.major = 0;
    NATPY_CHECK_EQ(why(msvc, older), std::string());
    NATPY_CHECK_EQ(why(older, msvc), std::string());
    NATPY_CHECK_EQ(why(msvc, a), std::string());
    BundleCompat clang_cl = a;
    clang_cl.toolchain = {"clang", 20, 1951};
    BundleCompat old_stl = clang_cl;
    old_stl.toolchain.msvc_stl = 1944;
    NATPY_CHECK(contains(why(clang_cl, old_stl), "against the MSVC 1951 STL but this build uses the MSVC 1944"));
    NATPY_CHECK_EQ(why(old_stl, clang_cl), std::string());
    NATPY_CHECK_EQ(why(clang_cl, a), std::string());

    BundleCompat cxx23 = a;
    cxx23.std_version = "c++23";
    NATPY_CHECK(contains(why(cxx23, a), "is c++23 but this build is c++20"));
    BundleCompat unknown;
    NATPY_CHECK_EQ(why(unknown, a), std::string());
    NATPY_CHECK_EQ(why(a, unknown), std::string());
    BundleCompat md = a;
    md.crt = "md";
    BundleCompat mt = a;
    mt.crt = "mt";
    NATPY_CHECK(contains(why(md, mt), "links the md runtime but this build links mt"));
    NATPY_CHECK_EQ(why(md, a), std::string());
    NATPY_CHECK_EQ(why(md, md), std::string());
}

// The message load_library_bundle refuses `manifest` with, empty when it loads.
std::string load_error(const fs::path& parent, const BundleManifest& manifest, const Config& config, bool link = true) {
    DiagnosticSink sink;
    const auto bundle = load_library_bundle(write_bundle(parent, manifest).string(), config, sink, link);
    NATPY_CHECK_EQ(bundle.has_value(), sink.empty());
    return messages(sink);
}

void test_load_library_bundle() {
    TempDir dir;
    const Config config = config_for();
    DiagnosticSink sink;
    NATPY_CHECK(!load_library_bundle((dir.path() / "none").string(), config, sink, true).has_value());
    NATPY_CHECK(contains(messages(sink), "not a directory (expected a .natpylib bundle)"));
    fs::create_directories(dir.path() / "empty.natpylib");
    NATPY_CHECK(!load_library_bundle((dir.path() / "empty.natpylib").string(), config, sink, true).has_value());
    NATPY_CHECK(contains(messages(sink), "missing natpylib-manifest.json"));

    BundleManifest manifest = manifest_of("lib");
    sink.clear();
    auto bundle = load_library_bundle(write_bundle(dir.path(), manifest).string(), config, sink, true);
    NATPY_REQUIRE(bundle.has_value());
    NATPY_CHECK_EQ(bundle->interfaces.size(), std::size_t{2});
    NATPY_CHECK(bundle->interfaces.count("lib.part") == 1);
    NATPY_CHECK(contains(bundle->link_dir, "test-target"));
    NATPY_CHECK(bundle->links_into(std::nullopt) && bundle->links_into(std::set<std::string>{"lib"}) &&
                !bundle->links_into(std::set<std::string>{"x"}));
    // Without a link its slot does not matter.
    bundle = load_library_bundle(bundle->bundle_dir, config_for("elsewhere"), sink, false);
    NATPY_REQUIRE(bundle.has_value());
    NATPY_CHECK(bundle->interface_only && bundle->link_dir.empty() && !bundle->links_into(std::nullopt));

    BundleManifest bad = manifest;
    bad.abi_epoch = kNatpyAbiEpoch + 1;
    NATPY_CHECK(contains(load_error(dir.path(), bad, config), "abi_epoch mismatch"));
    bad = manifest;
    bad.compiler_version = "0.9";  // only logged
    NATPY_CHECK_EQ(load_error(dir.path(), bad, config), std::string());
    Config described = config;
    described.version = "v1.2.0-3-gabcdef0";
    bad.compiler_version = "1.2.0.post3+gabcdef0";
    NATPY_CHECK_EQ(load_error(dir.path(), bad, described), std::string());
    bad = manifest;
    bad.compat.std_version = "c++17";
    NATPY_CHECK(contains(load_error(dir.path(), bad, config), "(flavor 'o0') cannot link into this build: compat.std"));
    // What an MSVC-ABI bundle was built with is only compared with another MSVC's.
    bad.compat = manifest.compat;
    bad.compat.toolchain = {"msvc", 1944};
    NATPY_CHECK_EQ(load_error(dir.path(), bad, config), std::string());
    bad.compat.toolchain = {"clang", 20, 1951};
    NATPY_CHECK_EQ(load_error(dir.path(), bad, config), std::string());
    bad.compat = manifest.compat;
    bad.compat.lto = true;
    NATPY_CHECK(contains(load_error(dir.path(), bad, config), "has no -flto"));
    for (Names BundleSlot::* member : {&BundleSlot::link, &BundleSlot::runtime, &BundleSlot::debug}) {
        bad = manifest;
        const fs::path written = write_bundle(dir.path(), bad);
        (bad.slots[0].*member) = {"../escape"};
        write(written / kBundleManifestFile, manifest_text(bad));
        sink.clear();
        NATPY_CHECK(!load_library_bundle(written.string(), config, sink, true).has_value());
        NATPY_CHECK(contains(messages(sink), "'../escape' in its slot, which is not a plain file name"));
    }

    // No slot for this backend: refused, unless the bundle ships its sources.
    Config no_gc = config;
    no_gc.no_gc = true;
    NATPY_CHECK(contains(load_error(dir.path(), manifest, no_gc), "no 'test-target/no_gc' slot in this bundle"));
    manifest.embeds_source = true;
    bundle = load_library_bundle(write_bundle(dir.path(), manifest).string(), no_gc, sink, true);
    NATPY_REQUIRE(bundle.has_value());
    NATPY_CHECK(bundle->source_fallback && contains(bundle->src_dir, "src") && bundle->link_dir.empty());

    // A module's interface that is missing or damaged.
    const fs::path interface = fs::path(bundle->bundle_dir) / "interfaces" / "lib" / "part.ntpi";
    for (const bool present : {true, false}) {
        if (present) write(interface, "garbage");
        else fs::remove(interface);
        sink.clear();
        NATPY_CHECK(!load_library_bundle(bundle->bundle_dir, no_gc, sink, true).has_value());
        NATPY_CHECK(contains(messages(sink), "no usable interface of module 'lib.part'"));
    }
    NATPY_CHECK(contains(messages(sink), "part.ntpi'"));
}

void test_load_build_bundles() {
    TempDir dir;
    BundleManifest app = manifest_of("app");
    app.dependencies = {{"base", "1.0", ""}};
    const std::string app_dir = write_bundle(dir.path(), app).string();
    write_bundle(dir.path() / "venv" / "lib" / "natpy" / "bundles" / kTarget, manifest_of("base"));
    Config config = config_for();
    config.lib_paths = {app_dir};

    RunResult result;
    BuildBundles bundles;
    NATPY_CHECK(!load_build_bundles(config, "/x/natpy", "", false, false, bundles, result));
    NATPY_CHECK_EQ(result.exit_code, 1);
    NATPY_CHECK(contains(messages(result.diagnostics), "depends on 'base' 1.0"));

    config.venv = (dir.path() / "venv").string();
    result = {};
    NATPY_REQUIRE(load_build_bundles(config, "/x/natpy", "", false, false, bundles, result));
    NATPY_REQUIRE(bundles.loaded.size() == 2);
    NATPY_CHECK(!bundles.stdlib_index.has_value() && !bundles.is_stdlib(0));
    NATPY_CHECK_EQ(bundles.loaded[1].manifest.name, std::string("base"));

    // A build that only checks still checks the slot of an explicit --lib; a library build does not.
    for (const bool library : {false, true}) {
        Config elsewhere = config_for("elsewhere");
        elsewhere.lib_paths = {app_dir, write_bundle(dir.path(), manifest_of("base")).string()};
        BuildBundles loaded;
        result = {};
        NATPY_CHECK_EQ(load_build_bundles(elsewhere, "/x/natpy", "", true, library, loaded, result), library);
    }

    // The implicit stdlib comes last, from a fixed directory of the install.
    const fs::path prefix = dir.path() / "prefix";
    BundleManifest stdlib = manifest_of("natpy_stdlib");
    write_bundle(prefix / "lib" / "natpy" / "stdlib", stdlib);
    config.no_stdlib = false;
    BuildBundles with_stdlib;
    result = {};
    NATPY_REQUIRE(load_build_bundles(config, "/x/natpy", prefix.string(), false, false, with_stdlib, result));
    NATPY_CHECK(with_stdlib.stdlib_index == std::size_t{2} && with_stdlib.is_stdlib(2) && !with_stdlib.is_stdlib(0));
    result = {};
    NATPY_CHECK(!load_build_bundles(config, "/x/bin/natpy", "", false, false, bundles, result));
    NATPY_CHECK(contains(messages(result.diagnostics), "no stdlib bundles found (looked in: "));
    NATPY_CHECK(contains(messages(result.diagnostics), (fs::path("stdlib") / "bundles").string()));
}

LoadedLibraryBundle loaded(const std::string& name, const std::vector<BundleDependency>& dependencies = {}) {
    LoadedLibraryBundle bundle;
    bundle.bundle_dir = "/b/" + name;
    bundle.manifest = manifest_of(name);
    bundle.manifest.dependencies = dependencies;
    bundle.manifest.headers_fingerprint = "h-" + name;
    bundle.interfaces[name + "_module"];
    bundle.link_dir = "/b/" + name + "/lib";
    bundle.slot = bundle.manifest.slots[0];
    return bundle;
}

void test_dependencies() {
    BuildBundles bundles;
    bundles.loaded = {loaded("a", {{"c", "1.0", "h-c"}}), loaded("b"), loaded("c"), loaded("natpy_stdlib")};
    bundles.loaded[1].interfaces["a_module"];  // the first bundle that provides a module is the one that counts

    std::map<std::string, natpy::frontend::ModuleOutline> outlines;
    for (const char* module : {"main", "local"}) outlines.try_emplace(module, natpy::frontend::AstNode("Module", {}));
    for (const char* imported : {"a_module", "local", "natpy_stdlib_module", "typing"}) {
        natpy::frontend::ImportDecl decl;
        decl.module = imported;
        outlines.at("main").imports.push_back(decl);
    }
    const auto names = [&](bool shared) {
        Names out;
        for (const BundleDependency& d : collect_bundle_dependencies({"main", "local"}, outlines, bundles, shared)) {
            out.push_back(d.name + "#" + d.headers);
        }
        return out;
    };
    NATPY_CHECK(names(false) == Names{"a#"});
    NATPY_CHECK((names(true) == Names{"a#h-a", "natpy_stdlib#h-natpy_stdlib"}));
    NATPY_CHECK((shared_link_closure({{"a", "1.0", ""}, {"c", "1.0", ""}}, bundles.loaded) ==
                 std::set<std::string>{"a", "c"}));

    // A shared library runs only with what it was linked against.
    const auto refusal = [&](const std::optional<std::set<std::string>>& linked = std::nullopt) {
        return shared_dependency_refusal(bundles.loaded, linked);
    };
    NATPY_CHECK_EQ(refusal(), std::string());  // static bundles pin nothing
    bundles.loaded[0].manifest.compat.shared = true;
    NATPY_CHECK_EQ(refusal(), std::string());
    bundles.loaded[2].manifest.headers_fingerprint = "rebuilt";
    NATPY_CHECK(contains(refusal(), "links a rebuild with other headers (/b/c)"));
    NATPY_CHECK_EQ(refusal(std::set<std::string>{"b"}), std::string());
    bundles.loaded[2].manifest.version = "1.1";
    NATPY_CHECK(contains(refusal(), "'a' 1.0 was linked against 'c' 1.0, but this build links 1.1"));
    bundles.loaded.erase(bundles.loaded.begin() + 2);
    NATPY_CHECK(contains(refusal(), "which this build does not link"));
}

void test_links_and_exports() {
    std::vector<LoadedLibraryBundle> bundles = {loaded("a"), loaded("b"), loaded("c"), loaded("d")};
    bundles[0].slot.exports = {{"-framework", "Metal"}, {"-fA"}, {"D"}, {"/inc"}};
    bundles[1].source_fallback = true;
    bundles[2].interface_only = true;
    Names ldflags;
    RunResult result;
    NATPY_CHECK(append_bundle_links(bundles, std::nullopt, false, ldflags, result));
    NATPY_CHECK((ldflags == Names{"-L/b/a/lib", "-la", "-framework", "Metal", "-L/b/d/lib", "-ld"}));
    const std::vector<BundleCompileExports> exports = bundle_compile_exports(bundles);
    NATPY_REQUIRE(exports.size() == 4);
    NATPY_CHECK(exports[0].ccflags == Names{"-fA"} && exports[0].include_dirs == Names{"/inc"});

    bundles[0].slot.exports.ldflags = {"${NATPY_TEST_UNSET_VARIABLE}"};
    NATPY_CHECK(!append_bundle_links(bundles, std::nullopt, false, ldflags, result));
    NATPY_CHECK_EQ(result.exit_code, 2);
    bundles[0].slot.link.clear();
    NATPY_CHECK(!append_bundle_links(bundles, std::nullopt, false, ldflags, result));
    NATPY_CHECK_EQ(result.exit_code, 3);
    NATPY_CHECK(contains(messages(result.diagnostics), "contains no archive to link"));
}

RunResult merge(const std::vector<fs::path>& inputs, const fs::path& output) {
    Config config;
    config.verbose = true;
    config.output = output.string();
    for (const fs::path& input : inputs) config.inputs.push_back(input.string());
    return run_bundle_merge(config);
}

void test_merge() {
    TempDir dir;
    NATPY_CHECK_EQ(merge({}, "").exit_code, 2);
    NATPY_CHECK_EQ(merge({}, dir.path()).exit_code, 2);

    BundleManifest gc = manifest_of("lib");
    gc.dependencies = {{"x", "1", ""}, {"y", "2", "h"}};
    BundleManifest no_gc = gc;
    no_gc.dependencies = {{"y", "2", "h"}, {"x", "1", ""}};  // another order, the same dependencies
    no_gc.slots[0].backend = "no_gc";
    no_gc.slots[0].exports.ccflags = {"-fN"};
    no_gc.embeds_source = true;
    const fs::path a = write_bundle(dir.path() / "a", gc);
    const fs::path b = write_bundle(dir.path() / "b", no_gc);
    const RunResult merged = merge({a, b, a}, dir.path() / "out");
    NATPY_CHECK_EQ(messages(merged.diagnostics), std::string());
    NATPY_CHECK_EQ(merged.exit_code, 0);
    std::string why;
    const fs::path out = dir.path() / "out" / "lib-1.0+o0.natpylib";
    const std::optional<BundleManifest> manifest = read_bundle_manifest(out, why);
    NATPY_REQUIRE(manifest.has_value());
    NATPY_REQUIRE(manifest->slots.size() == 2);
    NATPY_CHECK(manifest->embeds_source && manifest->slots[1].exports.ccflags == Names{"-fN"});
    NATPY_CHECK(fs::exists(out / "lib" / kTarget / "gc" / "liblib.a"));
    NATPY_CHECK(fs::exists(out / "lib" / kTarget / "no_gc" / "liblib.a"));
    NATPY_CHECK(fs::exists(out / "src" / "lib" / "part.cpp") && fs::exists(out / "interfaces" / "lib.ntpi"));

    // Into a directory that already holds other content, or one that cannot be written.
    write(out / "include" / "lib.h", "other");
    NATPY_CHECK(contains(messages(merge({a}, dir.path() / "out").diagnostics), "conflicting content for 'lib.h'"));
    write(dir.path() / "file", "");
    NATPY_CHECK(contains(messages(merge({a}, dir.path() / "file").diagnostics), "failed to place"));
    fs::create_directories(dir.path() / "taken" / "lib-1.0+o0.natpylib" / kBundleManifestFile / "x");
    NATPY_CHECK(contains(messages(merge({a}, dir.path() / "taken").diagnostics), "failed to write"));
    const RunResult missing = merge({a, dir.path() / "none"}, dir.path() / "out2");
    NATPY_CHECK_EQ(missing.exit_code, 1);
    NATPY_CHECK(contains(messages(missing.diagnostics), "missing natpylib-manifest.json"));

    // Anything but the target and the backend makes it another producer build.
    const auto differ = [&](const char* what, const BundleManifest& other) {
        const RunResult refused = merge({a, write_bundle(dir.path() / "other", other)}, dir.path() / "out3");
        NATPY_CHECK_EQ(refused.exit_code, 1);
        NATPY_CHECK(contains(messages(refused.diagnostics), std::string("differ in their ") + what));
    };
    BundleManifest other = gc;
    other.version = "2";
    differ("version", other);
    other = gc;
    other.flavor = "o3";
    differ("flavor", other);
    other = gc;
    other.compat.crt = "md";
    differ("compat properties", other);
    other = gc;
    other.dependencies.pop_back();
    differ("dependencies", other);
    other = gc;
    const fs::path changed = write_bundle(dir.path() / "changed", gc);
    write(changed / "include" / "lib.h", "changed");
    NATPY_CHECK(contains(messages(merge({a, changed}, dir.path() / "out3").diagnostics), "content of include/"));
    fs::remove_all(changed / "interfaces");
    NATPY_CHECK(contains(messages(merge({a, changed}, dir.path() / "out3").diagnostics), "content of interfaces/"));
}

void test_deployment() {
    TempDir dir;
    Config config;
    config.lib_name = "my_lib";
    NATPY_CHECK_EQ(framework_bundle_id(config), std::string("org.natpy.my-lib"));
    config.lib_bundle_id = "com.example.x";
    NATPY_CHECK_EQ(framework_bundle_id(config), std::string("com.example.x"));
    for (const char* version : {"1", "1.2", "1.2.3"}) NATPY_CHECK_EQ(framework_version(version), std::string(version));
    for (const char* version : {"", "1.2.3.4", "1.", "1.0rc1", ".1"}) {
        NATPY_CHECK_EQ(framework_version(version), std::string("1.0"));
    }
    NATPY_CHECK(same_file_name("LibA.dll", "liba.DLL") && !same_file_name("a", "ab") && !same_file_name("a", "b"));

    // What a program deploys: its own --runtime-file files, then each linked library's.
    LoadedLibraryBundle shared = loaded("s");
    shared.link_dir = (dir.path() / "s").string();
    shared.slot.runtime = {"libs.so", "S.framework"};
    shared.slot.debug = {"s.pdb"};
    LoadedLibraryBundle unused = loaded("u");
    unused.slot.runtime = {"libs.so"};
    write(dir.path() / "s" / "libs.so", "library");
    write(dir.path() / "s" / "s.pdb", "symbols");
    write(dir.path() / "s" / "S.framework" / "S", "binary");
    const std::string data = (dir.path() / "data.bin").string();
    write(data, "data");
    std::string error;
    const auto plan = runtime_deployment({shared, unused}, std::set<std::string>{"s"}, {data}, error);
    NATPY_REQUIRE(plan.has_value());
    NATPY_CHECK_EQ(plan->size(), std::size_t{4});
    NATPY_CHECK(!runtime_deployment({shared, unused}, std::nullopt, {}, error).has_value());
    NATPY_CHECK(contains(error, "next to the output: they share a file name"));

    const std::string app = (dir.path() / "bin" / "app").string();
    Names written;
    NATPY_CHECK_EQ(deploy_files(*plan, app, true, {}, written), std::string());
    NATPY_CHECK_EQ(written.size(), std::size_t{4});
    NATPY_CHECK_EQ(read(dir.path() / "bin" / "libs.so"), std::string("library"));
    NATPY_CHECK_EQ(read(dir.path() / "bin" / "Frameworks" / "S.framework" / "S"), std::string("binary"));
    // Unchanged files stay as they are, and are this build's only when an earlier one of it placed them.
    Names again;
    const Names ours = {fs::absolute(dir.path() / "bin" / "libs.so").lexically_normal().string()};
    NATPY_CHECK_EQ(deploy_files(*plan, app, true, ours, again), std::string());
    NATPY_CHECK_EQ(again.size(), std::size_t{1});
    // A changed framework replaces the old one whole.
    write(dir.path() / "s" / "S.framework" / "S", "newer");
    write(dir.path() / "bin" / "Frameworks" / "S.framework" / "stale", "x");
    NATPY_CHECK_EQ(deploy_files(*plan, app, true, {}, again), std::string());
    NATPY_CHECK(!fs::exists(dir.path() / "bin" / "Frameworks" / "S.framework" / "stale"));
    // Elsewhere a framework sits beside the program.
    NATPY_CHECK_EQ(deploy_files({{(dir.path() / "s" / "S.framework").string(), "S.framework"}}, app, false, {}, again),
                   std::string());
    NATPY_CHECK(fs::exists(dir.path() / "bin" / "S.framework"));

    NATPY_CHECK(contains(deploy_files({{data, "APP"}}, app, false, {}, again), "it has the output's own name"));
    NATPY_CHECK(contains(deploy_files({{data + ".none", "x"}}, app, false, {}, again), "cannot read"));
    fs::create_directories(dir.path() / "bin" / "blocked" / "x");
    NATPY_CHECK(contains(deploy_files({{data, "blocked"}}, app, false, {}, again), "failed to deploy"));
    NATPY_CHECK(contains(deploy_files({{(dir.path() / "s" / "S.framework").string(), "F"}}, data + "/below/app", false,
                                      {}, again), "failed to deploy"));

    // What a link leaves beside a shared library, for --clean.
    write(dir.path() / "s" / "m.lib", "");
    write(dir.path() / "s" / "m.exp", "");
    NATPY_CHECK((shared_library_side_files((dir.path() / "s").string(), {"m.dll", "m.lib", "m.pdb"}) ==
                 Names{(dir.path() / "s" / "m.lib").string(), (dir.path() / "s" / "m.exp").string()}));
    NATPY_CHECK(shared_library_side_files((dir.path() / "s").string(), {"libs.so", "libs.so", ""}).empty());
    // Without a program database the linker is not MSVC's, and an export list beside the library is the user's.
    write(dir.path() / "s" / "libs.exp", "_mine");
    NATPY_CHECK(shared_library_side_files((dir.path() / "s").string(), {"libs.so", "libs.so", ""}).empty());

#if defined(_WIN32)
    // A tree with an open file cannot give way to another: it stays, whole.
    const fs::path busy = dir.path() / "busy";
    write(busy / "held", "old");
    {
        std::ifstream held(busy / "held");
        NATPY_CHECK(!copy_whole(dir.path() / "s" / "S.framework", busy));
    }
    NATPY_CHECK_EQ(read(busy / "held"), std::string("old"));
#endif
}

}  // namespace

int main() {
    test_manifest_round_trip();
    test_overlapping_bundles();
    test_flavors();
    test_compat_mismatch();
    test_load_library_bundle();
    test_load_build_bundles();
    test_dependencies();
    test_links_and_exports();
    test_merge();
    test_deployment();
    return natpy::test::finish("driver_bundles_test");
}
