// incremental_test.cpp -- unit tests of src/driver/incremental.{h,cpp}: the build state round trip (translation units,
// outputs, modules, written files) and when it is discarded, the depfile and MSVC `/sourceDependencies` parsers, and the content keys incremental builds decide by.
//
// Registered directly as its own SCons-built/run executable (builder/scons_main.py, test_cpp), like the other unit
// tests; tests/harness/test_incremental_e2e.py covers whole builds.

#include <chrono>
#include <filesystem>
#include <fstream>
#include <string>
#include <vector>

#include "../../src/driver/incremental.h"
#include "../../src/driver/pch_freshness.h"
#include "test_check.h"

namespace fs = std::filesystem;
namespace incremental = natpy::driver::incremental;

namespace {

// A fresh directory in the system temp directory, removed when the object dies.
class TempDir {
public:
    TempDir() {
        const auto stamp = std::chrono::steady_clock::now().time_since_epoch().count();
        path_ = fs::temp_directory_path() / ("natpy-incremental-test-" + std::to_string(stamp));
        fs::create_directories(path_);
    }
    ~TempDir() {
        std::error_code ec;
        fs::remove_all(path_, ec);
    }
    const fs::path& path() const { return path_; }

private:
    fs::path path_;
};

void write(const fs::path& path, const std::string& text) {
    std::ofstream out(path, std::ios::binary | std::ios::trunc);
    out << text;
}

void test_state_round_trip() {
    TempDir dir;
    const std::string out = dir.path().string();
    incremental::BuildState state;
    state.config_key = "config-1";
    state.tus["out/a.o"] = {"key-a", "hash-a", {"/x/a.cpp", "/x/a \"quoted\".h"}};
    state.outputs["app"] = {"key-link", "hash-app"};
    state.files = {"app", "out/a.o"};
    state.modules["pkg.a"] = {"mkey", "own", "h", "c", "n", {"pkg.a::C.m"}, {"helper"}};
    NATPY_REQUIRE(incremental::save_state(out, state));

    const incremental::BuildState loaded = incremental::load_state(out, "config-1");
    NATPY_CHECK_EQ(loaded.config_key, std::string("config-1"));
    NATPY_REQUIRE(loaded.tus.count("out/a.o") == 1);
    NATPY_CHECK_EQ(loaded.tus.at("out/a.o").key, std::string("key-a"));
    NATPY_CHECK_EQ(loaded.tus.at("out/a.o").object_hash, std::string("hash-a"));
    NATPY_CHECK(loaded.tus.at("out/a.o").deps == state.tus.at("out/a.o").deps);
    NATPY_REQUIRE(loaded.outputs.count("app") == 1);
    NATPY_CHECK_EQ(loaded.outputs.at("app").output_hash, std::string("hash-app"));
    NATPY_CHECK(loaded.files == state.files);
    NATPY_REQUIRE(loaded.modules.count("pkg.a") == 1);
    const incremental::ModuleRecord& module = loaded.modules.at("pkg.a");
    NATPY_CHECK_EQ(module.key, std::string("mkey"));
    NATPY_CHECK_EQ(module.fp_own, std::string("own"));
    NATPY_CHECK_EQ(module.ntpi_hash, std::string("n"));
    NATPY_CHECK(module.address_taken_methods == std::vector<std::string>{"pkg.a::C.m"});
    NATPY_CHECK(module.address_taken_functions == std::vector<std::string>{"helper"});

    // Another config key discards the records, but --clean still finds what the build wrote.
    const incremental::BuildState other = incremental::load_state(out, "config-2");
    NATPY_CHECK(other.tus.empty() && other.outputs.empty() && other.files.empty());
    NATPY_CHECK_EQ(other.config_key, std::string("config-2"));
    NATPY_CHECK(incremental::recorded_files(out) == state.files);

    // Unreadable or other-format state is no state.
    write(incremental::state_dir(out) / "state.json", "{ not json");
    NATPY_CHECK(incremental::load_state(out, "config-1").tus.empty());
    NATPY_CHECK(incremental::recorded_files(out).empty());
    write(incremental::state_dir(out) / "state.json", "{\"format\": 999, \"config_key\": \"config-1\"}");
    NATPY_CHECK(incremental::load_state(out, "config-1").tus.empty());
}

void test_make_depfile() {
    const std::vector<std::string> deps = incremental::parse_make_depfile(
        "out/a.o: src/a.cpp /usr/include/stdio.h \\\n  dir\\ with\\ space/b.h price$$.h \\\r\n"
        "  C:\\work\\c.h\n"
        "src/a.h:\n");
    const std::vector<std::string> want = {"src/a.cpp", "/usr/include/stdio.h", "dir with space/b.h", "price$.h",
                                           "C:\\work\\c.h"};
    NATPY_CHECK(deps == want);
    // A Windows target path: the drive letter's colon is not the rule's.
    const std::vector<std::string> windows = incremental::parse_make_depfile("C:\\out\\a.o: C:\\src\\a.cpp\n");
    NATPY_CHECK(windows == std::vector<std::string>{"C:\\src\\a.cpp"});
    NATPY_CHECK(incremental::parse_make_depfile("").empty());
    // A UNC path: GCC and Clang never escape a backslash.
    NATPY_CHECK(incremental::parse_make_depfile("a.o: \\\\server\\share\\b.h\n") ==
                std::vector<std::string>{"\\\\server\\share\\b.h"});
}

void test_msvc_source_dependencies() {
    const std::vector<std::string> deps = incremental::parse_msvc_source_dependencies(
        R"({"Version": "1.2", "Data": {"Source": "c:\\src\\a.cpp", "ProvidedModule": "",
            "Includes": ["c:\\inc\\b.h", "c:\\inc\\c.h"], "PCH": "c:\\out\\pch.pch"}})");
    const std::vector<std::string> want = {"c:\\src\\a.cpp", "c:\\inc\\b.h", "c:\\inc\\c.h", "c:\\out\\pch.pch"};
    NATPY_CHECK(deps == want);
    NATPY_CHECK(incremental::parse_msvc_source_dependencies("not json").empty());
}

