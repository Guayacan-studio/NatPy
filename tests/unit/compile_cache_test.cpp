// compile_cache_test.cpp -- unit tests of src/driver/compile_cache.{h,cpp}: the portable form of paths (out_dir and
// bundle versions abstracted away, and mapped back in another build), and the store's variants, objects and atomic
// writes.
//
// Registered directly as its own SCons-built/run executable (builder/scons_main.py, test_cpp), like the other unit
// tests; tests/harness/test_incremental_e2e.py covers whole builds through the cache.

#include <filesystem>
#include <string>
#include <vector>

#include "../../src/driver/atomic_file.h"
#include "../../src/driver/compile_cache.h"
#include "../../src/driver/incremental.h"
#include "test_check.h"
#include "test_files.h"

namespace fs = std::filesystem;
namespace cache = natpy::driver::compile_cache;

namespace {

using natpy::test::read;
using natpy::test::TempDir;
using natpy::test::write;

void test_strip_bundle_versions() {
    NATPY_CHECK_EQ(cache::strip_bundle_versions("/b/natpy_stdlib-1.24.0+o0.natpylib/include/x.h"),
                   "/b/natpy_stdlib+o0.natpylib/include/x.h");
    // A version holding `-` and `+` (git describe, a PEP 440 local version): split at the last `+`, the first `-`.
    NATPY_CHECK_EQ(cache::strip_bundle_versions("-I/b/natpy_stdlib-v1.23.0-3-g4f45b396-dirty+o0-shared.natpylib/include"),
                   "-I/b/natpy_stdlib+o0-shared.natpylib/include");
    NATPY_CHECK_EQ(cache::strip_bundle_versions("C:\\b\\lib-1.1.post88+geb61997+os-lto.natpylib\\include\\a.h"),
                   "C:\\b\\lib+os-lto.natpylib\\include\\a.h");
    // Two bundles in one argument, and text without one.
    NATPY_CHECK_EQ(cache::strip_bundle_versions("a-1+o0.natpylib:b-2+o0.natpylib"), "a+o0.natpylib:b+o0.natpylib");
    NATPY_CHECK_EQ(cache::strip_bundle_versions("{mylib-1.0+o0.natpylib}/x.h"), "{mylib+o0.natpylib}/x.h");
    NATPY_CHECK_EQ(cache::strip_bundle_versions("-O0"), "-O0");
    // No flavor, no version, or a '-' only in the flavor: not a bundle's canonical name, kept as it is.
    for (const char* name : {"/b/lib-1.natpylib", "/b/lib+o0.natpylib", "/b/lib+o3-lto.natpylib"}) {
        NATPY_CHECK_EQ(cache::strip_bundle_versions(name), name);
    }
}

void test_path_map() {
    const std::string bundle_v1 = "/ws/stdlib/bundles/natpy_stdlib-1.0+o0.natpylib";
    const std::string bundle_v2 = "/ws2/venv/lib/natpy/bundles/natpy_stdlib-2.0+o0.natpylib";
    const cache::PathMap first({{"out", "/ws/test-work/emit-a-gc"}, {"rt", "/ws/runtime/include"}},
                               {"/ws/runtime/include", bundle_v1 + "/include"}, true);
    // Another checkout: its own runtime directory.
    const cache::PathMap second({{"out", "/ws2/test-work/emit-b-gc"}, {"rt", "/ws2/runtime/include"}},
                                {"/ws2/runtime/include", bundle_v2 + "/include"}, true);

    // The out_dir, the runtime and the bundle (its version and where it is installed) disappear; the rest is kept.
    const std::string header = first.key(bundle_v1 + "/include/builtins/__init__.h");
    NATPY_CHECK_EQ(header, "{natpy_stdlib+o0.natpylib}/include/builtins/__init__.h");
    NATPY_CHECK_EQ(first.key("-I" + bundle_v1 + "/include"), "-I{natpy_stdlib+o0.natpylib}/include");
    NATPY_CHECK_EQ(first.key("/ws/test-work/emit-a-gc/m/__init__.cpp"), "{out}/m/__init__.cpp");
    NATPY_CHECK_EQ(first.key("-I/ws/test-work/emit-a-gc"), "-I{out}");
    NATPY_CHECK_EQ(first.key("/ws/test-work/emit-a-gc-other/x.h"), "/ws/test-work/emit-a-gc-other/x.h");
    NATPY_CHECK_EQ(first.key("/ws/runtime/include/natpy_rt/natpy.h"), "{rt}/natpy_rt/natpy.h");
    NATPY_CHECK_EQ(first.key("-I/ws/runtime/include"), "-I{rt}");
    NATPY_CHECK_EQ(first.key("/usr/include/stdio.h"), "/usr/include/stdio.h");

    // Another build maps them back to its own out_dir and its own version of the bundle.
    NATPY_CHECK(second.local(header) == std::optional<std::string>(bundle_v2 + "/include/builtins/__init__.h"));
    NATPY_CHECK(second.local("{out}/m/__init__.cpp") ==
                std::optional<std::string>("/ws2/test-work/emit-b-gc/m/__init__.cpp"));
    NATPY_CHECK(second.local("{rt}/natpy_rt/natpy.h") == std::optional<std::string>("/ws2/runtime/include/natpy_rt/natpy.h"));
    NATPY_CHECK(second.local("/usr/include/stdio.h") == std::optional<std::string>("/usr/include/stdio.h"));
    // A bundle the build does not search has no path in it.
    NATPY_CHECK(!second.local("{other+o0.natpylib}/include/o.h").has_value());
    NATPY_CHECK(!second.local("/ws/elsewhere/other+o0.natpylib/include/o.h").has_value());

    // An output directory given by a relative path: the commands name it so, the dependency lists by its absolute path.
    const cache::PathMap relative({{"out", "/ws/one"}, {"out", "one"}}, {}, true);
    NATPY_CHECK_EQ(relative.key("-Ione"), "-I{out}");
    NATPY_CHECK_EQ(relative.key("/ws/one/m.cpp"), "{out}/m.cpp");
    NATPY_CHECK_EQ(relative.key("/usr/one/m.h"), "/usr/one/m.h");
    NATPY_CHECK(relative.local("{out}/m.cpp") == std::optional<std::string>("/ws/one/m.cpp"));

    // Only a path natpy or a path-taking flag puts there: a value the object may hold keeps its spelling, so two
    // directories have two keys.
    const cache::PathMap metal({{"out", "/ws/metal"}, {"out", "metal"}}, {"/b/lib-1.0+o0.natpylib/include"}, true);
    for (const std::string value : {"-DBACKEND=metal", "BACKEND=metal", "-DX=/ws/metal", "-DX=\"/ws/metal/a\"", "-Dmetal",
                                    "-DX=/b/lib-1.0+o0.natpylib/include", "-fdebug-prefix-map=/ws/metal=.", "-framework"}) {
        NATPY_CHECK_EQ(metal.key(value), value);
    }
    NATPY_CHECK_EQ(metal.key("metal"), "{out}");
    NATPY_CHECK_EQ(metal.key("metal/m.cpp"), "{out}/m.cpp");
    NATPY_CHECK_EQ(metal.key("metallic/m.cpp"), "metallic/m.cpp");
    NATPY_CHECK_EQ(metal.key("-I/ws/metal"), "-I{out}");
    NATPY_CHECK_EQ(metal.key("/Fometal/m.obj"), "/Fo{out}/m.obj");
    NATPY_CHECK_EQ(metal.key("-I/c/other-2.0+o0.natpylib/include"), "-I/c/other+o0.natpylib/include");

    // A root without a directory (no shared PCH) names nothing, and a bundle given without its include/ is one too.
    const cache::PathMap odd({{"pch", ""}}, {"b-1+o0.natpylib", "/x/c.natpylib.old/include"}, true);
    NATPY_CHECK_EQ(odd.key("b-1+o0.natpylib/x.h"), "{b+o0.natpylib}/x.h");
    NATPY_CHECK_EQ(odd.key("/x/c.natpylib.old/include/y.h"), "/x/c.natpylib.old/include/y.h");
    NATPY_CHECK_EQ(odd.key(""), "");
    NATPY_CHECK_EQ(odd.key("/usr/include/"), "/usr/include");

    // With debug information the objects record their paths, so nothing is rewritten.
    const cache::PathMap exact({{"out", "/ws/test-work/emit-a-gc"}}, {bundle_v1 + "/include"}, false);
    NATPY_CHECK_EQ(exact.key(bundle_v1 + "/include/x.h"), bundle_v1 + "/include/x.h");
    NATPY_CHECK_EQ(exact.key("/ws/test-work/emit-a-gc/m.cpp"), "/ws/test-work/emit-a-gc/m.cpp");
    NATPY_CHECK(exact.local("{out}/m.cpp") == std::optional<std::string>("{out}/m.cpp"));
}

void test_store() {
    TempDir dir;
    const cache::Store store(dir.path() / "cache");
    NATPY_CHECK(store.variants("k").empty());

    write(dir.path() / "a.o", "object one");
    const std::string one = *natpy::driver::incremental::hash_file(dir.path() / "a.o");
    store.put("k", dir.path() / "a.o", {one, {{"{out}/a.cpp", "h1"}, {"/inc/a.h", "h2"}}});
    std::vector<cache::Variant> variants = store.variants("k");
    NATPY_REQUIRE(variants.size() == 1);
    NATPY_CHECK_EQ(variants[0].object_hash, one);
    NATPY_REQUIRE(variants[0].deps.size() == 2);
    NATPY_CHECK_EQ(variants[0].deps[1].path, "/inc/a.h");
    NATPY_CHECK_EQ(variants[0].deps[1].hash, "h2");

    // A second variant of the same key goes first; recording the first again moves it back to the front, once.
    write(dir.path() / "b.o", "object two");
    const std::string two = *natpy::driver::incremental::hash_file(dir.path() / "b.o");
    store.put("k", dir.path() / "b.o", {two, {{"{out}/a.cpp", "h1"}, {"/inc/a.h", "h3"}}});
    store.put("k", dir.path() / "a.o", {one, {{"{out}/a.cpp", "h1"}, {"/inc/a.h", "h2"}}});
    variants = store.variants("k");
    NATPY_REQUIRE(variants.size() == 2);
    NATPY_CHECK_EQ(variants[0].object_hash, one);
    NATPY_CHECK_EQ(variants[1].object_hash, two);

    // Variants beyond kMaxVariants are dropped, oldest first.
    for (std::size_t i = 0; i < cache::kMaxVariants + 2; ++i) {
        store.put("k", dir.path() / "a.o", {one, {{"/inc/a.h", "v" + std::to_string(i)}}});
    }
    NATPY_CHECK_EQ(store.variants("k").size(), cache::kMaxVariants);

    // An object comes back with its bytes; a missing one, or one whose bytes are not the recorded ones, does not.
    NATPY_CHECK(store.fetch_object(two, dir.path() / "out" / "b.o"));
    NATPY_CHECK_EQ(read(dir.path() / "out" / "b.o"), "object two");
    NATPY_CHECK(!store.fetch_object("00000000000000000000000000000000", dir.path() / "out" / "c.o"));
    NATPY_CHECK(!fs::exists(dir.path() / "out" / "c.o"));
    write(dir.path() / "cache" / ("v" + std::to_string(cache::kFormatVersion)) / "obj" / two.substr(0, 2) / two,
          "damaged");
    NATPY_CHECK(!store.fetch_object(two, dir.path() / "out" / "d.o"));
    // The compile the damaged object did not serve stores it again, so the next build is served.
    store.put("k", dir.path() / "b.o", {two, {{"/inc/a.h", "h3"}}});
    NATPY_CHECK(store.fetch_object(two, dir.path() / "out" / "d.o"));
    NATPY_CHECK_EQ(read(dir.path() / "out" / "d.o"), "object two");

    // An entry that is not of this format is no entry at all.
    write(dir.path() / "cache" / ("v" + std::to_string(cache::kFormatVersion)) / "tu" / "zz" / "zzkey", "garbage\n");
    NATPY_CHECK(store.variants("zzkey").empty());
    const std::string header = "natpy-compile-cache " + std::to_string(cache::kFormatVersion) + "\n";
    const fs::path entry = dir.path() / "cache" / ("v" + std::to_string(cache::kFormatVersion)) / "tu" / "zz" / "zzcut";
    for (const char* damaged : {"variant h\n", "other h 0\n", "variant h 2\nh1 /a.h\n", "variant h 1\nnospace\n"}) {
        write(entry, header + damaged);
        NATPY_CHECK(store.variants("zzcut").empty());
    }
    write(entry, header);
    NATPY_CHECK(store.variants("zzcut").empty());
    // A key too short to be sharded by its first two characters, and a hash of the same shape.
    write(dir.path() / "e.o", "e");
    store.put("q", dir.path() / "e.o", {*natpy::driver::incremental::hash_file(dir.path() / "e.o"), {}});
    NATPY_CHECK_EQ(store.variants("q").size(), std::size_t{1});
    store.put("q", dir.path() / "e.o", {*natpy::driver::incremental::hash_file(dir.path() / "e.o"), {{"/a.h", "h"}}});
    store.put("q", dir.path() / "e.o", {*natpy::driver::incremental::hash_file(dir.path() / "e.o"), {{"/b.h", "h"}}});
    NATPY_CHECK_EQ(store.variants("q").size(), std::size_t{3});
    NATPY_CHECK(store.pch_dir("p") != store.pch_dir("q"));

    // Nothing is left under a temporary name.
    for (const auto& entry : fs::recursive_directory_iterator(dir.path())) {
        NATPY_CHECK(entry.path().extension() != ".tmp");
    }
}

void test_write_atomically() {
    TempDir dir;
    NATPY_CHECK(natpy::driver::write_atomically(dir.path() / "deep" / "file.txt", "one"));
    NATPY_CHECK(natpy::driver::write_atomically(dir.path() / "deep" / "file.txt", "two"));
    NATPY_CHECK_EQ(read(dir.path() / "deep" / "file.txt"), "two");
    // A directory in the way: the write fails and leaves nothing behind, and so does a copy whose source is missing.
    fs::create_directories(dir.path() / "taken" / "inside");
    NATPY_CHECK(!natpy::driver::write_atomically(dir.path() / "taken", "three"));
    NATPY_CHECK(!natpy::driver::write_atomically(dir.path() / "deep" / "file.txt" / "below", "four"));
    const cache::Store store(dir.path() / "cache");
    store.put("k", dir.path() / "missing.o", {"0011", {}});
    NATPY_CHECK(store.variants("k").empty());
    for (const auto& entry : fs::recursive_directory_iterator(dir.path())) {
        NATPY_CHECK(entry.path().extension() != ".tmp");
    }
    NATPY_CHECK(natpy::driver::temporary_beside(dir.path() / "x") != natpy::driver::temporary_beside(dir.path() / "x"));
}

}  // namespace

int main() {
    test_strip_bundle_versions();
    test_path_map();
    test_store();
    test_write_atomically();
    return natpy::test::finish("compile_cache_test");
}
