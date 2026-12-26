// incremental_test.cpp -- unit tests of src/driver/incremental.{h,cpp}: the build state round trip (translation units,
// outputs, modules, written files) and when it is discarded, the depfile and MSVC `/sourceDependencies` parsers, and the content keys incremental builds decide by.
//
// Registered directly as its own SCons-built/run executable (builder/scons_main.py, test_cpp), like the other unit
// tests; tests/harness/test_incremental_e2e.py covers whole builds.

#include <atomic>
#include <filesystem>
#include <numeric>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

#include "../../src/driver/incremental.h"
#include "../../src/driver/pch_freshness.h"
#include "../../src/driver/thread_pool.h"
#include "test_check.h"
#include "test_files.h"

#if !defined(_WIN32)
#include <unistd.h>
#endif

namespace fs = std::filesystem;
namespace incremental = natpy::driver::incremental;

namespace {

using natpy::test::read;
using natpy::test::TempDir;
using natpy::test::write;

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
    write(incremental::state_dir(out) / "state.json", "{\"format\": \"two\", \"config_key\": \"config-1\"}");
    NATPY_CHECK(incremental::load_state(out, "config-1").tus.empty());

    // An empty state is one too, and a state directory that cannot be written is reported.
    incremental::BuildState none;
    none.config_key = "config-1";
    NATPY_CHECK(incremental::save_state(out, none));
    NATPY_CHECK(incremental::load_state(out, "config-1").modules.empty());
    state.tus["out/b.o"] = {"key-b", "hash-b", {}};
    state.outputs["b"] = {"key-b", "hash-b"};
    state.modules["pkg.b"] = {"k", "o", "h", "c", "n", {}, {}};
    NATPY_CHECK(incremental::save_state(out, state));
    NATPY_CHECK_EQ(incremental::load_state(out, "config-1").tus.size(), std::size_t{2});
    NATPY_CHECK_EQ(incremental::interface_path(out, "pkg.a").filename().string(), std::string("pkg.a.ntpi"));
    write(dir.path() / "file", "");
    NATPY_CHECK(!incremental::save_state((dir.path() / "file").string(), state));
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
    // A target alone, tabs, a continuation that ends the file, an escaped '#', a lone '$' and a final backslash.
    NATPY_CHECK(incremental::parse_make_depfile("a.o:").empty());
    NATPY_CHECK(incremental::parse_make_depfile("a.o:\n").empty());
    NATPY_CHECK(incremental::parse_make_depfile("a.o:\r\n").empty());
    NATPY_CHECK(incremental::parse_make_depfile("a.o:\tb.h\tc\\#.h \\\r") == (std::vector<std::string>{"b.h", "c#.h"}));
    NATPY_CHECK(incremental::parse_make_depfile("a.o: b.h \\\rc.h") == (std::vector<std::string>{"b.h", "c.h"}));
    NATPY_CHECK(incremental::parse_make_depfile("a.o: a$b.h c$") == (std::vector<std::string>{"a$b.h", "c$"}));
    NATPY_CHECK(incremental::parse_make_depfile("a.o: b\\") == std::vector<std::string>{"b\\"});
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
    NATPY_CHECK(incremental::parse_msvc_source_dependencies("{}").empty());
    NATPY_CHECK(incremental::parse_msvc_source_dependencies(R"({"Data": {"Source": "a.cpp", "PCH": ""}})") ==
                std::vector<std::string>{"a.cpp"});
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
    // A content is hashed once per build, and a directory has none.
    const auto once = fresh.get(input.string());
    write(input, "int z;\n");
    NATPY_CHECK(once.has_value() && fresh.get(input.string()) == once);
    NATPY_CHECK(!incremental::hash_file(tree).has_value());
#if !defined(_WIN32)
    // A file that cannot be read never hashes as one that can.
    if (geteuid() != 0) {
        const auto readable = incremental::hash_tree(tree);
        fs::permissions(tree / "sub" / "f.txt", fs::perms::none);
        NATPY_CHECK(incremental::hash_tree(tree) != readable);
        fs::permissions(tree / "sub" / "f.txt", fs::perms::owner_all);
    }
#endif
    // Content cut off while it is read (another process truncated the file) is no content.
    std::istringstream cut("four");
    natpy::driver::ContentHash partial;
    NATPY_CHECK(!partial.field_from(cut, 5));
}

