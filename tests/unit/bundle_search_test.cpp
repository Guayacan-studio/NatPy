// bundle_search_test.cpp -- unit tests of src/driver/bundle_search.{h,cpp}: bundle directory names, scanning a
// directory of bundles, flavor selection, the stdlib precedence and the dependency order; and of the header-only
// src/driver/native_build.h (compile flags per source language, export-flag expansion, a bundle's share of the link
// line, what a library accepts as a link input) and src/driver/pch_freshness.h (when a precompiled header built earlier
// can be used again), which the driver calls and which have no executable of their own.
//
// The bundles are fake: directories with a hand-written `natpylib-manifest.json` (no archives, no interfaces) in a
// per-run temporary directory, which is all the search reads.
//
// Registered directly as its own SCons-built/run executable (builder/scons_main.py, test_cpp), like the other
// unit tests; not part of tests/harness/run_tests.py, which drives whole `natpy` invocations over .py fixtures.

#include <algorithm>
#include <chrono>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <map>
#include <optional>
#include <set>
#include <string>
#include <tuple>
#include <utility>
#include <vector>

#include "../../src/driver/bundle_search.h"
#include "../../src/driver/file_groups.h"
#include "../../src/driver/flavor.h"
#include "../../src/driver/native_build.h"
#include "../../src/driver/pch_freshness.h"
#include "../../src/frontend/json.h"
#include "test_check.h"

namespace fs = std::filesystem;
using natpy::diagnostics::Severity;
using natpy::driver::BundleCandidate;
using natpy::driver::SearchRequest;
using natpy::driver::SearchResult;
using natpy::driver::parse_bundle_dirname;
using natpy::driver::scan_bundle_dir;
using natpy::driver::select_bundles;
using natpy::driver::topo_order;
using natpy::frontend::json::json_quote;

namespace {

using Dependencies = std::vector<std::pair<std::string, std::string>>;

// A per-run scratch directory, removed at the end of the run.
class Scratch {
public:
    Scratch() {
        const auto stamp = std::chrono::steady_clock::now().time_since_epoch().count();
        root_ = fs::temp_directory_path() / ("natpy_bundle_search_test_" + std::to_string(stamp));
        std::error_code ec;
        fs::remove_all(root_, ec);
        fs::create_directories(root_);
    }
    ~Scratch() {
        std::error_code ec;
        fs::remove_all(root_, ec);
    }
    Scratch(const Scratch&) = delete;
    Scratch& operator=(const Scratch&) = delete;