void test_work_key() {
    TempDir dir;
    const fs::path input = dir.path() / "input.h";
    write(input, "int x;\n");
    incremental::FileHashes hashes;
    const auto key = incremental::work_key({"clang++", "-c"}, {input.string()}, hashes);
    NATPY_REQUIRE(key.has_value());

    // The same parts and content give the same key; a rewrite with the same bytes is no change.
    write(input, "int x;\n");
    incremental::FileHashes fresh;
    NATPY_CHECK(incremental::work_key({"clang++", "-c"}, {input.string()}, fresh) == key);

    // Other content, another part, or a missing input each change it (a missing input has no key at all).
    write(input, "int y;\n");
    incremental::FileHashes changed;
    NATPY_CHECK(incremental::work_key({"clang++", "-c"}, {input.string()}, changed) != key);
    incremental::FileHashes other_parts;
    NATPY_CHECK(incremental::work_key({"clang++", "-c", "-O2"}, {input.string()}, other_parts) != key);
    incremental::FileHashes missing;
    NATPY_CHECK(!incremental::work_key({"clang++"}, {(dir.path() / "gone.h").string()}, missing).has_value());

    // A file is hashed in chunks, with the digest of the whole content at once, across chunk boundaries too.
    std::string big((std::size_t{1} << 20) * 2 + 13, '\0');
    for (std::size_t i = 0; i < big.size(); ++i) big[i] = static_cast<char>((i * 131) % 251);
    const fs::path big_file = dir.path() / "big.bin";
    write(big_file, big);
    natpy::driver::ContentHash whole;
    whole.field(big);
    NATPY_CHECK(incremental::hash_file(big_file) == std::optional<std::string>(whole.hex()));
    write(big_file, "");
    natpy::driver::ContentHash empty;
    empty.field("");
    NATPY_CHECK(incremental::hash_file(big_file) == std::optional<std::string>(empty.hex()));

    // A tree hash follows file content and names.
    const fs::path tree = dir.path() / "tree";
    fs::create_directories(tree / "sub");
    write(tree / "sub" / "f.txt", "1");
    const auto first = incremental::hash_tree(tree);
    NATPY_REQUIRE(first.has_value());
    write(tree / "sub" / "f.txt", "2");
    NATPY_CHECK(incremental::hash_tree(tree) != first);
    NATPY_CHECK(!incremental::hash_tree(dir.path() / "no-such-dir").has_value());
}

void test_link_inputs() {
    TempDir dir;
    const fs::path lib_dir = dir.path() / "lib";
    fs::create_directories(lib_dir);
    write(lib_dir / "libfoo.a", "foo");
    write(lib_dir / "bar.a", "bar");
    write(dir.path() / "main.o", "obj");
    const std::string out = (dir.path() / "app").string();
    write(out, "old");
    const std::vector<std::string> inputs = incremental::link_inputs(
        {"clang++", (dir.path() / "main.o").string(), "-L" + lib_dir.string(), "-lfoo", "-l:bar.a", "-lpthread", "-o",
         out},
        out);
    const std::vector<std::string> want = {(dir.path() / "main.o").string(), (lib_dir / "libfoo.a").string(),
                                           (lib_dir / "bar.a").string()};
    NATPY_CHECK(inputs == want);
    // A token no path can spell (not UTF-8: a localized compiler banner) is no input, never an exception.
    NATPY_CHECK(incremental::link_inputs({"cl \xA2 banner", "-L\xFF", "-lfoo"}, "").empty());
    // MSVC: a bare `.lib` name is found in a /LIBPATH: directory.
    write(lib_dir / "natpy.lib", "lib");
    NATPY_CHECK(incremental::link_inputs({"/LIBPATH:" + lib_dir.string(), "natpy.lib"}, "") ==
                std::vector<std::string>{(lib_dir / "natpy.lib").string()});
    // clang-cl: `-o` names `app.exe` for the requested `app`, and the previous link's result is no input of the next;
    // `-l<name>` finds `<name>.lib`.
    write(dir.path() / "app.exe", "previous link");
    NATPY_CHECK(incremental::link_inputs({"clang++", "-o", out + ".exe", "-L" + lib_dir.string(), "-lnatpy"}, out) ==
                std::vector<std::string>{(lib_dir / "natpy.lib").string()});
}

}  // namespace

int main() {
    test_state_round_trip();
    test_make_depfile();
    test_msvc_source_dependencies();
    test_work_key();
    test_link_inputs();
    return natpy::test::finish("incremental_test");
}