void test_link_inputs() {
    TempDir dir;
    const fs::path lib_dir = dir.path() / "lib";
    fs::create_directories(lib_dir);
    write(lib_dir / "libfoo.a", "foo");
    write(lib_dir / "bar.a", "bar");
    write(lib_dir / "natpy.lib", "lib");
    write(dir.path() / "main.o", "obj");
    const std::string out = (dir.path() / "app").string();
    write(out, "old");
    const std::vector<std::string> inputs = incremental::link_inputs(
        {"clang++", (dir.path() / "main.o").string(), "-L" + lib_dir.string(), "-lfoo", "-l:bar.a", "-lpthread", "-o",
         out});
    const std::vector<std::string> want = {(dir.path() / "main.o").string(), (lib_dir / "libfoo.a").string(),
                                           (lib_dir / "bar.a").string()};
    NATPY_CHECK(inputs == want);
    // A token no path can spell (not UTF-8: a localized compiler banner) is no input, never an exception.
    NATPY_CHECK(incremental::link_inputs({"cl \xA2 banner", "-L\xFF", "-lfoo"}).empty());
    // The separate spellings, the first directory that has the library, one nothing has, and flags cut short.
    const std::string empty_dir = (dir.path() / "empty").string();
    fs::create_directories(empty_dir);
    NATPY_CHECK(incremental::link_inputs({"clang++", "-L", empty_dir, "-L", lib_dir.string(), "-l", "foo", "-lnone"}) ==
                std::vector<std::string>{(lib_dir / "libfoo.a").string()});
    // `:<file>` names the file itself, attached to its flag or not.
    NATPY_CHECK(incremental::link_inputs({"clang++", "-L" + lib_dir.string(), "-l", ":bar.a", "-l:", "-l", ":"}) ==
                std::vector<std::string>{(lib_dir / "bar.a").string()});
    NATPY_CHECK(incremental::link_inputs({"link", "-LIBPATH:" + lib_dir.string(), "natpy.lib", "-l"}) ==
                std::vector<std::string>{(lib_dir / "natpy.lib").string()});
    // MSVC: a bare `.lib` name is found in a /LIBPATH: directory.
    NATPY_CHECK(incremental::link_inputs({"/LIBPATH:" + lib_dir.string(), "natpy.lib"}) ==
                std::vector<std::string>{(lib_dir / "natpy.lib").string()});
    // clang-cl: `-o` names `app.exe` for the requested `app`, and the previous link's result is no input of the next;
    // `-l<name>` finds `<name>.lib`.
    write(dir.path() / "app.exe", "previous link");
    NATPY_CHECK(incremental::link_inputs({"clang++", "-o", out + ".exe", "-L" + lib_dir.string(), "-lnatpy"}) ==
                std::vector<std::string>{(lib_dir / "natpy.lib").string()});
}

// The precompiled header's freshness (pch_freshness.h).
void test_pch_freshness() {
    TempDir dir;
    const fs::path rt = dir.path() / "include";
    write(rt / "natpy_rt" / "natpy.h", "1");
    write(dir.path() / "sgcl" / "sgcl" / "sgcl.h", "1");
    const std::string sgcl = (dir.path() / "sgcl").string();
    const std::string print = natpy::driver::pch_fingerprint("w", "clang++", rt.string(), sgcl, "cmd");
    NATPY_CHECK(print != natpy::driver::pch_fingerprint("w", "clang++", "", "", "cmd"));
    write(rt / "natpy_rt" / "natpy.h", "2");
    NATPY_CHECK(print != natpy::driver::pch_fingerprint("w", "clang++", rt.string(), sgcl, "cmd"));

    const fs::path pch = dir.path() / "p.pch";
    NATPY_CHECK(!natpy::driver::pch_is_fresh(pch, print));
    write(pch, "pch");
    NATPY_CHECK(!natpy::driver::pch_is_fresh(pch, print));
    natpy::driver::record_pch_fingerprint(pch, print);
    NATPY_CHECK(natpy::driver::pch_is_fresh(pch, print));
    NATPY_CHECK(!natpy::driver::pch_is_fresh(pch, "other"));
    natpy::driver::discard_pch(pch);
    NATPY_CHECK(!fs::exists(pch) && !fs::exists(natpy::driver::pch_stamp_path(pch)));
}

// The worker pool (thread_pool.h): every item runs, whatever fails, and the first failure in item order is thrown.
void test_parallel_for() {
    std::vector<int> items(50);
    std::iota(items.begin(), items.end(), 0);
    for (const std::size_t jobs : {std::size_t{0}, std::size_t{1}, std::size_t{4}, std::size_t{200}}) {
        std::atomic<int> sum{0};
        natpy::driver::parallel_for(items, jobs, [&](int i) { sum += i; });
        NATPY_CHECK_EQ(sum.load(), 1225);

        std::atomic<int> ran{0};
        std::string caught;
        try {
            natpy::driver::parallel_for(items, jobs, [&](int i) {
                ++ran;
                if (i % 20 == 7) throw std::runtime_error("item " + std::to_string(i));
            });
        } catch (const std::runtime_error& error) {
            caught = error.what();
        }
        NATPY_CHECK_EQ(caught, std::string("item 7"));
        NATPY_CHECK_EQ(ran.load(), 50);
    }
    natpy::driver::parallel_for(std::vector<int>{}, 4, [](int) { NATPY_CHECK(false); });
}

}  // namespace

int main() {
    test_state_round_trip();
    test_make_depfile();
    test_msvc_source_dependencies();
    test_work_key();
    test_link_inputs();
    test_pch_freshness();
    test_parallel_for();
    return natpy::test::finish("incremental_test");
}