    // A fresh directory `name` under the scratch root, as a string the search takes.
    std::string dir(const std::string& name) const {
        const fs::path path = root_ / name;
        fs::create_directories(path);
        return path.string();
    }

private:
    fs::path root_;
};

std::string dirname_of(const std::string& name, const std::string& version, const std::string& flavor) {
    return name + "-" + version + "+" + flavor + ".natpylib";
}

void write_file(const fs::path& path, const std::string& text) {
    fs::create_directories(path.parent_path());
    std::ofstream out(path, std::ios::binary);
    out << text;
}

std::string manifest_json(const std::string& name, const std::string& version, const std::string& flavor,
                          const Dependencies& dependencies, const std::string& compiler_version,
                          const std::string& distribution, const std::vector<std::string>& platforms) {
    std::string text = "{\"schema_version\": 2, \"name\": " + json_quote(name) + ", \"version\": " + json_quote(version) +
                       ", \"flavor\": " + json_quote(flavor) + ", \"abi_epoch\": 1";
    if (!distribution.empty()) text += ", \"distribution\": " + json_quote(distribution);
    if (!compiler_version.empty()) text += ", \"natpy_compiler_version\": " + json_quote(compiler_version);
    if (!dependencies.empty()) {
        text += ", \"dependencies\": [";
        for (std::size_t i = 0; i < dependencies.size(); ++i) {
            text += std::string(i == 0 ? "" : ", ") + "{\"name\": " + json_quote(dependencies[i].first) +
                    ", \"version\": " + json_quote(dependencies[i].second) + "}";
        }
        text += "]";
    }
    text += ", \"targets\": [";
    for (std::size_t i = 0; i < platforms.size(); ++i) {
        text += std::string(i == 0 ? "" : ", ") + "{\"platform\": " + json_quote(platforms[i]) +
                ", \"backend\": \"gc\", \"link\": [\"lib" + name + ".a\"]}";
    }
    text += "]}";
    return text;
}

// Creates `<parent>/<name>-<version>+<flavor>.natpylib/natpylib-manifest.json`; returns the bundle directory.
std::string add_bundle(const std::string& parent, const std::string& name, const std::string& version,
                       const std::string& flavor, const Dependencies& dependencies = {},
                       const std::string& compiler_version = "", const std::string& distribution = "",
                       const std::vector<std::string>& platforms = {"test-target"}) {
    const fs::path dir = fs::path(parent) / dirname_of(name, version, flavor);
    write_file(dir / "natpylib-manifest.json",
               manifest_json(name, version, flavor, dependencies, compiler_version, distribution, platforms));
    return dir.string();
}

std::string names_of(const std::vector<BundleCandidate>& bundles) {
    std::string out;
    for (const BundleCandidate& bundle : bundles) out += (out.empty() ? "" : ",") + bundle.name;
    return out;
}

std::string flavors_of(const std::vector<BundleCandidate>& bundles) {
    std::string out;
    for (const BundleCandidate& bundle : bundles) out += (out.empty() ? "" : ",") + bundle.name + ":" + bundle.flavor;
    return out;
}

bool has_diagnostic(const SearchResult& result, Severity severity, const std::string& needle) {
    for (const auto& diagnostic : result.diagnostics) {
        if (diagnostic.severity == severity && diagnostic.message.find(needle) != std::string::npos) return true;
    }
    return false;
}

// has_diagnostic for a diagnostic that must be there: a miss prints what the search did report.
bool expect_diagnostic(const SearchResult& result, Severity severity, const std::string& needle) {
    if (has_diagnostic(result, severity, needle)) return true;
    std::fprintf(stderr, "no diagnostic containing \"%s\"; the search reported:\n", needle.c_str());
    for (const auto& diagnostic : result.diagnostics) {
        std::fprintf(stderr, "  %s: %s\n", natpy::diagnostics::severity_name(diagnostic.severity),
                     diagnostic.message.c_str());
    }
    return false;
}

// The request every case starts from: one search directory, an `o0` build, no stdlib.
SearchRequest request_for(const std::string& search_dir) {
    SearchRequest request;
    request.search_dirs = {search_dir};
    request.target = "test-target";
    request.build_flavor = "o0";
    request.use_stdlib = false;
    request.compiler_version = "1.2.0";
    return request;
}

void test_dirnames() {
    // `<name>-<version>+<flavor>.natpylib`
    {
        const auto parts = parse_bundle_dirname("mylib-1.2.0+o3-lto.natpylib");
        NATPY_REQUIRE(parts.has_value());
        NATPY_CHECK_EQ(parts->name, "mylib");
        NATPY_CHECK_EQ(parts->version, "1.2.0");
        NATPY_CHECK_EQ(parts->flavor, "o3-lto");
    }

    // A PEP 440 local version holds a '+' of its own: the flavor follows the LAST one.
    {
        const auto parts = parse_bundle_dirname("natpy_stdlib-1.1.post88+geb61997+o0.natpylib");
        NATPY_REQUIRE(parts.has_value());
        NATPY_CHECK_EQ(parts->name, "natpy_stdlib");
        NATPY_CHECK_EQ(parts->version, "1.1.post88+geb61997");
        NATPY_CHECK_EQ(parts->flavor, "o0");
    }
    {
        const auto parts = parse_bundle_dirname("natpy_stdlib-1.1.post88+geb61997+o0-asan.natpylib");
        NATPY_REQUIRE(parts.has_value());
        NATPY_CHECK_EQ(parts->name, "natpy_stdlib");
        NATPY_CHECK_EQ(parts->version, "1.1.post88+geb61997");
        NATPY_CHECK_EQ(parts->flavor, "o0-asan");
    }

    // A version may hold '-' (the raw `git describe` string some builds still use): the name ends at the first one.
    {
        const auto parts = parse_bundle_dirname("natpy_stdlib-v1.1-88-geb61997-dirty+o0.natpylib");
        NATPY_REQUIRE(parts.has_value());
        NATPY_CHECK_EQ(parts->name, "natpy_stdlib");
        NATPY_CHECK_EQ(parts->version, "v1.1-88-geb61997-dirty");
        NATPY_CHECK_EQ(parts->flavor, "o0");
    }

    // Anything else is not a bundle directory name.
    NATPY_CHECK(!parse_bundle_dirname("mylib-1.2.0+o0").has_value());
    NATPY_CHECK(!parse_bundle_dirname("mylib-1.2.0.natpylib").has_value());
    NATPY_CHECK(!parse_bundle_dirname("mylib+o0.natpylib").has_value());
    NATPY_CHECK(!parse_bundle_dirname("-1.2.0+o0.natpylib").has_value());
    NATPY_CHECK(!parse_bundle_dirname("mylib-1.2.0+.natpylib").has_value());
    NATPY_CHECK(!parse_bundle_dirname("mylib-+o0.natpylib").has_value());
    NATPY_CHECK(!parse_bundle_dirname(".natpylib").has_value());
}

// A manifest that identifies nothing, in a directory whose name does not either, and one that is not an object.
void test_unidentified_bundles() {
    Scratch scratch;
    const std::string dir = scratch.dir("anonymous");
    write_file(fs::path(dir) / "anonymous.natpylib" / "natpylib-manifest.json", "{}");
    write_file(fs::path(dir) / "flavorless.natpylib" / "natpylib-manifest.json", "{\"name\": \"x\"}");
    write_file(fs::path(dir) / "list-1.0+o0.natpylib" / "natpylib-manifest.json", "[]");
    natpy::diagnostics::DiagnosticSink diagnostics;
    NATPY_CHECK(scan_bundle_dir(dir, diagnostics).empty());
    NATPY_REQUIRE(diagnostics.size() == 3);
    for (const auto& diagnostic : diagnostics) {
        const bool object = diagnostic.message.find("list-1.0") == std::string::npos;
        NATPY_CHECK(diagnostic.message.find(object ? "names no library or flavor" : "is not a JSON object") !=
                    std::string::npos);
    }
}

void test_scan() {
    Scratch scratch;
    natpy::diagnostics::DiagnosticSink diagnostics;

    // A missing directory yields nothing, quietly.
    NATPY_CHECK(scan_bundle_dir((fs::path(scratch.dir("empty")) / "missing").string(), diagnostics).empty());
    NATPY_CHECK(scan_bundle_dir(scratch.dir("empty"), diagnostics).empty());
    NATPY_CHECK(diagnostics.empty());

    const std::string dir = scratch.dir("listed");
    add_bundle(dir, "zlib", "2.0", "o3-lto", {{"base", "1.0"}, {"extra", "3"}}, "9.9", "zlib-dist",
               {"plat-a", "plat-b", "plat-a"});
    add_bundle(dir, "alpha", "1.0", "o3-lto");
    add_bundle(dir, "alpha", "1.0", "o0");
    add_bundle(dir, "alpha", "0.9", "o0");
    // Not bundles: a file, a directory without the suffix, and a bundle without a manifest.
    write_file(fs::path(dir) / "notes.txt", "x");
    fs::create_directories(fs::path(dir) / "plain_dir");
    fs::create_directories(fs::path(dir) / "broken-1.0+o0.natpylib");
    // The manifest's values win over the directory name's.
    write_file(fs::path(dir) / "odd-1.0+o0.natpylib" / "natpylib-manifest.json",
               manifest_json("renamed", "7.0", "o2", {}, "", "", {"plat-a"}));
    // A manifest that leaves the identity out falls back to the directory name (a local version holds a '+').
    write_file(fs::path(dir) / "mylocal-1.1.post88+geb61997+o0.natpylib" / "natpylib-manifest.json",
               "{\"schema_version\": 2}");
    // A malformed manifest.
    write_file(fs::path(dir) / "malformed-1.0+o0.natpylib" / "natpylib-manifest.json", "{not json");

    // A trailing separator names the same directory.
    natpy::diagnostics::DiagnosticSink ignored;
    NATPY_CHECK_EQ(scan_bundle_dir(dir + "/", ignored).size(), 6U);

    const std::vector<BundleCandidate> found = scan_bundle_dir(dir, diagnostics);
    // Sorted by name, then version, then flavor.
    NATPY_CHECK_EQ(flavors_of(found),
                   "alpha:o0,alpha:o0,alpha:o3-lto,mylocal:o0,renamed:o2,zlib:o3-lto");
    NATPY_REQUIRE(found.size() == 6);
    NATPY_CHECK_EQ(found[0].version, "0.9");
    NATPY_CHECK_EQ(found[1].version, "1.0");
    NATPY_CHECK_EQ(found[3].version, "1.1.post88+geb61997");
    NATPY_CHECK_EQ(found[4].version, "7.0");

    const BundleCandidate& zlib = found[5];
    NATPY_CHECK_EQ(zlib.dir, (fs::path(dir) / "zlib-2.0+o3-lto.natpylib").string());
    NATPY_CHECK_EQ(zlib.distribution, "zlib-dist");
    NATPY_CHECK_EQ(zlib.compiler_version, "9.9");
    NATPY_REQUIRE(zlib.dependencies.size() == 2);
    NATPY_CHECK_EQ(zlib.dependencies[0].name, "base");
    NATPY_CHECK_EQ(zlib.dependencies[0].version, "1.0");
    NATPY_CHECK_EQ(zlib.dependencies[1].name, "extra");
    NATPY_REQUIRE(zlib.targets.size() == 2);  // distinct platforms, in manifest order
    NATPY_CHECK_EQ(zlib.targets[0], "plat-a");
    NATPY_CHECK_EQ(zlib.targets[1], "plat-b");

    // The two unreadable bundles are skipped, each with a warning that names the directory.
    int skipped = 0;
    for (const auto& diagnostic : diagnostics) {
        NATPY_CHECK(diagnostic.severity == Severity::Warning);
        if (diagnostic.message.find("broken-1.0+o0.natpylib") != std::string::npos ||
            diagnostic.message.find("malformed-1.0+o0.natpylib") != std::string::npos) {
            ++skipped;
        }
    }
    NATPY_CHECK_EQ(skipped, 2);
    NATPY_CHECK_EQ(diagnostics.size(), 2U);
}

void test_flavor_selection() {
    Scratch scratch;
    const std::string dir = scratch.dir("venv");
    const std::string mylib_o0 = add_bundle(dir, "mylib", "1.0.0", "o0");
    const std::string mylib_lto = add_bundle(dir, "mylib", "1.0.0", "o3-lto");
    const std::string other_o0 = add_bundle(dir, "other", "2.0.0", "o0");

    // The build's own flavor, exactly.
    {
        SearchRequest request = request_for(dir);
        const SearchResult result = select_bundles(request);
        NATPY_CHECK(result.ok());
        NATPY_CHECK_EQ(flavors_of(result.searched), "mylib:o0,other:o0");
        NATPY_REQUIRE(result.lib_dirs.size() == 2);
        NATPY_CHECK_EQ(result.lib_dirs[0], mylib_o0);
        NATPY_CHECK_EQ(result.lib_dirs[1], other_o0);
        NATPY_CHECK(!result.stdlib.has_value());
    }

    // A flavor one library lacks is an error naming the library, the flavor and what exists.
    {
        SearchRequest request = request_for(dir);
        request.build_flavor = "o3-lto";
        const SearchResult result = select_bundles(request);
        NATPY_CHECK(!result.ok());
        NATPY_CHECK(expect_diagnostic(result, Severity::Error, "library 'other' flavor 'o3-lto' not found"));
        NATPY_CHECK(expect_diagnostic(result, Severity::Error, "(available: o0)"));
        NATPY_CHECK(!has_diagnostic(result, Severity::Error, "library 'mylib'"));
    }
    // ... and a library with several flavors lists them all, sorted.
    {
        SearchRequest request = request_for(dir);
        request.build_flavor = "o2";
        const SearchResult result = select_bundles(request);
        NATPY_CHECK(!result.ok());
        NATPY_CHECK(expect_diagnostic(result, Severity::Error, "library 'mylib' flavor 'o2' not found"));
        NATPY_CHECK(expect_diagnostic(result, Severity::Error, "(available: o0, o3-lto)"));
    }

    // --lib-flavor <id> applies to every searched library; --lib-flavor <lib>=<id> to one, and wins over it.
    {
        SearchRequest request = request_for(dir);
        request.build_flavor = "o2";
        request.lib_flavors = {{"", "o0"}, {"mylib", "o3-lto"}};
        const SearchResult result = select_bundles(request);
        NATPY_CHECK(result.ok());
        NATPY_CHECK_EQ(flavors_of(result.searched), "mylib:o3-lto,other:o0");
        NATPY_CHECK_EQ(result.lib_dirs[0], mylib_lto);
    }
    // A later entry of the same scope wins.
    {
        SearchRequest request = request_for(dir);
        request.lib_flavors = {{"mylib", "o3-lto"}, {"mylib", "o0"}, {"", "o9"}, {"", "o0"}};
        const SearchResult result = select_bundles(request);
        NATPY_CHECK(result.ok());
        NATPY_CHECK_EQ(flavors_of(result.searched), "mylib:o0,other:o0");
    }
    // An override for a flavor that does not exist is an error like any other.
    {
        SearchRequest request = request_for(dir);
        request.lib_flavors = {{"other", "o3-lto"}};
        const SearchResult result = select_bundles(request);
        NATPY_CHECK(!result.ok());
        NATPY_CHECK(expect_diagnostic(result, Severity::Error, "library 'other' flavor 'o3-lto' not found"));
    }

    // Interface-only runs take the exact flavor when there is one and any other otherwise.
    {
        SearchRequest request = request_for(dir);
        request.build_flavor = "o3-lto";
        request.interface_only = true;
        const SearchResult result = select_bundles(request);
        NATPY_CHECK(result.ok());
        NATPY_CHECK_EQ(flavors_of(result.searched), "mylib:o3-lto,other:o0");
    }
    {
        SearchRequest request = request_for(dir);
        request.build_flavor = "o2";
        request.interface_only = true;
        const SearchResult result = select_bundles(request);
        NATPY_CHECK(result.ok());
        NATPY_CHECK_EQ(flavors_of(result.searched), "mylib:o0,other:o0");
    }
}

void test_explicit_libs_and_stale_installs() {
    Scratch scratch;
    const std::string dir = scratch.dir("venv");
    add_bundle(dir, "mylib", "1.0.0", "o0");
    add_bundle(dir, "other", "2.0.0", "o0");
    const std::string pinned_dir = scratch.dir("pinned");
    const std::string explicit_mylib = add_bundle(pinned_dir, "mylib", "0.5.0", "o0");

    // An explicit --lib comes first, as given, and hides the searched bundle of its name.
    {
        SearchRequest request = request_for(dir);
        request.explicit_libs = {explicit_mylib + "/"};
        const SearchResult result = select_bundles(request);
        NATPY_CHECK(result.ok());
        NATPY_CHECK_EQ(names_of(result.searched), "other");
        NATPY_REQUIRE(result.lib_dirs.size() == 2);
        NATPY_CHECK_EQ(result.lib_dirs[0], explicit_mylib + "/");
        NATPY_CHECK_EQ(fs::path(result.lib_dirs[1]).filename().string(), "other-2.0.0+o0.natpylib");
    }
    // An explicit bundle the search cannot read is not its concern: it stays in the list for the loader to report.
    {
        SearchRequest request = request_for(dir);
        request.explicit_libs = {(fs::path(pinned_dir) / "absent.natpylib").string()};
        const SearchResult result = select_bundles(request);
        NATPY_CHECK(result.ok());
        NATPY_CHECK_EQ(result.lib_dirs.front(), request.explicit_libs.front());
        NATPY_CHECK_EQ(names_of(result.searched), "mylib,other");
    }

    // Two versions of one searched name: a stale install, whatever the flavors.
    const std::string stale_dir = scratch.dir("stale");
    add_bundle(stale_dir, "mylib", "1.0.0", "o0");
    add_bundle(stale_dir, "mylib", "1.1.0", "o3-lto");
    add_bundle(stale_dir, "fine", "3.0", "o0");
    {
        SearchRequest request = request_for(stale_dir);
        const SearchResult result = select_bundles(request);
        NATPY_CHECK(!result.ok());
        NATPY_CHECK(expect_diagnostic(result, Severity::Error, "library 'mylib'"));
        NATPY_CHECK(expect_diagnostic(result, Severity::Error, "stale install; run `uv sync`"));
        NATPY_CHECK(expect_diagnostic(result, Severity::Error, "1.0.0"));
        NATPY_CHECK(expect_diagnostic(result, Severity::Error, "1.1.0"));
    }
    // Two search directories holding different versions are the same case.
    {
        const std::string other_dir = scratch.dir("other_venv");
        add_bundle(other_dir, "mylib", "2.0.0", "o0");
        SearchRequest request = request_for(dir);
        request.search_dirs.push_back(other_dir);
        const SearchResult result = select_bundles(request);
        NATPY_CHECK(!result.ok());
        NATPY_CHECK(expect_diagnostic(result, Severity::Error, "stale install"));
    }
    // Spellings of one version (PEP 440 normalization) and a bundle named by two routes are not stale.
    {
        const std::string spelled_dir = scratch.dir("spelled");
        add_bundle(spelled_dir, "mylib", "1.0", "o0");
        add_bundle(spelled_dir, "mylib", "1.0.0", "o3-lto");
        SearchRequest request = request_for(spelled_dir);
        request.search_dirs.push_back(spelled_dir);
        const SearchResult result = select_bundles(request);
        NATPY_CHECK(result.ok());
        NATPY_CHECK_EQ(flavors_of(result.searched), "mylib:o0");
        NATPY_CHECK(result.diagnostics.empty());
    }
}

void test_search_directory_order() {
    Scratch scratch;

    // The same bundle in two search directories is one library: the first directory's copy.
    const std::string first = scratch.dir("first");
    const std::string second = scratch.dir("second");
    const std::string first_dup = add_bundle(first, "dup", "1.0", "o0");
    add_bundle(second, "dup", "1.0.0", "o0");
    add_bundle(second, "solo", "2.0", "o0");
    {
        SearchRequest request = request_for(first);
        request.search_dirs.push_back(second);
        const SearchResult result = select_bundles(request);
        NATPY_CHECK(result.ok());
        NATPY_CHECK_EQ(names_of(result.searched), "dup,solo");
        NATPY_REQUIRE(result.lib_dirs.size() == 2);
        NATPY_CHECK_EQ(result.lib_dirs[0], first_dup);
    }

    // A dependency that exists but lacks the wanted flavor is reported once, as that, not also as missing.
    const std::string dir = scratch.dir("needs");
    add_bundle(dir, "needs", "1", "o0", {{"base", "1"}});
    add_bundle(dir, "base", "1", "o3-lto");
    {
        SearchRequest request = request_for(dir);
        const SearchResult result = select_bundles(request);
        NATPY_CHECK(!result.ok());
        NATPY_CHECK(expect_diagnostic(result, Severity::Error, "library 'base' flavor 'o0' not found"));
        NATPY_CHECK(!has_diagnostic(result, Severity::Error, "depends on"));
        NATPY_CHECK_EQ(result.diagnostics.size(), 1U);
    }
}

void test_dependencies_and_order() {
    Scratch scratch;

    // A dependency that is nowhere is an error naming it and the way out.
    {
        const std::string dir = scratch.dir("missing_dep");
        add_bundle(dir, "pkgb", "1.0.0", "o0", {{"mypkg", "1.0.0"}});
        SearchRequest request = request_for(dir);
        const SearchResult result = select_bundles(request);
        NATPY_CHECK(!result.ok());
        NATPY_CHECK(expect_diagnostic(result, Severity::Error, "'pkgb'"));
        NATPY_CHECK(expect_diagnostic(result, Severity::Error, "depends on 'mypkg' 1.0.0"));
        NATPY_CHECK(expect_diagnostic(result, Severity::Error, "uv sync"));
        NATPY_CHECK(expect_diagnostic(result, Severity::Error, "test-target"));

        // The same dependency, named by an explicit --lib of another directory, is found ...
        const std::string provider = scratch.dir("provider");
        const std::string mypkg = add_bundle(provider, "mypkg", "1.0.0", "o0");
        request.explicit_libs = {mypkg};
        NATPY_CHECK(select_bundles(request).ok());
        // ... or in a second search directory.
        SearchRequest second = request_for(dir);
        second.search_dirs.push_back(provider);
        const SearchResult second_result = select_bundles(second);
        NATPY_CHECK(second_result.ok());
        NATPY_CHECK_EQ(names_of(second_result.searched), "pkgb,mypkg");
    }
    // The dependencies of an explicit --lib are checked too.
    {
        const std::string provider = scratch.dir("explicit_dep");
        const std::string bundle = add_bundle(provider, "pkgb", "1.0.0", "o0", {{"mypkg", "1.0.0"}});
        SearchRequest request = request_for(scratch.dir("empty"));
        request.explicit_libs = {bundle};
        const SearchResult result = select_bundles(request);
        NATPY_CHECK(!result.ok());
        NATPY_CHECK(expect_diagnostic(result, Severity::Error, "depends on 'mypkg'"));
    }

    // Dependents first, ties by name:
    //   app -> mid, base; mid -> base; alpha and zed are independent.
    {
        const std::string dir = scratch.dir("order");
        add_bundle(dir, "zed", "1", "o0");
        add_bundle(dir, "base", "1", "o0");
        add_bundle(dir, "mid", "1", "o0", {{"base", "1"}});
        add_bundle(dir, "app", "1", "o0", {{"mid", "1"}, {"base", "1"}});
        add_bundle(dir, "alpha", "1", "o0");
        SearchRequest request = request_for(dir);
        const SearchResult result = select_bundles(request);
        NATPY_CHECK(result.ok());
        NATPY_CHECK_EQ(names_of(result.searched), "alpha,app,mid,base,zed");
        NATPY_REQUIRE(result.lib_dirs.size() == 5);
        NATPY_CHECK_EQ(fs::path(result.lib_dirs[3]).filename().string(), "base-1+o0.natpylib");
    }
    // A cycle is an error that names it.
    {
        const std::string dir = scratch.dir("cycle");
        add_bundle(dir, "y", "1", "o0", {{"x", "1"}});
        add_bundle(dir, "x", "1", "o0", {{"y", "1"}});
        add_bundle(dir, "free", "1", "o0");
        SearchRequest request = request_for(dir);
        const SearchResult result = select_bundles(request);
        NATPY_CHECK(!result.ok());
        NATPY_CHECK(expect_diagnostic(result, Severity::Error, "cycle"));
        NATPY_CHECK(expect_diagnostic(result, Severity::Error, "x -> y -> x"));
    }

    // topo_order on its own: the same order, the cycle in `error`, and a dependency outside the set is ignored.
    {
        const auto bundle = [](const std::string& name, std::vector<std::string> dependencies) {
            BundleCandidate candidate;
            candidate.name = name;
            candidate.dir = name + ".natpylib";
            for (const std::string& dependency : dependencies) candidate.dependencies.push_back({dependency, "1", ""});
            return candidate;
        };
        std::string error;
        const auto ordered = topo_order({bundle("c", {"b"}), bundle("b", {"a", "outside"}), bundle("a", {}),
                                         bundle("d", {})}, error);
        NATPY_REQUIRE(ordered.has_value());
        NATPY_CHECK_EQ(names_of(*ordered), "c,b,a,d");

        const auto cyclic = topo_order({bundle("b", {"c"}), bundle("c", {"a"}), bundle("a", {"b"}), bundle("z", {"a"})},
                                       error);
        NATPY_CHECK(!cyclic.has_value());
        NATPY_CHECK_EQ(error, "library bundles depend on each other in a cycle: a -> b -> c -> a");

        const auto self = topo_order({bundle("loop", {"loop"})}, error);
        NATPY_CHECK(!self.has_value());
        NATPY_CHECK_EQ(error, "library bundles depend on each other in a cycle: loop -> loop");

        // A bundle that only depends on a cycle, and one the cycle depends on, are not named.
        NATPY_CHECK(!topo_order({bundle("p", {"q"}), bundle("q", {"p", "leaf"}), bundle("leaf", {}), bundle("a", {"p"})},
                                error).has_value());
        NATPY_CHECK_EQ(error, "library bundles depend on each other in a cycle: p -> q -> p");
        NATPY_CHECK(topo_order({}, error).has_value());
    }
}

// Every flavor carries the same interfaces: a build that links nothing takes the smallest id when its own is missing.
void test_interface_only_flavor() {
    Scratch scratch;
    const std::string first = scratch.dir("first");
    const std::string second = scratch.dir("second");
    add_bundle(first, "lib", "1.0", "o3");
    add_bundle(second, "lib", "1.0", "o1");
    add_bundle(second, "lib", "1.0", "o2");
    SearchRequest request = request_for(first);
    request.search_dirs.push_back(second);
    NATPY_CHECK(expect_diagnostic(select_bundles(request), Severity::Error,
                                  "not found in " + first + " (available: o3), " + second + " (available: o1, o2)"));
    request.interface_only = true;
    const SearchResult result = select_bundles(request);
    NATPY_REQUIRE(result.searched.size() == 1);
    NATPY_CHECK_EQ(result.searched[0].flavor, "o1");
}

void test_stdlib() {
    Scratch scratch;
    const std::string searched = scratch.dir("searched");
    const std::string venv = scratch.dir("venv_stdlib");
    const std::string fixed = scratch.dir("fixed");
    const std::string empty = scratch.dir("empty");

    const auto request_with = [&](const std::string& search, const std::string& venv_dir, const std::string& fixed_dir) {
        SearchRequest request = request_for(search);
        request.use_stdlib = true;
        request.venv_stdlib_dir = venv_dir;
        request.fixed_stdlib_dir = fixed_dir;
        return request;
    };

    // The fixed directory alone: found, and its version is not held to the compiler's.
    add_bundle(fixed, "natpy_stdlib", "0.0.1", "o0");
    const std::string fixed_stdlib = add_bundle(fixed, "natpy_stdlib", "0.0.1", "o3-lto");
    {
        const SearchResult result = select_bundles(request_with(empty, venv, fixed));
        NATPY_CHECK(result.ok());
        NATPY_REQUIRE(result.stdlib.has_value());
        NATPY_CHECK_EQ(result.stdlib->flavor, "o0");
        NATPY_CHECK_EQ(result.lib_dirs.back(), result.stdlib->dir);
        NATPY_CHECK(result.diagnostics.empty());
    }
    // The venv directory beats the fixed one, the search directories beat both.
    const std::string venv_stdlib = add_bundle(venv, "natpy_stdlib", "1.2.0", "o0");
    {
        const SearchResult result = select_bundles(request_with(empty, venv, fixed));
        NATPY_CHECK(result.ok());
        NATPY_REQUIRE(result.stdlib.has_value());
        NATPY_CHECK_EQ(result.stdlib->dir, venv_stdlib);
    }
    const std::string searched_stdlib = add_bundle(searched, "natpy_stdlib", "1.2", "o0");
    add_bundle(searched, "mylib", "1.0.0", "o0");
    {
        const SearchResult result = select_bundles(request_with(searched, venv, fixed));
        NATPY_CHECK(result.ok());
        NATPY_REQUIRE(result.stdlib.has_value());
        NATPY_CHECK_EQ(result.stdlib->dir, searched_stdlib);
        // The stdlib is last, and is not one of the searched libraries.
        NATPY_CHECK_EQ(names_of(result.searched), "mylib");
        NATPY_REQUIRE(result.lib_dirs.size() == 2);
        NATPY_CHECK_EQ(result.lib_dirs[1], searched_stdlib);
        NATPY_CHECK(result.diagnostics.empty());  // `1.2` is the compiler's `1.2.0`
    }
    // --no-stdlib registers nothing, not even a stdlib that sits in a search directory.
    {
        SearchRequest request = request_with(searched, venv, fixed);
        request.use_stdlib = false;
        const SearchResult result = select_bundles(request);
        NATPY_CHECK(result.ok());
        NATPY_CHECK(!result.stdlib.has_value());
        NATPY_CHECK_EQ(names_of(result.searched), "mylib");
        NATPY_CHECK_EQ(result.lib_dirs.size(), 1U);
    }
    // A search directory named twice is one source.
    {
        SearchRequest request = request_with(searched, venv, fixed);
        request.search_dirs = {searched, searched};
        request.venv_stdlib_dir = searched;
        const SearchResult result = select_bundles(request);
        NATPY_CHECK(result.ok());
        NATPY_CHECK(result.diagnostics.empty());
    }

    // The flavor: the first source that has it wins, even when an earlier one has another. (`mylib` keeps its own
    // `o0`, so only the stdlib is under test.)
    {
        SearchRequest request = request_with(searched, venv, fixed);
        request.build_flavor = "o3-lto";
        request.lib_flavors = {{"mylib", "o0"}};
        const SearchResult result = select_bundles(request);
        NATPY_CHECK(result.ok());
        NATPY_REQUIRE(result.stdlib.has_value());
        NATPY_CHECK_EQ(result.stdlib->dir, fixed_stdlib);
    }
    // --stdlib-flavor replaces the build's flavor.
    {
        SearchRequest request = request_with(searched, venv, fixed);
        request.build_flavor = "o3-lto";
        request.lib_flavors = {{"mylib", "o0"}};
        request.stdlib_flavor = "o0";
        const SearchResult result = select_bundles(request);
        NATPY_CHECK(result.ok());
        NATPY_REQUIRE(result.stdlib.has_value());
        NATPY_CHECK_EQ(result.stdlib->dir, searched_stdlib);
    }
    // A flavor nobody has is an error that lists what each place holds ...
    {
        SearchRequest request = request_with(searched, venv, fixed);
        request.build_flavor = "o2";
        const SearchResult result = select_bundles(request);
        NATPY_CHECK(!result.ok());
        NATPY_CHECK(!result.stdlib.has_value());
        NATPY_CHECK(expect_diagnostic(result, Severity::Error, "stdlib flavor 'o2' not found in " + searched + " (available: o0)"));
        NATPY_CHECK(expect_diagnostic(result, Severity::Error, fixed + " (available: o0, o3-lto)"));
        NATPY_CHECK(expect_diagnostic(result, Severity::Error, "Use --stdlib-flavor <id> or --no-stdlib --lib <bundle>."));
    }
    // ... in the plain, single-directory shape too.
    {
        SearchRequest request = request_with(empty, "", fixed);
        request.build_flavor = "o2";
        const SearchResult result = select_bundles(request);
        NATPY_CHECK(!result.ok());
        NATPY_CHECK(expect_diagnostic(result, Severity::Error,
                                   "stdlib flavor 'o2' not found in " + fixed + " (available: o0, o3-lto). Use"));
    }
    // Interface-only runs take any flavor of the first source that has one, unless the flavor was asked for.
    {
        SearchRequest request = request_with(searched, venv, fixed);
        request.build_flavor = "o2";
        request.interface_only = true;
        const SearchResult result = select_bundles(request);
        NATPY_CHECK(result.ok());
        NATPY_REQUIRE(result.stdlib.has_value());
        NATPY_CHECK_EQ(result.stdlib->dir, searched_stdlib);

        request.stdlib_flavor = "o2";
        NATPY_CHECK(!select_bundles(request).ok());
    }
    {
        SearchRequest request = request_with(empty, "", fixed);
        request.build_flavor = "o2";
        request.interface_only = true;
        const SearchResult result = select_bundles(request);
        NATPY_CHECK(result.ok());
        NATPY_REQUIRE(result.stdlib.has_value());
        NATPY_CHECK_EQ(result.stdlib->flavor, "o0");  // the smallest flavor id, deterministically
    }

    // No stdlib anywhere.
    {
        SearchRequest request = request_with(empty, "", "");
        const SearchResult result = select_bundles(request);
        NATPY_CHECK(!result.ok());
        NATPY_CHECK(expect_diagnostic(result, Severity::Error, "no stdlib bundles found (looked in: " + empty + ")"));
    }

    // A searched or venv stdlib must have the compiler's version ...
    {
        const std::string old_search = scratch.dir("old_search");
        add_bundle(old_search, "natpy_stdlib", "1.1.0", "o0");
        SearchRequest request = request_with(old_search, venv, fixed);
        const SearchResult result = select_bundles(request);
        NATPY_CHECK(!result.ok());
        NATPY_CHECK(expect_diagnostic(result, Severity::Error, "align the `natpy` and `natpy-stdlib` pins"));
        NATPY_CHECK(expect_diagnostic(result, Severity::Error, "is version 1.1.0"));
        NATPY_CHECK(expect_diagnostic(result, Severity::Error, "this natpy is 1.2.0"));
    }
    {
        const std::string old_venv = scratch.dir("old_venv");
        add_bundle(old_venv, "natpy_stdlib", "1.3.0", "o0");
        SearchRequest request = request_with(empty, old_venv, fixed);
        const SearchResult result = select_bundles(request);
        NATPY_CHECK(!result.ok());
        NATPY_CHECK(expect_diagnostic(result, Severity::Error, "align the `natpy` and `natpy-stdlib` pins"));
    }
    // ... in its manifest's `natpy_compiler_version` as well, compared as PEP 440 versions.
    {
        const std::string built_dir = scratch.dir("built_by");
        add_bundle(built_dir, "natpy_stdlib", "1.2.0", "o0", {}, "1.0.0");
        SearchRequest request = request_with(built_dir, "", "");
        const SearchResult result = select_bundles(request);
        NATPY_CHECK(!result.ok());
        NATPY_CHECK(expect_diagnostic(result, Severity::Error, "was built by natpy 1.0.0"));

        const std::string same_dir = scratch.dir("built_by_same");
        add_bundle(same_dir, "natpy_stdlib", "V1.2.0", "o0", {}, "1.2.0.0");
        SearchRequest same = request_with(same_dir, "", "");
        const SearchResult same_result = select_bundles(same);
        NATPY_CHECK(same_result.ok());
        NATPY_CHECK(same_result.diagnostics.empty());
    }
    // Versions that are no versions at all are compared as text.
    {
        const std::string odd = scratch.dir("odd_version");
        add_bundle(odd, "natpy_stdlib", "nightly", "o0");
        SearchRequest request = request_with(odd, "", "");
        NATPY_CHECK(!select_bundles(request).ok());
        request.compiler_version = "unknown";
        NATPY_CHECK(!select_bundles(request).ok());
        // A version against one that is none ("unknown" maps to 0+unknown).
        request.compiler_version = "nightly";
        request.search_dirs = {scratch.dir("numbered")};
        add_bundle(request.search_dirs[0], "natpy_stdlib", "1.0", "o0");
        NATPY_CHECK(!select_bundles(request).ok());
    }
    // Two stdlib versions in the search directories are a stale install.
    {
        const std::string stale = scratch.dir("stale_stdlib");
        add_bundle(stale, "natpy_stdlib", "1.2.0", "o0");
        add_bundle(stale, "natpy_stdlib", "1.1.0", "o3-lto");
        const SearchResult result = select_bundles(request_with(stale, "", fixed));
        NATPY_CHECK(!result.ok());
        NATPY_CHECK(expect_diagnostic(result, Severity::Error, "stale install"));
    }
    // What the driver tried is listed where there is nothing, and a bundle of another library is no stdlib.
    {
        SearchRequest request = request_with(empty, "", scratch.dir("others"));
        add_bundle(request.fixed_stdlib_dir, "zlib", "1.0", "o0");
        request.search_dirs.clear();
        request.stdlib_candidates = {"/a/stdlib", "/b/stdlib"};
        NATPY_CHECK(expect_diagnostic(select_bundles(request), Severity::Error, "(looked in: /a/stdlib, /b/stdlib)"));
    }
    // Two bundles of one flavor in the fixed directory are ambiguous.
    {
        const std::string ambiguous = scratch.dir("ambiguous");
        add_bundle(ambiguous, "natpy_stdlib", "0.1.0", "o0");
        add_bundle(ambiguous, "natpy_stdlib", "0.2.0", "o0");
        const SearchResult result = select_bundles(request_with(empty, "", ambiguous));
        NATPY_CHECK(!result.ok());
        NATPY_CHECK(expect_diagnostic(result, Severity::Error, "ambiguous stdlib flavor 'o0'"));
    }
}

void test_compiler_version_warning() {
    Scratch scratch;
    const std::string dir = scratch.dir("venv");
    add_bundle(dir, "old", "1.0.0", "o0", {}, "0.0.1");
    add_bundle(dir, "same", "1.0.0", "o0", {}, "v1.2.0");
    add_bundle(dir, "unstamped", "1.0.0", "o0");
    const std::string explicit_dir = scratch.dir("explicit");
    const std::string explicit_old = add_bundle(explicit_dir, "pinned", "1.0.0", "o0", {}, "0.0.2");

    SearchRequest request = request_for(dir);
    request.explicit_libs = {explicit_old};
    const SearchResult result = select_bundles(request);
    // A different compiler version is a warning: the interface format and the ABI epoch are the hard gates.
    NATPY_CHECK(result.ok());
    NATPY_CHECK(expect_diagnostic(result, Severity::Warning, "library 'old'"));
    NATPY_CHECK(expect_diagnostic(result, Severity::Warning, "library 'pinned'"));
    NATPY_CHECK(expect_diagnostic(result, Severity::Warning, "built by natpy 0.0.1, this is natpy 1.2.0"));
    NATPY_CHECK(!has_diagnostic(result, Severity::Warning, "library 'same'"));
    NATPY_CHECK(!has_diagnostic(result, Severity::Warning, "library 'unstamped'"));
    NATPY_CHECK_EQ(result.diagnostics.size(), 2U);

    // The raw `git describe` spelling is the same version as its PEP 440 form.
    const std::string raw_dir = scratch.dir("raw");
    add_bundle(raw_dir, "raw", "1.0.0", "o0", {}, "v1.1-88-geb61997");
    SearchRequest raw = request_for(raw_dir);
    raw.compiler_version = "1.1.post88+geb61997";
    const SearchResult raw_result = select_bundles(raw);
    NATPY_CHECK(raw_result.ok());
    NATPY_CHECK(raw_result.diagnostics.empty());
}

// ---- src/driver/native_build.h: how a build's native sources and a bundle's link share are decided ----

using Tokens = std::vector<std::string>;

void test_compile_flags_per_language() {
    natpy::cli::Config config;
    config.ccflags = {"-Wall", "--target=x"};
    config.defines = {"A", "B=2", "C=a b"};
    config.cxxflags = {"-fno-rtti"};
    config.cflags = {"-std=c11"};
    config.objcflags = {"-fobjc-arc"};
    const Tokens memory_model = {"-DNATPY_RT_NO_GC"};

    NATPY_CHECK_EQ(natpy::driver::render_defines(config.defines), (Tokens{"-DA", "-DB=2", "-DC=a b"}));

    const natpy::driver::CompileFlags flags = natpy::driver::compose_compile_flags(config, memory_model);
    // ccflags and the defines come first for every language; the rest follows the language.
    NATPY_CHECK_EQ(flags.cxx, (Tokens{"-Wall", "--target=x", "-DA", "-DB=2", "-DC=a b", "-fno-rtti", "-DNATPY_RT_NO_GC"}));
    NATPY_CHECK_EQ(flags.c, (Tokens{"-Wall", "--target=x", "-DA", "-DB=2", "-DC=a b", "-std=c11"}));
    NATPY_CHECK_EQ(flags.objc,
                   (Tokens{"-Wall", "--target=x", "-DA", "-DB=2", "-DC=a b", "-std=c11", "-fobjc-arc"}));
    // Objective-C++ is C++: --cxxflags, --objcflags and the memory model's flags, but not --cflags.
    NATPY_CHECK_EQ(flags.objcxx, (Tokens{"-Wall", "--target=x", "-DA", "-DB=2", "-DC=a b", "-fno-rtti", "-fobjc-arc",
                                         "-DNATPY_RT_NO_GC"}));
    using natpy::backend::SourceLanguage;
    NATPY_CHECK(&flags.for_language(SourceLanguage::Cxx) == &flags.cxx);
    NATPY_CHECK(&flags.for_language(SourceLanguage::C) == &flags.c);
    NATPY_CHECK(&flags.for_language(SourceLanguage::ObjC) == &flags.objc);
    NATPY_CHECK(&flags.for_language(SourceLanguage::ObjCxx) == &flags.objcxx);

    // A sanitizer is folded into --cxxflags by build_config; the C family needs it spelled out to be instrumented too.
    config.sanitizers = {"address", "undefined"};
    config.cxxflags.push_back("-fsanitize=address,undefined");
    const natpy::driver::CompileFlags sanitized = natpy::driver::compose_compile_flags(config, {});
    NATPY_CHECK_EQ(natpy::driver::sanitizer_compile_flags(config), (Tokens{"-fsanitize=address,undefined"}));
    NATPY_CHECK_EQ(sanitized.c.back(), std::string("-fsanitize=address,undefined"));
    NATPY_CHECK_EQ(sanitized.objc.back(), std::string("-fsanitize=address,undefined"));
    NATPY_CHECK_EQ(sanitized.cxx.back(), std::string("-fsanitize=address,undefined"));
    NATPY_CHECK_EQ(sanitized.objcxx[sanitized.objcxx.size() - 2], std::string("-fsanitize=address,undefined"));
    config.sanitizers.clear();
    NATPY_CHECK(natpy::driver::sanitizer_compile_flags(config).empty());
#if defined(_WIN32)
    // cl.exe takes only AddressSanitizer, spelled /fsanitize=address (build_config does the same).
    config.sanitizers = {"address"};
    config.windows_toolchain = "msvc";
    NATPY_CHECK_EQ(natpy::driver::sanitizer_compile_flags(config), (Tokens{"/fsanitize=address"}));
    config.sanitizers.clear();
    config.windows_toolchain = "mingw";
#endif

    // Without any flag the lists hold only what the memory model adds, to the C++ family alone.
    const natpy::cli::Config bare{};
    const natpy::driver::CompileFlags bare_flags = natpy::driver::compose_compile_flags(bare, memory_model);
    NATPY_CHECK_EQ(bare_flags.cxx, memory_model);
    NATPY_CHECK_EQ(bare_flags.objcxx, memory_model);
    NATPY_CHECK(bare_flags.c.empty());
    NATPY_CHECK(bare_flags.objc.empty());

    // The compiler of an extra source: --cc for C and Objective-C when given, the --cxx driver for the rest.
    config.cxx = "clang++";
    NATPY_CHECK_EQ(natpy::driver::extra_source_compiler(config, SourceLanguage::C), std::string("clang++"));
    config.cc = "gcc";
    NATPY_CHECK_EQ(natpy::driver::extra_source_compiler(config, SourceLanguage::C), std::string("gcc"));
    NATPY_CHECK_EQ(natpy::driver::extra_source_compiler(config, SourceLanguage::ObjC), std::string("gcc"));
    NATPY_CHECK_EQ(natpy::driver::extra_source_compiler(config, SourceLanguage::Cxx), std::string("clang++"));
    NATPY_CHECK_EQ(natpy::driver::extra_source_compiler(config, SourceLanguage::ObjCxx), std::string("clang++"));

    // Objects go under the output directory, never next to the source; the index keeps same-named sources apart.
    NATPY_CHECK_EQ(natpy::driver::extra_object_path("out", 0, "native/glue.c"), std::string("out/__natpy_extra__/0_glue.o"));
    NATPY_CHECK_EQ(natpy::driver::extra_object_path("out", 12, "other/dir/glue.mm"),
                   std::string("out/__natpy_extra__/12_glue.o"));
    NATPY_CHECK_EQ(std::string(natpy::driver::language_label(SourceLanguage::ObjCxx)), std::string("Objective-C++"));
}

// ---- src/driver/file_groups.h: which files a file group selects, and what a selected file compiles with ----

void test_file_groups() {
    using natpy::cli::FileGroup;
    using natpy::driver::FileGroupMembers;
    using natpy::driver::expand_file_groups;
    using natpy::driver::file_group_key;
    using natpy::driver::tu_settings;

    Scratch scratch;
    const fs::path root = scratch.dir("groups");
    for (const char* file : {"src/hot/a.py", "src/hot/deep/b.py", "src/cold/c.py", "native/fast.c", "native/slow.c"}) {
        write_file(root / file, "x\n");
    }
    std::set<std::string> sources;
    for (const char* file : {"src/hot/a.py", "src/hot/deep/b.py", "src/cold/c.py", "native/fast.c", "native/slow.c"}) {
        sources.insert(file_group_key(root / file));
    }
    const auto key = [&](const char* file) { return file_group_key(root / file); };

    // The key is absolute and normalized, so a path spelled with `..` or a relative base meets the same file.
    NATPY_CHECK_EQ(file_group_key(root / "src" / "hot" / ".." / "hot" / "a.py"), key("src/hot/a.py"));
    NATPY_CHECK(fs::path(key("src/hot/a.py")).is_absolute());

    FileGroup hot;
    hot.globs = {"src/hot/**/*.py", "native/fast.c"};
    hot.optimize = "3";
    hot.flags = {"-ffast-math"};
    FileGroup replaced;
    replaced.globs = {(root / "src" / "hot" / "a.py").string()};  // an absolute glob
    replaced.replace_flags = true;
    replaced.flags = {"-DONLY=1"};
    replaced.lto = false;
    const std::vector<FileGroup> groups = {hot, replaced};

    // Relative globs resolve against the base; each group's files are the ones its globs select among the sources.
    const FileGroupMembers selected = expand_file_groups(groups, root, sources, /*build_flto=*/true);
    NATPY_CHECK_EQ(selected.error, std::string());
    NATPY_REQUIRE(selected.members.size() == 2u);
    NATPY_CHECK(selected.members[0] == (std::set<std::string>{key("src/hot/a.py"), key("src/hot/deep/b.py"), key("native/fast.c")}));
    NATPY_CHECK(selected.members[1] == (std::set<std::string>{key("src/hot/a.py")}));

    // A glob that selects no source of the build is an error naming it; so is lto on in a build that is not LTO.
    {
        FileGroup nothing;
        nothing.globs = {"src/hot/*.py", "src/missing/*.py"};
        nothing.optimize = "3";
        const FileGroupMembers bad = expand_file_groups({nothing}, root, sources, true);
        NATPY_CHECK(bad.error.find("'src/missing/*.py' matches no source file") != std::string::npos);
        // A file that exists but is not among the build's sources selects nothing either.
        std::set<std::string> fewer = {key("src/hot/a.py")};
        FileGroup unused;
        unused.globs = {"src/cold/c.py"};
        unused.optimize = "0";
        NATPY_CHECK(!expand_file_groups({unused}, root, fewer, true).error.empty());
        FileGroup lto_on;
        lto_on.globs = {"src/hot/a.py"};
        lto_on.lto = true;
        NATPY_CHECK(expand_file_groups({lto_on}, root, sources, false).error.find("--group-lto") != std::string::npos);
        NATPY_CHECK(expand_file_groups({lto_on}, root, sources, true).error.empty());
    }

    natpy::cli::Config config;
    config.optimize = "s";
    config.flto = true;
    config.ccflags = {"-Wall"};
    config.defines = {"D=1"};
    config.cxxflags = {"-fno-rtti"};
    config.cflags = {"-std=c11"};
    const Tokens memory_model = {"-DNATPY_RT_NO_GC"};
    const natpy::driver::CompileFlags build = natpy::driver::compose_compile_flags(config, memory_model);

    // A file no group selects takes the build's settings untouched, and is not marked grouped.
    {
        const natpy::driver::TuSettings plain = tu_settings(config, memory_model, build, groups, selected, key("src/cold/c.py"));
        NATPY_CHECK(!plain.grouped);
        NATPY_CHECK_EQ(plain.optimize, std::string("s"));
        NATPY_CHECK(plain.flto);
        NATPY_CHECK_EQ(plain.flags.cxx, build.cxx);
    }
    // One group: its optimization replaces the build's, its flags come after every flag of the build.
    {
        const natpy::driver::TuSettings only_hot =
            tu_settings(config, memory_model, build, groups, selected, key("src/hot/deep/b.py"));
        NATPY_CHECK(only_hot.grouped);
        NATPY_CHECK_EQ(only_hot.optimize, std::string("3"));
        NATPY_CHECK(only_hot.flto);  // the group left lto alone
        NATPY_CHECK_EQ(only_hot.flags.cxx, (Tokens{"-Wall", "-DD=1", "-fno-rtti", "-DNATPY_RT_NO_GC", "-ffast-math"}));
        NATPY_CHECK_EQ(only_hot.flags.c, (Tokens{"-Wall", "-DD=1", "-std=c11", "-ffast-math"}));
        NATPY_CHECK_EQ(only_hot.flags.objcxx.back(), std::string("-ffast-math"));
        NATPY_CHECK_EQ(natpy::driver::tu_settings(config, memory_model, build, groups, selected, key("native/fast.c")).optimize,
                       std::string("3"));
    }
    // Two groups select a.py: the later one replaces the build's own flags (defines, the memory model's flags stay),
    // drops the flags the earlier group added, and turns lto off; the optimization of the earlier one survives.
    {
        const natpy::driver::TuSettings both = tu_settings(config, memory_model, build, groups, selected, key("src/hot/a.py"));
        NATPY_CHECK(both.grouped);
        NATPY_CHECK_EQ(both.optimize, std::string("3"));
        NATPY_CHECK(!both.flto);
        NATPY_CHECK_EQ(both.flags.cxx, (Tokens{"-DD=1", "-DNATPY_RT_NO_GC", "-DONLY=1"}));
        NATPY_CHECK_EQ(both.flags.c, (Tokens{"-DD=1", "-DONLY=1"}));
    }
    // A replacement keeps the sanitizer flag, which build_config folded into the C++ flags.
    {
        natpy::cli::Config sanitized = config;
        sanitized.sanitizers = {"address"};
        sanitized.cxxflags.push_back("-fsanitize=address");
        const natpy::driver::CompileFlags sanitized_build = natpy::driver::compose_compile_flags(sanitized, memory_model);
        const natpy::driver::TuSettings both =
            tu_settings(sanitized, memory_model, sanitized_build, groups, selected, key("src/hot/a.py"));
        NATPY_CHECK(std::find(both.flags.cxx.begin(), both.flags.cxx.end(), "-fsanitize=address") != both.flags.cxx.end());
        NATPY_CHECK(std::find(both.flags.c.begin(), both.flags.c.end(), "-fsanitize=address") != both.flags.c.end());
    }
}

void test_export_flag_expansion() {
    const std::map<std::string, std::string> environment = {{"SDK", "/opt/sdk"}, {"EMPTY", ""}, {"A", "a"}};
    const natpy::driver::EnvLookup lookup = [&](const std::string& name) -> std::optional<std::string> {
        const auto it = environment.find(name);
        if (it == environment.end()) return std::nullopt;
        return it->second;
    };
    auto expand = [&](const std::string& flag) { return natpy::driver::expand_export_flag(flag, lookup); };

    // Text without a variable is untouched, a lone '$' included.
    NATPY_CHECK_EQ(expand("-lm").value, std::string("-lm"));
    NATPY_CHECK_EQ(expand("-Wl,-rpath,$ORIGIN").value, std::string("-Wl,-rpath,$ORIGIN"));
    NATPY_CHECK_EQ(expand("cost$").value, std::string("cost$"));
    NATPY_CHECK_EQ(expand("").value, std::string());

    // ${NAME}, ${NAME:-default}, $$.
    NATPY_CHECK_EQ(expand("-L${SDK}/lib").value, std::string("-L/opt/sdk/lib"));
    NATPY_CHECK_EQ(expand("${A}${SDK}").value, std::string("a/opt/sdk"));
    NATPY_CHECK_EQ(expand("${MISSING:-fallback}").value, std::string("fallback"));
    NATPY_CHECK_EQ(expand("${SDK:-fallback}").value, std::string("/opt/sdk"));
    NATPY_CHECK_EQ(expand("-x${MISSING:-}").value, std::string("-x"));
    NATPY_CHECK_EQ(expand("${MISSING:-$ORIGIN/lib}").value, std::string("$ORIGIN/lib"));
    NATPY_CHECK_EQ(expand("${MISSING:-x}y}").value, std::string("xy}"));  // a default ends at the first '}'
    NATPY_CHECK_EQ(expand("$$HOME is $${SDK}").value, std::string("$HOME is ${SDK}"));
    // A variable that is defined but empty is defined: without a default it expands to nothing. `:-` is POSIX's (and the
    // pyproject.toml interpolation's), so its default stands in for an empty value as for an unset one.
    NATPY_CHECK_EQ(expand("${EMPTY}").value, std::string());
    NATPY_CHECK(expand("${EMPTY}").ok);
    NATPY_CHECK_EQ(expand("${EMPTY:-fallback}").value, std::string("fallback"));
    NATPY_CHECK_EQ(expand("-L${EMPTY:-/opt/default}/lib").value, std::string("-L/opt/default/lib"));
    NATPY_CHECK_EQ(expand("-x${EMPTY:-}").value, std::string("-x"));
    // The result is one argument: whitespace is kept, never split.
    NATPY_CHECK_EQ(expand("-framework ${A}").value, std::string("-framework a"));

    // An undefined variable without a default names itself in the error.
    const natpy::driver::ExportFlagExpansion undefined = expand("-L${MISSING}/lib");
    NATPY_CHECK(!undefined.ok);
    NATPY_CHECK_EQ(undefined.variable, std::string("MISSING"));
    NATPY_CHECK(undefined.error.find("MISSING") != std::string::npos);

    // Malformed references are errors too.
    for (const char* bad : {"${SDK", "${}", "${1X}", "${A-B}", "${a b}", "-L${"}) {
        const natpy::driver::ExportFlagExpansion r = expand(bad);
        NATPY_CHECK(!r.ok);
        NATPY_CHECK(r.variable.empty());
        NATPY_CHECK(!r.error.empty());
    }

    // The process environment is the default lookup.
    NATPY_CHECK(!natpy::driver::process_environment("NATPY_NATIVE_BUILD_TEST_SURELY_UNDEFINED").has_value());
}

// ---- the compile settings a build's bundles export (native_build.h) ----

void test_exported_compile_settings() {
    using natpy::driver::BundleCompileExports;
    using natpy::driver::ExportedCompileSettings;
    const std::map<std::string, std::string> environment = {{"SDK", "/opt/sdk"}, {"INC", "/opt/inc"}, {"EMPTY", ""}};
    const natpy::driver::EnvLookup lookup = [&](const std::string& name) -> std::optional<std::string> {
        const auto it = environment.find(name);
        if (it == environment.end()) return std::nullopt;
        return it->second;
    };
    const auto collect = [&](const std::vector<BundleCompileExports>& bundles, std::string& error) {
        return natpy::driver::collect_exported_compile_settings(bundles, lookup, error);
    };
    std::string error;

    // Library order is dependents first: the bundle that builds on the others is listed before them, the stdlib last.
    const BundleCompileExports app_lib{"app_lib", {"-DAPP_LIB=1"}, {"LEVEL=3", "ONLY_APP"}, {"${INC}/app"}};
    const BundleCompileExports mid{"mid", {"-isysroot", "${SDK}"}, {"LEVEL=2", "MID"}, {"${INC}/mid", "${INC}/shared"}};
    const BundleCompileExports base{"base", {"-isysroot", "${SDK}"}, {"LEVEL=1"}, {"${INC}/base", "${INC}/shared"}};

    // ccflags: dependencies first; the identical list of the bundle above it is not applied twice, and no single
    // token is ever de-duplicated.
    const std::optional<ExportedCompileSettings> all = collect({app_lib, mid, base}, error);
    NATPY_REQUIRE(all.has_value());
    NATPY_CHECK_EQ(all->ccflags, (Tokens{"-isysroot", "/opt/sdk", "-DAPP_LIB=1"}));
    // defines: merged by name, a dependent replacing the dependency in place; first-seen order otherwise.
    NATPY_CHECK_EQ(all->defines, (Tokens{"LEVEL=3", "MID", "ONLY_APP"}));
    // include directories: dependencies first, exact duplicates removed.
    NATPY_CHECK_EQ(all->include_dirs, (Tokens{"/opt/inc/base", "/opt/inc/shared", "/opt/inc/mid", "/opt/inc/app"}));
    const std::optional<ExportedCompileSettings> none = collect({BundleCompileExports{"plain", {}, {}, {}}}, error);
    NATPY_REQUIRE(none.has_value());
    NATPY_CHECK(none->ccflags.empty() && none->defines.empty() && none->include_dirs.empty());
    const std::optional<ExportedCompileSettings> pairs =
        collect({BundleCompileExports{"x", {"-arch", "arm64"}, {}, {}}, BundleCompileExports{"y", {"-arch", "x86_64"}, {}, {}}}, error);
    NATPY_REQUIRE(pairs.has_value());
    NATPY_CHECK_EQ(pairs->ccflags, (Tokens{"-arch", "x86_64", "-arch", "arm64"}));  // y is a dependency of x

    // An empty expansion is dropped; a default stands in for an unset or empty variable.
    const std::optional<ExportedCompileSettings> optional_inc = collect(
        {BundleCompileExports{"opt", {"${EMPTY}", "-I${MISSING:-/usr/local/include}"}, {}, {"${EMPTY}", "${EMPTY:-/fallback}"}}}, error);
    NATPY_REQUIRE(optional_inc.has_value());
    NATPY_CHECK_EQ(optional_inc->ccflags, (Tokens{"-I/usr/local/include"}));
    NATPY_CHECK_EQ(optional_inc->include_dirs, (Tokens{"/fallback"}));

    // An undefined variable names the bundle and the variable; so does a malformed reference.
    NATPY_CHECK(!collect({BundleCompileExports{"needs_sdk", {"-isysroot", "${NO_SUCH_SDK}"}, {}, {}}}, error).has_value());
    NATPY_CHECK(error.find("library bundle 'needs_sdk'") != std::string::npos);
    NATPY_CHECK(error.find("NO_SUCH_SDK") != std::string::npos);
    error.clear();
    NATPY_CHECK(!collect({BundleCompileExports{"inc", {}, {}, {"${NO_SUCH_INC}/include"}}}, error).has_value());
    NATPY_CHECK(error.find("'inc'") != std::string::npos && error.find("NO_SUCH_INC") != std::string::npos);
    error.clear();
    NATPY_CHECK(!collect({BundleCompileExports{"def", {}, {"V=${NO_SUCH_VALUE}"}, {}}}, error).has_value());
    NATPY_CHECK(error.find("NO_SUCH_VALUE") != std::string::npos);
    NATPY_CHECK(!collect({BundleCompileExports{"bad", {"${SDK"}, {}, {}}}, error).has_value());
    // A define whose name is no identifier once expanded is refused.
    error.clear();
    NATPY_CHECK(!collect({BundleCompileExports{"name", {}, {"${SDK}=1"}, {}}}, error).has_value());
    NATPY_CHECK(error.find("not NAME or NAME=VALUE") != std::string::npos);

    // Composition: exported flags before the build's own ccflags, exported defines merged under the build's -D.
    natpy::cli::Config config;
    config.ccflags = {"-Wall"};
    config.defines = {"LEVEL=9", "OWN"};
    config.cxxflags = {"-fno-rtti"};
    config.cflags = {"-std=c11"};
    const Tokens memory_model = {"-DNATPY_RT_NO_GC"};
    const natpy::driver::CompileFlags composed = natpy::driver::compose_compile_flags(config, memory_model, *all);
    NATPY_CHECK_EQ(composed.cxx, (Tokens{"-isysroot", "/opt/sdk", "-DAPP_LIB=1", "-Wall", "-DLEVEL=9", "-DMID", "-DONLY_APP",
                                         "-DOWN", "-fno-rtti", "-DNATPY_RT_NO_GC"}));
    NATPY_CHECK_EQ(composed.c, (Tokens{"-isysroot", "/opt/sdk", "-DAPP_LIB=1", "-Wall", "-DLEVEL=9", "-DMID", "-DONLY_APP",
                                       "-DOWN", "-std=c11"}));
    NATPY_CHECK_EQ(composed.objc.front(), std::string("-isysroot"));
    NATPY_CHECK_EQ(composed.objcxx.front(), std::string("-isysroot"));
    // Without exports the composition is what it always was.
    NATPY_CHECK_EQ(natpy::driver::compose_compile_flags(config, memory_model).cxx,
                   natpy::driver::compose_compile_flags(config, memory_model, ExportedCompileSettings{}).cxx);

    // A file group that replaces the build's flags drops --ccflags & co. but never the exported settings.
    std::vector<natpy::cli::FileGroup> groups(1);
    groups[0].globs = {"hot.py"};
    groups[0].replace_flags = true;
    groups[0].flags = {"-O3"};
    natpy::driver::FileGroupMembers selected;
    selected.members.resize(1);
    const std::string key = natpy::driver::file_group_key("hot.py");
    selected.members[0].insert(key);
    const natpy::driver::CompileFlags build = natpy::driver::compose_compile_flags(config, memory_model, *all);
    const natpy::driver::TuSettings hot =
        natpy::driver::tu_settings(config, memory_model, build, groups, selected, key, *all);
    NATPY_CHECK(hot.grouped);
    NATPY_CHECK_EQ(hot.flags.cxx, (Tokens{"-isysroot", "/opt/sdk", "-DAPP_LIB=1", "-DLEVEL=9", "-DMID", "-DONLY_APP",
                                          "-DOWN", "-DNATPY_RT_NO_GC", "-O3"}));
    NATPY_CHECK_EQ(hot.flags.c, (Tokens{"-isysroot", "/opt/sdk", "-DAPP_LIB=1", "-DLEVEL=9", "-DMID", "-DONLY_APP",
                                        "-DOWN", "-O3"}));
}

void test_literal_absolute_paths() {
    using natpy::driver::is_relative_literal_include_dir;
    using natpy::driver::looks_like_literal_absolute_path;
    // Windows and POSIX absolute paths, bare or behind a path-taking prefix or a `NAME=`.
    for (const char* flagged : {"C:\\sdk\\include", "c:/sdk/include", "D:\\", "\\\\server\\share\\inc", "/usr/include",
                                "/opt/sdk/include", "-I/opt/sdk/include", "-IC:\\sdk\\include", "-isystem/usr/include",
                                "-isystem /usr/include", "-isysroot/Applications/Xcode.app/SDK", "--sysroot=/opt/sdk",
                                "/IC:\\sdk", "/imsvc C:\\sdk\\um", "-F/Library/Frameworks", "-L/opt/lib", "/LIBPATH:D:\\lib",
                                "-iquote/a/b", "NAME=/abs/path/x", "--include-dir=C:\\a", "-DROOT=C:/proj"}) {
        if (!looks_like_literal_absolute_path(flagged)) {
            natpy::test::report_failure(__FILE__, __LINE__, std::string("not flagged: ") + flagged);
        }
    }
    // Flags that merely begin with '/', variables, relative paths and plain values are not literal absolute paths.
    for (const char* fine : {"/W4", "/Zc:wchar_t", "/std:c++20", "/EHsc", "/MD", "-DNAME=1", "-Wall", "-O2", "NAME", "",
                             "${SDK}/include", "-I${SDK}/include", "-isysroot", "-isysroot ${SDK}", "--sysroot=${SDK}/target",
                             "${SDK:-/opt/sdk}/include", "-I${INC:-/usr/local/include}", "$$/usr/include", "-Iinclude",
                             "-I../include", "include/dir", "-target", "arm64-apple-ios16.3", "/opt", "-DPATH=${P}/x"}) {
        if (looks_like_literal_absolute_path(fine)) {
            natpy::test::report_failure(__FILE__, __LINE__, std::string("flagged: ") + fine);
        }
    }

    // A relative include directory with no variable would be resolved against the consumer's working directory.
    for (const char* relative : {"include", "native/include", "../include", ".", "$ORIGIN/inc", "C", "dir\\inc"}) {
        NATPY_CHECK(is_relative_literal_include_dir(relative));
    }
    for (const char* fine : {"${SDK}/include", "${SDK:-include}", "/abs/include", "C:\\abs", "\\\\server\\share", "/opt", ""}) {
        NATPY_CHECK(!is_relative_literal_include_dir(fine));
    }
}

void test_bundle_link_arguments() {
    const natpy::driver::EnvLookup lookup = [](const std::string& name) -> std::optional<std::string> {
        if (name == "SDK") return std::string("/opt/sdk");
        return std::nullopt;
    };
    const std::string link_dir = (fs::path("bundles") / "lib" / "t" / "gc").string();
    auto in_slot = [&](const std::string& file) { return (fs::path(link_dir) / file).string(); };

    // GNU: lib<name>.a is -l<name> after one -L; any other archive is linked by its full path; the export flags
    // follow the archives, expanded, and an empty expansion is dropped.
    {
        Tokens out = {"earlier"};
        const natpy::driver::BundleLinkResult r = natpy::driver::bundle_link_arguments(
            "mylib", link_dir, {"libmylib.a", "vendor.a", "libextra.a"}, {"-L${SDK}/lib", "${GONE:-}", "-lm"}, false,
            lookup, out);
        NATPY_CHECK(r.ok);
        NATPY_CHECK_EQ(out, (Tokens{"earlier", "-L" + link_dir, "-lmylib", in_slot("vendor.a"), "-lextra", "-L/opt/sdk/lib",
                                    "-lm"}));
    }
    // "lib.a" has no name to hand to -l, and neither has a name without the lib prefix.
    {
        Tokens out;
        NATPY_CHECK(natpy::driver::bundle_link_arguments("x", link_dir, {"lib.a", "mylib.a"}, {}, false, lookup, out).ok);
        NATPY_CHECK_EQ(out, (Tokens{"-L" + link_dir, in_slot("lib.a"), in_slot("mylib.a")}));
    }
    // MSVC: full paths only, no -L, whatever the extension.
    {
        Tokens out;
        NATPY_CHECK(natpy::driver::bundle_link_arguments("mylib", link_dir, {"mylib.lib", "libvendor.a"}, {"/NOLOGO"},
                                                         true, lookup, out)
                        .ok);
        NATPY_CHECK_EQ(out, (Tokens{in_slot("mylib.lib"), in_slot("libvendor.a"), "/NOLOGO"}));
    }
    // An undefined variable is a usage error (2) that names the bundle and the variable and leaves `out` alone.
    {
        Tokens out = {"earlier"};
        const natpy::driver::BundleLinkResult r =
            natpy::driver::bundle_link_arguments("mylib", link_dir, {"libmylib.a"}, {"${NOPE}"}, false, lookup, out);
        NATPY_CHECK(!r.ok);
        NATPY_CHECK_EQ(r.exit_code, 2);
        NATPY_CHECK(r.error.find("mylib") != std::string::npos);
        NATPY_CHECK(r.error.find("NOPE") != std::string::npos);
        NATPY_CHECK_EQ(out, (Tokens{"earlier"}));
    }
    // A slot with no archive is a backend error (3).
    {
        Tokens out;
        const natpy::driver::BundleLinkResult r = natpy::driver::bundle_link_arguments("mylib", link_dir, {}, {}, false, lookup, out);
        NATPY_CHECK(!r.ok);
        NATPY_CHECK_EQ(r.exit_code, 3);
        NATPY_CHECK(out.empty());
    }
}

// The bundle's own archive is cut into parts by object bytes, in order, and only past the limit (library-bundles.md
// §5.1); the first part keeps the name of the single archive.
void test_archive_split() {
    using natpy::driver::archive_part_name;
    using natpy::driver::archive_split_limit;
    using natpy::driver::partition_archive_members;
    using Groups = std::vector<std::vector<std::string>>;
    const Tokens objects = {"a.o", "b.o", "c.o", "d.o"};

    NATPY_CHECK_EQ(partition_archive_members(objects, {10, 20, 30, 40}, 0), (Groups{objects}));
    NATPY_CHECK_EQ(partition_archive_members(objects, {10, 20, 30, 40}, 100), (Groups{objects}));
    NATPY_CHECK_EQ(partition_archive_members(objects, {10, 20, 30, 40}, 60), (Groups{{"a.o", "b.o", "c.o"}, {"d.o"}}));
    NATPY_CHECK_EQ(partition_archive_members(objects, {10, 20, 30, 40}, 30), (Groups{{"a.o", "b.o"}, {"c.o"}, {"d.o"}}));
    // An object over the limit has a group of its own, and the one after it starts another.
    NATPY_CHECK_EQ(partition_archive_members(objects, {10, 500, 10, 10}, 30), (Groups{{"a.o"}, {"b.o"}, {"c.o", "d.o"}}));
    NATPY_CHECK_EQ(partition_archive_members(objects, {1, 1, 1, 1}, 1), (Groups{{"a.o"}, {"b.o"}, {"c.o"}, {"d.o"}}));
    NATPY_CHECK(partition_archive_members({}, {}, 10).empty());
    // A size near the top of the range does not wrap the running sum.
    NATPY_CHECK_EQ(partition_archive_members({"a.o", "b.o"}, {5, UINTMAX_MAX - 2}, UINTMAX_MAX - 1),
                   (Groups{{"a.o"}, {"b.o"}}));

    NATPY_CHECK_EQ(archive_part_name("mylib.lib", 0), std::string("mylib.lib"));
    NATPY_CHECK_EQ(archive_part_name("mylib.lib", 1), std::string("mylib_2.lib"));
    NATPY_CHECK_EQ(archive_part_name("libmylib.a", 2), std::string("libmylib_3.a"));
    NATPY_CHECK(natpy::driver::is_gnu_library_name(archive_part_name("libmylib.a", 1)));

    // lib.exe is split at 1.5 GiB by default, ar/llvm-ar never; a positive override applies to both.
    NATPY_CHECK_EQ(archive_split_limit(true, nullptr), natpy::driver::kMsvcArchiveMaxObjectBytes);
    NATPY_CHECK_EQ(archive_split_limit(false, nullptr), std::uintmax_t{0});
    NATPY_CHECK_EQ(archive_split_limit(false, "4096"), std::uintmax_t{4096});
    NATPY_CHECK_EQ(archive_split_limit(true, "4096"), std::uintmax_t{4096});
    for (const char* ignored : {"", "0", "-5", "12k", "abc"}) {
        NATPY_CHECK_EQ(archive_split_limit(false, ignored), std::uintmax_t{0});
        NATPY_CHECK_EQ(archive_split_limit(true, ignored), natpy::driver::kMsvcArchiveMaxObjectBytes);
    }
    NATPY_CHECK(natpy::driver::kMsvcArchiveMaxObjectBytes < (std::uintmax_t{1} << 32));
}

void test_library_link_inputs() {
    using natpy::driver::LinkInputKind;
    using natpy::driver::classify_link_input;
    NATPY_CHECK(classify_link_input("vendor/libsdk.a") == LinkInputKind::Archive);
    NATPY_CHECK(classify_link_input("C:\\sdk\\sdk.LIB") == LinkInputKind::Archive);
    NATPY_CHECK(classify_link_input("libwrap.dll.a") == LinkInputKind::Archive);
    NATPY_CHECK(classify_link_input("a.o") == LinkInputKind::Object);
    NATPY_CHECK(classify_link_input("build\\glue.OBJ") == LinkInputKind::Object);
    for (const char* shared : {"libfoo.so", "libfoo.so.1.2", "foo.dylib", "Foo.DLL", "foo.tbd", "dir.a/libfoo.so"}) {
        NATPY_CHECK(classify_link_input(shared) == LinkInputKind::SharedLibrary);
    }
    for (const char* other : {"readme.txt", "noextension", "x.framework", ".a"}) {
        NATPY_CHECK(classify_link_input(other) == LinkInputKind::Unsupported);
    }
    NATPY_CHECK(natpy::driver::rejected_library_link_input_message("libfoo.so", LinkInputKind::SharedLibrary)
                    .find("--export-ldflag") != std::string::npos);
    NATPY_CHECK(natpy::driver::rejected_library_link_input_message("x.txt", LinkInputKind::Unsupported)
                    .find("x.txt") != std::string::npos);

    // A slot holds one file per name: two different paths with the same file name collide, one path named twice does not.
    NATPY_CHECK(!natpy::driver::find_file_name_collision({"a/x.a", "a/x.a"}).has_value());
    NATPY_CHECK(!natpy::driver::find_file_name_collision({"a/x.a", "b/y.a"}).has_value());
    const auto collision = natpy::driver::find_file_name_collision({"c/z.a", "a/x.a", "b/x.a"});
    NATPY_REQUIRE(collision.has_value());
    NATPY_CHECK_EQ(collision->first, std::string("a/x.a"));
    NATPY_CHECK_EQ(collision->second, std::string("b/x.a"));
}

// Shared linkage (shared-libraries.md): the flavor's `-shared` token, the linkage compatibility rule, and the names,
// link flags and compile settings of a shared library per object format.
void test_shared_linkage() {
    using namespace natpy::driver;
    natpy::cli::Config config;
    config.optimize = "3";
    config.flto = true;
    NATPY_CHECK_EQ(flavor_id(config), std::string("o3-lto"));
    config.linkage = "shared";
    NATPY_CHECK_EQ(flavor_id(config), std::string("o3-lto-shared"));
    config.sanitizers = {"address"};
    NATPY_CHECK_EQ(flavor_id(config), std::string("o3-lto-asan-shared"));

    BundleCompat static_bundle;
    BundleCompat shared_bundle;
    shared_bundle.shared = true;
    NATPY_CHECK(compat_mismatch(static_bundle, static_bundle) == std::nullopt);
    NATPY_CHECK(compat_mismatch(shared_bundle, shared_bundle) == std::nullopt);
    NATPY_CHECK(compat_mismatch(shared_bundle, static_bundle).value_or("").rfind("compat.linkage", 0) == 0);
    NATPY_CHECK(compat_mismatch(static_bundle, shared_bundle).value_or("").rfind("compat.linkage", 0) == 0);
    // LTO stops at a shared library's boundary, so it binds no consumer; a static LTO bundle still needs LTO.
    shared_bundle.lto = true;
    NATPY_CHECK(compat_mismatch(shared_bundle, BundleCompat{{}, false, {}, "", "", true}) == std::nullopt);
    static_bundle.lto = true;
    NATPY_CHECK(compat_mismatch(static_bundle, BundleCompat{}).value_or("").rfind("compat.lto", 0) == 0);
    // clang-cl: a bundle needs the MSVC STL it was compiled against or a newer one (library-bundles.md §4).
    {
        BundleCompat bundle;
        bundle.toolchain = {"clang", 22, 1950};
        BundleCompat same = bundle;
        BundleCompat newer = bundle;
        newer.toolchain.msvc_stl = 1951;
        BundleCompat older = bundle;
        older.toolchain.msvc_stl = 1944;
        NATPY_CHECK(compat_mismatch(bundle, same) == std::nullopt);
        NATPY_CHECK(compat_mismatch(bundle, newer) == std::nullopt);
        const std::string why = compat_mismatch(bundle, older).value_or("");
        NATPY_CHECK(why.rfind("compat.toolchain", 0) == 0 && why.find("1950") != std::string::npos);
        // Either side without the STL version (a bundle written before it existed) is not compared.
        NATPY_CHECK(compat_mismatch(bundle, BundleCompat{}) == std::nullopt);
        NATPY_CHECK(compat_to_json(bundle).find("\"msvc_stl\": 1950") != std::string::npos);
        NATPY_CHECK(compat_to_json(BundleCompat{}).find("msvc_stl") == std::string::npos);
    }
    // Only a shared bundle's compat names its linkage, so a static manifest is unchanged.
    NATPY_CHECK(compat_to_json(BundleCompat{}).find("linkage") == std::string::npos);
    NATPY_CHECK(compat_from_json({}).shared == false);

    NATPY_CHECK(object_format_for("macos-universal") == ObjectFormat::MachO);
    NATPY_CHECK(object_format_for("ios-arm64") == ObjectFormat::MachO);
    NATPY_CHECK(object_format_for("windows-x86_64-msvc") == ObjectFormat::Coff);
    NATPY_CHECK(object_format_for("windows-x86_64-gnu") == ObjectFormat::Coff);
    NATPY_CHECK(object_format_for("xbox-series") == ObjectFormat::Coff);
    NATPY_CHECK(object_format_for("windows-gdk-x64") == ObjectFormat::Coff);
    NATPY_CHECK(object_format_for("linux-x86_64") == ObjectFormat::Elf);
    NATPY_CHECK(object_format_for("linux-arm64") == ObjectFormat::Elf);
    NATPY_CHECK(object_format_for("aarch64-apple-darwin") == ObjectFormat::MachO);
    NATPY_CHECK(object_format_for("x86_64-pc-windows-msvc") == ObjectFormat::Coff);
    NATPY_CHECK(object_format_for("x86_64-w64-mingw32") == ObjectFormat::Coff);
    NATPY_CHECK(object_format_for("some-label", /*msvc=*/true) == ObjectFormat::Coff);
    NATPY_CHECK(shared_linkage_unsupported("linux-x86_64") == std::nullopt);
    NATPY_CHECK(shared_linkage_unsupported("linux-arm64") == std::nullopt);
    NATPY_CHECK(shared_linkage_unsupported("android-arm64").has_value());
    NATPY_CHECK(shared_linkage_unsupported("ps5").has_value());
    NATPY_CHECK(shared_linkage_unsupported("switch").has_value());

    const SharedLibraryNames msvc = shared_library_names(ObjectFormat::Coff, true, "mylib");
    NATPY_CHECK_EQ(msvc.dso, std::string("mylib.dll"));
    NATPY_CHECK_EQ(msvc.link, std::string("mylib.lib"));
    NATPY_CHECK_EQ(msvc.debug, std::string("mylib.pdb"));
    const SharedLibraryNames mingw = shared_library_names(ObjectFormat::Coff, false, "mylib");
    NATPY_CHECK_EQ(mingw.dso, std::string("libmylib.dll"));
    NATPY_CHECK_EQ(mingw.link, std::string("libmylib.dll.a"));
    NATPY_CHECK_EQ(shared_library_names(ObjectFormat::MachO, false, "mylib").dso, std::string("libmylib.dylib"));
    const SharedLibraryNames elf = shared_library_names(ObjectFormat::Elf, false, "mylib");
    NATPY_CHECK_EQ(elf.dso, std::string("libmylib.so"));
    NATPY_CHECK_EQ(elf.link, elf.dso);
    NATPY_CHECK(elf.debug.empty());
    const SharedLibraryNames named = shared_library_names_for_output(ObjectFormat::Coff, true, "out/Plugin.dll");
    NATPY_CHECK_EQ(named.dso, std::string("Plugin.dll"));
    NATPY_CHECK_EQ(named.link, std::string("Plugin.lib"));
    NATPY_CHECK_EQ(named.debug, std::string("Plugin.pdb"));
    NATPY_CHECK_EQ(shared_library_names_for_output(ObjectFormat::Elf, false, "x/plugin.so").link, std::string("plugin.so"));

    const std::vector<std::string> elf_flags = shared_library_link_flags(ObjectFormat::Elf, false, "d", elf);
    NATPY_CHECK(std::find(elf_flags.begin(), elf_flags.end(), "-Wl,-soname,libmylib.so") != elf_flags.end());
    NATPY_CHECK(std::find(elf_flags.begin(), elf_flags.end(), "-Wl,-z,nodelete") != elf_flags.end());
    const std::vector<std::string> macho_flags =
        shared_library_link_flags(ObjectFormat::MachO, false, "d", shared_library_names(ObjectFormat::MachO, false, "mylib"));
    NATPY_CHECK(std::find(macho_flags.begin(), macho_flags.end(), "-Wl,-install_name,@rpath/libmylib.dylib") !=
                macho_flags.end());
    const std::vector<std::string> msvc_flags = shared_library_link_flags(ObjectFormat::Coff, true, "d", msvc);
    NATPY_CHECK(std::find(msvc_flags.begin(), msvc_flags.end(), "/IMPLIB:d/mylib.lib") != msvc_flags.end());
    NATPY_CHECK(std::find(msvc_flags.begin(), msvc_flags.end(), "/PDB:d/mylib.pdb") != msvc_flags.end());
    const std::vector<std::string> mingw_flags = shared_library_link_flags(ObjectFormat::Coff, false, "d", mingw);
    NATPY_CHECK(std::find(mingw_flags.begin(), mingw_flags.end(), "-Wl,--out-implib,d/libmylib.dll.a") !=
                mingw_flags.end());
    // clang-cl: MSVC's names, the same lld-link options through the Clang driver.
    const std::vector<std::string> clang_cl_flags =
        shared_library_link_flags(ObjectFormat::Coff, true, "d", msvc, /*cl_syntax=*/false);
    NATPY_CHECK((clang_cl_flags == std::vector<std::string>{"-Wl,/IMPLIB:d/mylib.lib", "-Wl,/PDB:d/mylib.pdb"}));
    NATPY_CHECK(object_format_for("windows-x86_64-clangcl") == ObjectFormat::Coff);
    NATPY_CHECK(object_format_for("xbox-series-msvc") == ObjectFormat::Coff);
    NATPY_CHECK(object_format_for("windows-gdk-x64-clang") == ObjectFormat::Coff);

    // Position-independent code on ELF only; export defines on COFF only, where the macros are not visibility.
    NATPY_CHECK(shared_build_compile_settings(ObjectFormat::Elf, "mylib", false).ccflags ==
                std::vector<std::string>{"-fPIC"});
    NATPY_CHECK(shared_build_compile_settings(ObjectFormat::Elf, "mylib", false).defines.empty());
    NATPY_CHECK(shared_build_compile_settings(ObjectFormat::MachO, "mylib", true).defines.empty());
    NATPY_CHECK((shared_build_compile_settings(ObjectFormat::Coff, "natpy_stdlib", true).defines ==
                 std::vector<std::string>{"NATPY_BUILDING_natpy_stdlib", "NATPY_RT_BUILDING"}));
    NATPY_CHECK((shared_slot_defines(ObjectFormat::Coff, "natpy_stdlib", true) ==
                 std::vector<std::string>{"NATPY_SHARED_natpy_stdlib", "NATPY_RT_SHARED"}));
    NATPY_CHECK((shared_slot_defines(ObjectFormat::Coff, "mylib", false) == std::vector<std::string>{"NATPY_SHARED_mylib"}));
    NATPY_CHECK(shared_slot_defines(ObjectFormat::Elf, "mylib", true).empty());

    // A program finds the libraries beside itself and exports its typeinfo.
    NATPY_CHECK((shared_program_link_flags(ObjectFormat::Elf) ==
                 std::vector<std::string>{"-Wl,-rpath,$ORIGIN", "-Wl,--export-dynamic"}));
    NATPY_CHECK(shared_program_link_flags(ObjectFormat::Coff).empty());
    NATPY_CHECK((host_language_flags(false) == std::vector<std::string>{"-std=c++20"}));
    NATPY_CHECK((host_language_flags(false, /*msvc_target=*/true) ==
                 std::vector<std::string>{"--target=x86_64-pc-windows-msvc", "-fms-runtime-lib=dll", "-std=c++20"}));
    const std::vector<std::string> msvc_host = host_language_flags(true);
    NATPY_CHECK(std::find(msvc_host.begin(), msvc_host.end(), "/MD") != msvc_host.end());

    // Deployment: library order, one copy of a file two libraries share, a clash of two sources under one name.
    std::pair<std::string, std::string> collision;
    const auto plan = plan_deployment({{"a", {"liba.so", "same.dat"}}, {"b", {"libb.so"}}, {"a", {"same.dat"}}},
                                      collision);
    NATPY_REQUIRE(plan.has_value());
    NATPY_CHECK_EQ(plan->size(), std::size_t{3});
    NATPY_CHECK_EQ((*plan)[2].name, std::string("libb.so"));
    NATPY_CHECK(!plan_deployment({{"a", {"x.dll"}}, {"b", {"x.dll"}}}, collision).has_value());
    NATPY_CHECK_EQ(collision.second, (std::filesystem::path("b") / "x.dll").string());

    // iOS-family shared libraries are frameworks (shared-libraries.md §3e).
    NATPY_CHECK(apple_embedded_target("ios-arm64") && apple_embedded_target("ios-simulator-arm64"));
    NATPY_CHECK(apple_embedded_target("arm64-apple-tvos17.0") && !apple_embedded_target("macos-universal"));
    NATPY_CHECK(!apple_embedded_target("aarch64-apple-darwin") && !apple_embedded_target("linux-x86_64"));
    NATPY_CHECK(!apple_embedded_target("arm64-apple-ios14.0-macabi"));
    const SharedLibraryNames framework = shared_library_names(ObjectFormat::MachO, false, "mylib", true);
    NATPY_CHECK_EQ(framework.dso, std::string("mylib.framework"));
    NATPY_CHECK_EQ(framework.link, std::string("mylib.framework"));
    NATPY_CHECK(is_framework_name("mylib.framework") && !is_framework_name(".framework") && !is_framework_name("a.so"));
    NATPY_CHECK_EQ(framework_binary("d/mylib.framework"),
                   (std::filesystem::path("d/mylib.framework") / "mylib").string());
    const std::vector<std::string> framework_flags =
        shared_library_link_flags(ObjectFormat::MachO, false, "d", framework);
    NATPY_CHECK(std::find(framework_flags.begin(), framework_flags.end(),
                          "-Wl,-install_name,@rpath/mylib.framework/mylib") != framework_flags.end());
    NATPY_CHECK(std::find(framework_flags.begin(), framework_flags.end(), "-Wl,-rpath,@loader_path/..") !=
                framework_flags.end());
    NATPY_CHECK((shared_program_link_flags(ObjectFormat::MachO, true) ==
                 std::vector<std::string>{"-Wl,-rpath,@executable_path/Frameworks", "-Wl,-export_dynamic"}));
    std::vector<std::string> framework_link;
    NATPY_CHECK(bundle_link_arguments("x", "slot", {"mylib.framework"}, {}, false, process_environment, framework_link,
                                      true)
                    .ok);
    NATPY_CHECK_EQ(framework_link.front(),
                   framework_binary((std::filesystem::path("slot") / "mylib.framework").string()));
    NATPY_CHECK_EQ(apple_minimum_os_version({"-O0", "-target", "arm64-apple-ios16.3-simulator"}).value_or(""), "16.3");
    NATPY_CHECK_EQ(apple_minimum_os_version({"--target=arm64-apple-tvos17.1"}).value_or(""), "17.1");
    NATPY_CHECK_EQ(apple_minimum_os_version({"-mios-version-min=15.0"}).value_or(""), "15.0");
    NATPY_CHECK(!apple_minimum_os_version({"-target", "x86_64-pc-linux-gnu"}).has_value());
    NATPY_CHECK_EQ(apple_supported_platform("ios-simulator-arm64"), std::string("iPhoneSimulator"));
    NATPY_CHECK_EQ(apple_supported_platform("ios-arm64"), std::string("iPhoneOS"));
    const std::string plist = framework_info_plist("mylib", "org.natpy.mylib", "1.2", "16.3", "iPhoneOS");
    for (const char* needle : {"<key>CFBundleExecutable</key>\n\t<string>mylib</string>",
                               "<key>CFBundlePackageType</key>\n\t<string>FMWK</string>",
                               "<key>MinimumOSVersion</key>\n\t<string>16.3</string>", "<string>iPhoneOS</string>"}) {
        NATPY_CHECK(plist.find(needle) != std::string::npos);
    }
    NATPY_CHECK(framework_info_plist("a&b", "org.x", "1", "16", "iPhoneOS").find("<string>a&amp;b</string>") !=
                std::string::npos);

    // A slot's files stay inside the directories they are joined to.
    NATPY_CHECK(is_plain_file_name("libmylib.so"));
    NATPY_CHECK(is_plain_file_name("Mylib.framework"));
    for (const char* name : {"", ".", "..", "../x.so", "sub/x.so", "sub\\x.dll", "/abs.so", "C:x.dll"}) {
        NATPY_CHECK(!is_plain_file_name(name));
    }
}

// The toolset version of `cl`'s banner is read without relying on the language the banner is printed in.
void test_msvc_banner_version() {
    using natpy::driver::parse_msvc_banner_version;
    NATPY_CHECK_EQ(parse_msvc_banner_version("Microsoft (R) C/C++ Optimizing Compiler Version 19.44.35228 for x64\r\n"
                                             "Copyright (C) Microsoft Corporation.  All rights reserved.\r\n\r\n"
                                             "usage: cl [ option... ] filename... [ /link linkoption... ]\r\n"),
                   1944);
    // The banner of a cl running under a Spanish locale: "version" is accented and lowercase.
    NATPY_CHECK_EQ(parse_msvc_banner_version("Compilador de optimizaci\xC3\xB3n de C/C++ de Microsoft (R) versi\xC3\xB3n "
                                             "19.44.35228 para x64\r\nCopyright (C) Microsoft Corporation. "
                                             "Todos los derechos reservados.\r\n"),
                   1944);
    NATPY_CHECK_EQ(parse_msvc_banner_version("Microsoft (R) C/C++ Optimizing Compiler Version 19.50.35718 for ARM64"), 1950);
    NATPY_CHECK_EQ(parse_msvc_banner_version("tool 7 of the compiler 19.40.33807.0 for x86"), 1940);
    NATPY_CHECK_EQ(parse_msvc_banner_version("19.29.30159"), 1929);
    // Nothing that reads as `<major>.<minor>.<build>`.
    NATPY_CHECK_EQ(parse_msvc_banner_version(""), 0);
    NATPY_CHECK_EQ(parse_msvc_banner_version("cl is not recognized as an internal or external command"), 0);
    NATPY_CHECK_EQ(parse_msvc_banner_version("Compiler Version 19.44 for x64"), 0);
    NATPY_CHECK_EQ(parse_msvc_banner_version("Version 19..44.1"), 0);
}

// ---- src/driver/pch_freshness.h: when a precompiled header built earlier can be used again ----

// A fake install: natpy_rt/{natpy.h,object.h,detail/late_init.h} and sgcl/sgcl.h (plus a googletest header next to
// them, which the prelude never reads), and an `out/` directory with the PCH wrapper and the PCH itself.
struct FakePch {
    fs::path include_dir;
    fs::path sgcl_dir;
    fs::path wrapper;
    fs::path pch;
};

FakePch make_fake_pch(const Scratch& scratch, const std::string& name) {
    const fs::path root = scratch.dir(name);
    FakePch fake;
    fake.include_dir = root / "include";
    fake.sgcl_dir = root / "third_party" / "sgcl";
    fake.wrapper = root / "out" / "natpy_pch_gc.h";
    fake.pch = root / "out" / "natpy_pch_gc.h.pch";
    write_file(fake.include_dir / "natpy_rt" / "natpy.h", "#include \"object.h\"\n");
    write_file(fake.include_dir / "natpy_rt" / "object.h", "// object\n");
    write_file(fake.include_dir / "natpy_rt" / "detail" / "late_init.h", "// late init\n");
    write_file(fake.sgcl_dir / "sgcl" / "sgcl.h", "// sgcl\n");
    write_file(fake.sgcl_dir / "external" / "googletest" / "gtest.h", "// not read by the prelude\n");
    write_file(fake.wrapper, "#include \"natpy_rt/natpy.h\"\n");
    write_file(fake.pch, "PCH");
    return fake;
}

constexpr const char* kWrapperText = "// natpy precompiled-header wrapper\n#include \"natpy_rt/natpy.h\"\n";
constexpr const char* kCompiler = "/usr/bin/clang++";

std::string fingerprint_of(const FakePch& fake, const std::string& wrapper = kWrapperText,
                           const std::string& compiler = kCompiler) {
    return natpy::driver::pch_fingerprint(wrapper, compiler, fake.include_dir.string(), fake.sgcl_dir.string());
}

// Sets every file's mtime, the PCH's and the headers', to `when`.
void stamp_everything(const FakePch& fake, fs::file_time_type when) {
    for (const fs::path& root : {fake.include_dir, fake.sgcl_dir, fake.wrapper.parent_path()}) {
        for (const auto& entry : fs::recursive_directory_iterator(root)) {
            if (!entry.is_regular_file()) continue;
            std::error_code ec;
            fs::last_write_time(entry.path(), when, ec);
            NATPY_CHECK(!ec);
        }
    }
}

void test_pch_freshness() {
    using natpy::driver::discard_pch;
    using natpy::driver::pch_is_fresh;
    using natpy::driver::pch_stamp_path;
    using natpy::driver::record_pch_fingerprint;
    Scratch scratch;

    // The fingerprint is 32 lowercase hexadecimal characters, the same on every call.
    {
        const FakePch fake = make_fake_pch(scratch, "shape");
        const std::string print = fingerprint_of(fake);
        NATPY_CHECK_EQ(print.size(), std::size_t{32});
        NATPY_CHECK(print.find_first_not_of("0123456789abcdef") == std::string::npos);
        NATPY_CHECK_EQ(fingerprint_of(fake), print);
    }

    // A PCH is fresh while the fingerprint recorded when it was built is the current one, and not before it was recorded.
    {
        const FakePch fake = make_fake_pch(scratch, "record");
        const std::string print = fingerprint_of(fake);
        NATPY_CHECK(!pch_is_fresh(fake.pch, print));  // built, but nothing recorded: rebuild
        record_pch_fingerprint(fake.pch, print);
        NATPY_CHECK(fs::exists(pch_stamp_path(fake.pch)));
        NATPY_CHECK(pch_is_fresh(fake.pch, print));
        NATPY_CHECK(!pch_is_fresh(fake.pch, std::string(32, '0')));  // another fingerprint
        discard_pch(fake.pch);
        NATPY_CHECK(!fs::exists(fake.pch));
        NATPY_CHECK(!fs::exists(pch_stamp_path(fake.pch)));
        NATPY_CHECK(!pch_is_fresh(fake.pch, print));
        // A record without its PCH proves nothing.
        write_file(pch_stamp_path(fake.pch), print + "\n");
        NATPY_CHECK(!pch_is_fresh(fake.pch, print));
    }

    // Timestamps are never consulted: every file rewritten or touched, a day later or a day earlier, with the same bytes
    // (what a CI checkout does), leaves the fingerprint and the PCH's freshness as they were.
    {
        const FakePch fake = make_fake_pch(scratch, "mtime");
        const std::string print = fingerprint_of(fake);
        record_pch_fingerprint(fake.pch, print);
        stamp_everything(fake, fs::file_time_type::clock::now() + std::chrono::hours(24));
        NATPY_CHECK_EQ(fingerprint_of(fake), print);
        NATPY_CHECK(pch_is_fresh(fake.pch, fingerprint_of(fake)));
        stamp_everything(fake, fs::file_time_type::clock::now() - std::chrono::hours(24 * 365));
        NATPY_CHECK(pch_is_fresh(fake.pch, fingerprint_of(fake)));
        write_file(fake.include_dir / "natpy_rt" / "object.h", "// object\n");  // rewritten, same bytes
        NATPY_CHECK(pch_is_fresh(fake.pch, fingerprint_of(fake)));
    }

    // Content is: a changed byte in any file the prelude reads -- natpy.h, a header it includes, one under a subdirectory,
    // SGCL's -- or a new or removed file, changes the fingerprint, whatever the file's timestamp says. Editing a file the
    // prelude never reads does not.
    {
        const FakePch fake = make_fake_pch(scratch, "content");
        const std::string print = fingerprint_of(fake);
        record_pch_fingerprint(fake.pch, print);
        const fs::file_time_type pinned = fs::last_write_time(fake.include_dir / "natpy_rt" / "object.h");

        for (const char* changed : {"include/natpy_rt/natpy.h", "include/natpy_rt/object.h",
                                    "include/natpy_rt/detail/late_init.h", "third_party/sgcl/sgcl/sgcl.h"}) {
            const fs::path file = fake.include_dir.parent_path() / changed;
            std::string original;
            {
                std::ifstream in(file, std::ios::binary);
                original.assign(std::istreambuf_iterator<char>(in), std::istreambuf_iterator<char>());
            }
            write_file(file, original + "// edited\n");
            std::error_code ec;
            fs::last_write_time(file, pinned, ec);  // an edit that leaves the old timestamp behind
            if (fingerprint_of(fake) == print) std::fprintf(stderr, "editing %s left the fingerprint unchanged\n", changed);
            NATPY_CHECK(fingerprint_of(fake) != print);
            NATPY_CHECK(!pch_is_fresh(fake.pch, fingerprint_of(fake)));
            write_file(file, original);
            NATPY_CHECK_EQ(fingerprint_of(fake), print);  // and the original bytes are the original fingerprint again
        }

        write_file(fake.include_dir / "natpy_rt" / "extra.h", "// a new header\n");
        NATPY_CHECK(fingerprint_of(fake) != print);
        fs::remove(fake.include_dir / "natpy_rt" / "extra.h");
        NATPY_CHECK_EQ(fingerprint_of(fake), print);
        fs::remove(fake.include_dir / "natpy_rt" / "detail" / "late_init.h");
        NATPY_CHECK(fingerprint_of(fake) != print);
        write_file(fake.include_dir / "natpy_rt" / "detail" / "late_init.h", "// late init\n");
        NATPY_CHECK_EQ(fingerprint_of(fake), print);

        write_file(fake.sgcl_dir / "external" / "googletest" / "gtest.h", "// edited, and still not read\n");
        NATPY_CHECK_EQ(fingerprint_of(fake), print);
    }

    // The wrapper text (version, compile flags) and the compiler are part of it.
    {
        const FakePch fake = make_fake_pch(scratch, "inputs");
        const std::string print = fingerprint_of(fake);
        NATPY_CHECK(fingerprint_of(fake, std::string(kWrapperText) + "// flags: 1\n") != print);
        NATPY_CHECK(fingerprint_of(fake, kWrapperText, "/usr/bin/g++") != print);
    }

    // It does not depend on where the trees live or on the order the file system lists them in, and the SGCL tree is
    // optional (--no-gc has none).
    {
        const FakePch one = make_fake_pch(scratch, "tree_one");
        const FakePch two = make_fake_pch(scratch, "tree_two");
        NATPY_CHECK_EQ(fingerprint_of(one), fingerprint_of(two));
        const std::string with_sgcl = fingerprint_of(one);
        NATPY_CHECK_EQ(natpy::driver::pch_fingerprint(kWrapperText, kCompiler, one.include_dir.string(), ""),
                       natpy::driver::pch_fingerprint(kWrapperText, kCompiler, two.include_dir.string(),
                                                      (two.sgcl_dir / "nowhere").string()));
        NATPY_CHECK(natpy::driver::pch_fingerprint(kWrapperText, kCompiler, one.include_dir.string(), "") != with_sgcl);
        NATPY_CHECK_EQ(natpy::driver::pch_fingerprint(kWrapperText, kCompiler, "", "").size(), std::size_t{32});
    }
}

}  // namespace

// The rest of the per-target decisions: every spelling a target, a flag or a path may have.
void test_target_spellings() {
    using natpy::backend::SourceLanguage;
    using namespace natpy::driver;
    CompileFlags flags{{"cxx"}, {"c"}, {"m"}, {"mm"}};
    const std::tuple<SourceLanguage, const char*, const char*> languages[] = {{SourceLanguage::Cxx, "cxx", "C++"},
                                                                              {SourceLanguage::C, "c", "C"},
                                                                              {SourceLanguage::ObjC, "m", "Objective-C"},
                                                                              {SourceLanguage::ObjCxx, "mm", "Objective-C++"}};
    for (const auto& [language, flag, label] : languages) {
        NATPY_CHECK_EQ(flags.for_language(language), Tokens{flag});
        NATPY_CHECK_EQ(std::string(language_label(language)), std::string(label));
    }

    for (const char* target : {"x86_64-darwin", "tvos-arm64", "watchos-arm64", "visionos-arm64", "xros-arm64"}) {
        NATPY_CHECK(object_format_for(target) == ObjectFormat::MachO);
    }
    for (const char* target : {"i686-win32", "x86_64-cygwin", "gdk-x64"}) {
        NATPY_CHECK(object_format_for(target) == ObjectFormat::Coff);
    }
    const std::pair<const char*, const char*> platforms[] = {{"tvos-arm64", "AppleTVOS"},
                                                             {"tvos-simulator", "AppleTVSimulator"},
                                                             {"watchos-arm64", "WatchOS"},
                                                             {"watchos-simulator", "WatchSimulator"},
                                                             {"visionos-arm64", "XROS"},
                                                             {"xros-simulator", "XRSimulator"},
                                                             {"ios-arm64", "iPhoneOS"}};
    for (const auto& [target, platform] : platforms) NATPY_CHECK_EQ(apple_supported_platform(target), std::string(platform));

    // The deployment target, the last one named; a flag without a version, or cut short, names none.
    NATPY_CHECK(apple_minimum_os_version({"--target", "arm64-apple-ios15.0", "-mios-version-min=16.1"}) ==
                std::optional<std::string>("16.1"));
    NATPY_CHECK(!apple_minimum_os_version({"-mios-version-min=", "-mfpu=x", "-target", "arm64-apple-ios"}).has_value());
    NATPY_CHECK(!apple_minimum_os_version({"-target"}).has_value());
    NATPY_CHECK(framework_info_plist("A", "b", "1", "15", "iPhoneOS").find("<string>A</string>") != std::string::npos);
    NATPY_CHECK(framework_info_plist("A<&>", "b", "1", "15", "iPhoneOS").find("A&lt;&amp;&gt;") != std::string::npos);

    NATPY_CHECK(shared_build_compile_settings(ObjectFormat::Coff, "", false).defines.empty());
    NATPY_CHECK_EQ(shared_library_names_for_output(ObjectFormat::Coff, false, "bin/x.dll").link, std::string("x.dll.a"));
    NATPY_CHECK_EQ(shared_program_link_flags(ObjectFormat::MachO)[0], std::string("-Wl,-rpath,@loader_path"));
    NATPY_CHECK_EQ(shared_program_link_flags(ObjectFormat::MachO, true)[0],
                   std::string("-Wl,-rpath,@executable_path/Frameworks"));

    NATPY_CHECK(is_variable_name("aZ_9") && !is_variable_name("9a") && !is_variable_name("a{") && !is_variable_name(""));
    NATPY_CHECK(!process_environment("NATPY_TEST_UNSET_VARIABLE").has_value());
    NATPY_CHECK(process_environment("PATH").has_value());
    const std::pair<const char*, bool> literal[] = {{"z:/x", true},    {"{:/x", false},  {"a:x", false}, {"a:\\x", true},
                                                    {"\\\\s\\x", true}, {"\\\\\\x", false}, {"\\xy", false}, {"//x", false},
                                                    {"/usr/", false},  {"/usr/x", true}, {"/", false},   {"", false},
                                                    {"-I /usr/x", true}};
    for (const auto& [value, expected] : literal) NATPY_CHECK_EQ(looks_like_literal_absolute_path(value), expected);
    NATPY_CHECK(!is_relative_literal_include_dir("") && !is_relative_literal_include_dir("\\x"));
    NATPY_CHECK(!is_gnu_library_name("libx.lib") && !is_gnu_library_name("xlib.a") && is_gnu_library_name("libx.a"));

    // A shared library is linked by its path, a framework by the binary inside it.
    Tokens link;
    NATPY_CHECK(bundle_link_arguments("s", "/d", {"libs.dll.a", "S.framework"}, {}, false, process_environment, link, true).ok);
    NATPY_CHECK_EQ(link, (Tokens{(fs::path("/d") / "libs.dll.a").string(), (fs::path("/d") / "S.framework" / "S").string()}));
}

// Every kind of pattern over a small tree (glob.h).
void test_globs() {
    using natpy::driver::expand_glob;
    using natpy::driver::wildcard_match;
    Scratch scratch;
    const fs::path base = scratch.dir("tree");
    for (const char* file : {"a.py", "b.py", "notes.txt", "sub/c.py", "sub/deep/d.py", "sub.d/e.py"}) {
        write_file(base / file, "");
    }
    const auto found = [&](const std::string& pattern) {
        Tokens names;
        for (const fs::path& path : expand_glob(base, pattern)) {
            names.push_back(path.lexically_relative(base).generic_string());
        }
        return names;
    };
    NATPY_CHECK_EQ(found("*.py"), (Tokens{"a.py", "b.py"}));
    NATPY_CHECK_EQ(found("?.py"), (Tokens{"a.py", "b.py"}));
    NATPY_CHECK_EQ(found("./a.py"), Tokens{"a.py"});
    NATPY_CHECK_EQ(found("**/*.py"), (Tokens{"a.py", "b.py", "sub.d/e.py", "sub/c.py", "sub/deep/d.py"}));
    NATPY_CHECK_EQ(found("sub/**"), (Tokens{"sub/c.py", "sub/deep/d.py"}));
    NATPY_CHECK_EQ(found("sub*/*.py"), (Tokens{"sub.d/e.py", "sub/c.py"}));
    NATPY_CHECK_EQ(found("*"), (Tokens{"a.py", "b.py", "notes.txt"}));
    for (const char* nothing : {"", ".", "sub", "sub/", "none.py", "none/*.py", "a.py/*", "a.py/x", "*/none", "a.p"}) {
        NATPY_CHECK_EQ(found(nothing), Tokens{});
    }
    NATPY_CHECK_EQ(expand_glob("/nowhere", (base / "a.py").string()).size(), std::size_t{1});
#if !defined(_WIN32)
    // `**` never follows a link, so a cycle of them ends.
    fs::create_directory_symlink(base, base / "sub" / "loop");
    NATPY_CHECK_EQ(found("sub/**"), (Tokens{"sub/c.py", "sub/deep/d.py"}));
    NATPY_CHECK_EQ(found("sub/**/e.py"), Tokens{});
#endif
    const std::tuple<const char*, const char*, bool> matches[] = {
        {"a*b*c", "a__b__c", true}, {"a*b", "a__", false}, {"a", "ab", false}, {"ab", "a", false}, {"a**", "a", true},
        {"", "", true},             {"*", "", true},       {"?", "", false}};
    for (const auto& [pattern, name, expected] : matches) NATPY_CHECK_EQ(wildcard_match(pattern, name), expected);
    NATPY_CHECK_EQ(natpy::driver::glob_normalized("a/b/").generic_string(), std::string("a/b"));
    NATPY_CHECK_EQ(natpy::driver::glob_normalized("/").generic_string(), std::string("/"));
    NATPY_CHECK_EQ(natpy::driver::glob_normalized("").generic_string(), std::string());

    // A group without a glob cannot ask for LTO in a build without it either.
    natpy::cli::FileGroup group;
    group.lto = true;
    NATPY_CHECK(natpy::driver::expand_file_groups({group}, base, {}, false).error.find("--group-lto") != std::string::npos);
}

int main() {
    test_dirnames();
    test_scan();
    test_unidentified_bundles();
    test_flavor_selection();
    test_explicit_libs_and_stale_installs();
    test_search_directory_order();
    test_dependencies_and_order();
    test_interface_only_flavor();
    test_stdlib();
    test_target_spellings();
    test_globs();
    test_compiler_version_warning();
    test_compile_flags_per_language();
    test_file_groups();
    test_export_flag_expansion();
    test_exported_compile_settings();
    test_literal_absolute_paths();
    test_bundle_link_arguments();
    test_library_link_inputs();
    test_archive_split();
    test_shared_linkage();
    test_msvc_banner_version();
    test_pch_freshness();
    return natpy::test::finish("bundle_search_test");
}
