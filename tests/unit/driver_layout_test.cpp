// driver_layout_test.cpp -- where natpy finds its resources (src/driver/install_layout.{h,cpp}) in every layout it is
// shipped in, over scratch directories and a made-up environment, and the quoting of --host-flags' arguments
// (src/driver/host_flags.{h,cpp}).

#include <filesystem>
#include <map>
#include <optional>
#include <string>
#include <system_error>
#include <vector>

#include "../../src/driver/host_flags.h"
#include "../../src/driver/install_layout.h"
#include "../../src/driver/long_path.h"
#include "test_check.h"
#include "test_files.h"

namespace fs = std::filesystem;
using namespace natpy::driver;
using natpy::test::read;
using natpy::test::TempDir;
using natpy::test::write;

namespace {

EnvLookup environment(std::map<std::string, std::string> variables) {
    return [variables](const std::string& name) -> std::optional<std::string> {
        const auto it = variables.find(name);
        if (it == variables.end()) return std::nullopt;
        return it->second;
    };
}

// The same directory, however its path is spelled.
bool same_dir(const std::string& a, const fs::path& b) {
    std::error_code ec;
    return !a.empty() && fs::equivalent(a, b, ec);
}

void install(const fs::path& prefix) {
    write(prefix / "include" / "natpy_rt" / "object.h", "runtime");
    write(prefix / "include" / "natpy_rt" / "detail" / "deep.h", "deep");
    write(prefix / "include" / "sgcl" / "sgcl.h", "sgcl");
    write(prefix / "include" / "miniz.h", "miniz");
    write(prefix / "include" / "foreign.h", "of another program");
    write(prefix / "lib" / "natpy" / "stdlib" / "b.natpylib" / "x", "bundle");
}

void test_install_prefix() {
    TempDir dir;
    const EnvLookup nothing = environment({});
    const std::string exe = (dir.path() / "tree" / "bin" / "natpy").string();
    NATPY_CHECK_EQ(find_install_prefix(exe, nothing), std::string());

    // An install: natpy in <prefix>/bin; a macOS app: in Contents/MacOS, its resources in Contents/Resources.
    install(dir.path() / "tree");
    NATPY_CHECK(same_dir(find_install_prefix(exe, nothing), dir.path() / "tree"));
    install(dir.path() / "N.app" / "Contents" / "Resources");
    NATPY_CHECK(same_dir(find_install_prefix((dir.path() / "N.app/Contents/MacOS/natpy").string(), nothing),
                         dir.path() / "N.app/Contents/Resources"));

    // The variables win, in order; one that names no install, or is empty, is passed over.
    install(dir.path() / "other");
    const std::string other = (dir.path() / "other").string();
    NATPY_CHECK(same_dir(find_install_prefix(exe, environment({{"NATPY_PREFIX", other}})), other));
    NATPY_CHECK(same_dir(find_install_prefix(exe, environment({{"NATPY_PREFIX", ""}, {"NATPY_INSTALL_PREFIX", other}})),
                         other));
    NATPY_CHECK(same_dir(find_install_prefix(exe, environment({{"NATPY_PREFIX", other + "/none"}})),
                         dir.path() / "tree"));
}

void test_user_cache_dir() {
    NATPY_CHECK_EQ(user_cache_dir(environment({})), std::string());
    NATPY_CHECK_EQ(user_cache_dir(environment({{"NATPY_CACHE_DIR", "/c"}, {"HOME", "/h"}})), std::string("/c"));
#if defined(__APPLE__)
    NATPY_CHECK_EQ(user_cache_dir(environment({{"HOME", "/h"}})), std::string("/h/Library/Caches/co.skivent.natpy"));
#elif defined(_WIN32)
    NATPY_CHECK_EQ(user_cache_dir(environment({{"LOCALAPPDATA", "C:\\l"}, {"APPDATA", "C:\\a"}})),
                   std::string("C:\\l\\Skivent\\NatPy\\Cache"));
    NATPY_CHECK_EQ(user_cache_dir(environment({{"USERPROFILE", "C:\\u"}, {"LOCALAPPDATA", ""}})),
                   std::string("C:\\u\\AppData\\Local\\Skivent\\NatPy\\Cache"));
#else
    NATPY_CHECK_EQ(user_cache_dir(environment({{"HOME", "/h"}, {"XDG_CACHE_HOME", "/x"}})),
                   std::string("/x/co.skivent.natpy"));
    NATPY_CHECK_EQ(user_cache_dir(environment({{"HOME", "/h"}, {"XDG_CACHE_HOME", ""}})),
                   std::string("/h/.cache/co.skivent.natpy"));
#endif
}

void test_home_prefix() {
    TempDir dir;
    const std::string prefix = (dir.path() / "install").string();
    const std::string cache = (dir.path() / "cache").string();
    install(prefix);
    NATPY_CHECK_EQ(home_prefix("", "1", cache), std::string());
    NATPY_CHECK_EQ(home_prefix(prefix, "1", ""), prefix);

    // natpy's own files are copied once per version, and nothing else of the prefix.
    const std::string home = home_prefix(prefix, "v1.2+x-1", cache);
    NATPY_CHECK_EQ(home, (fs::path(cache) / "stdlib" / "v1_2_x-1").string());
    NATPY_CHECK_EQ(read(fs::path(home) / "include" / "natpy_rt" / "detail" / "deep.h"), std::string("deep"));
    NATPY_CHECK_EQ(read(fs::path(home) / "include" / "miniz.h"), std::string("miniz"));
    NATPY_CHECK(fs::exists(fs::path(home) / "lib" / "natpy" / "stdlib" / "b.natpylib" / "x"));
    NATPY_CHECK(!fs::exists(fs::path(home) / "include" / "foreign.h"));
    write(fs::path(prefix) / "include" / "miniz.h", "changed");
    NATPY_CHECK_EQ(home_prefix(prefix, "v1.2+x-1", cache), home);
    NATPY_CHECK_EQ(read(fs::path(home) / "include" / "miniz.h"), std::string("miniz"));
    NATPY_CHECK(same_dir(home_prefix(prefix, "", cache), fs::path(cache) / "stdlib" / "dev"));

    // A copy that fails halfway is not used: the install itself still works.
    write(fs::path(cache) / "stdlib" / "2" / "include" / "natpy_rt", "a file in the way");
    NATPY_CHECK_EQ(home_prefix(prefix, "2", cache), prefix);
    write(dir.path() / "bare" / "x", "");  // nothing to copy, and a completion marker that cannot be written
    fs::create_directories(dir.path() / "marked" / "stdlib");
    write(dir.path() / "marked" / "stdlib" / "3", "");
    NATPY_CHECK_EQ(home_prefix((dir.path() / "bare").string(), "3", (dir.path() / "marked").string()),
                   (dir.path() / "bare").string());
    write(dir.path() / "file", "");
    NATPY_CHECK_EQ(home_prefix(prefix, "1", (dir.path() / "file").string()), prefix);

    NATPY_CHECK_EQ(resolve_install_prefix((dir.path() / "nowhere" / "natpy").string(), "1"),
                   find_install_prefix((dir.path() / "nowhere" / "natpy").string(), process_environment));

    // A virtual environment is used in place.
    write(fs::path(prefix) / "pyvenv.cfg", "");
    NATPY_CHECK_EQ(home_prefix(prefix, "4", cache), prefix);
}

void test_resources() {
    TempDir dir;
    const fs::path tree = dir.path() / "repo";
    const std::string dev = (tree / "build" / "scons" / "key" / "bin" / "natpy").string();
    write(dir.path() / "empty" / "x", "");

    // A build tree finds the sources four levels up, and its own bundles and script beside bin/.
    write(tree / "runtime" / "include" / "natpy_rt" / "object.h", "");
    write(tree / "third_party" / "sgcl" / "sgcl" / "sgcl.h", "");
    RuntimeIncludeDirs dirs = find_runtime_include_dirs(dev, "");
    NATPY_CHECK(same_dir(dirs.runtime, tree / "runtime" / "include"));
    NATPY_CHECK(same_dir(dirs.sgcl, tree / "third_party" / "sgcl"));
    fs::create_directories(tree / "build" / "scons" / "key" / "stdlib" / "bundles");
    StdlibLocations stdlib = stdlib_locations(dev, "", "t");
    NATPY_CHECK(stdlib.venv_dir.empty() && same_dir(stdlib.fixed_dir, tree / "build/scons/key/stdlib/bundles"));
    NATPY_CHECK_EQ(stdlib.candidates.size(), std::size_t{3});
    NATPY_CHECK_EQ(stdlib_locations(dev, dir.path().string(), "t").candidates.size(), std::size_t{4});
    const fs::path script = tree / "build/scons/key/share/natpy/tools/natpy_ast_dump.py";
    NATPY_CHECK_EQ(find_ast_dump_script(dev), std::string("tools/natpy_ast_dump.py"));
    write(script, "");
    NATPY_CHECK(same_dir(find_ast_dump_script(dev), script));

    // An install has everything under its prefix; a virtual environment also has bundles per target.
    const fs::path prefix = dir.path() / "install";
    install(prefix);
    write(prefix / "pyvenv.cfg", "");
    dirs = find_runtime_include_dirs((prefix / "bin" / "natpy").string(), prefix.string());
    NATPY_CHECK(same_dir(dirs.runtime, prefix / "include") && same_dir(dirs.miniz, prefix / "include"));
    NATPY_CHECK_EQ(dirs.list().size(), std::size_t{3});
    stdlib = stdlib_locations((prefix / "bin" / "natpy").string(), prefix.string(), "t");
    NATPY_CHECK_EQ(stdlib.venv_dir, (prefix / "lib" / "natpy" / "bundles" / "t").string());
    NATPY_CHECK(same_dir(stdlib.fixed_dir, prefix / "lib" / "natpy" / "stdlib"));

    // What a build cannot start without.
    NATPY_CHECK_EQ(missing_runtime_headers(dirs, false), std::string());
    dirs.sgcl.clear();
    NATPY_CHECK(missing_runtime_headers(dirs, false).find("SGCL headers not found") == 0);
    NATPY_CHECK_EQ(missing_runtime_headers(dirs, true), std::string());
    NATPY_CHECK_EQ(dirs.list().size(), std::size_t{2});
    dirs.runtime.clear();
    NATPY_CHECK(missing_runtime_headers(dirs, true).find("NatPy runtime headers not found") == 0);
}

void test_settings() {
    natpy::cli::Config config;
    NATPY_CHECK_EQ(fs::path(lto_cache_dir(config)).generic_string(), std::string(".natpy-cache/lto"));
    config.cache_dir = "c";
    NATPY_CHECK_EQ(fs::path(lto_cache_dir(config)).generic_string(), std::string("c/lto"));
    config.lto_cache = "l";
    NATPY_CHECK_EQ(lto_cache_dir(config), std::string("l"));
    config.no_lto_cache = true;
    NATPY_CHECK_EQ(lto_cache_dir(config), std::string());

    NATPY_CHECK_EQ(job_count(3, environment({{"NATPY_JOBS", "5"}})), std::size_t{3});
    NATPY_CHECK_EQ(job_count(-1, environment({{"NATPY_JOBS", "5"}})), std::size_t{5});
    for (const char* ignored : {"0", "-2", "five", "5x", ""}) {
        NATPY_CHECK_EQ(job_count(-1, environment({{"NATPY_JOBS", ignored}})), job_count(-1, environment({})));
    }
    NATPY_CHECK(job_count(-1, environment({})) >= 1);
}

void test_shell_arguments() {
    const std::pair<const char*, const char*> posix[] = {
        {"-I/usr/include", "-I/usr/include"}, {"", "''"}, {"a b", "'a b'"}, {"it's", "'it'\\''s'"}, {"$X", "'$X'"}};
    for (const auto& [argument, quoted] : posix) NATPY_CHECK_EQ(posix_shell_argument(argument), std::string(quoted));
    const std::pair<const char*, const char*> windows[] = {{"C:\\x", "C:\\x"},
                                                           {"", "\"\""},
                                                           {"C:\\a b\\", "\"C:\\a b\\\\\""},
                                                           {"a\\\"b", "\"a\\\\\\\"b\""},
                                                           {"a&b", "\"a&b\""}};
    for (const auto& [argument, quoted] : windows) {
        NATPY_CHECK_EQ(windows_shell_argument(argument), std::string(quoted));
    }
}

// The empty path is nothing, wherever natpy runs: made absolute for Windows' long paths it would be the working directory.
void test_empty_path() {
    TempDir dir;
    const fs::path deep = dir.path() / std::string(80, 'a') / std::string(80, 'b');
    fs::create_directories(extended_path(deep));
    const fs::path before = fs::current_path();
    std::error_code ec;  // legacy Windows refuses a working directory this long
    fs::current_path(deep, ec);
    NATPY_CHECK(extended_path("").empty() && !path_exists("") && path_exists("."));
    fs::current_path(before);
    write(dir.path() / "f", "");
    NATPY_CHECK(path_exists(dir.path() / "f") && !path_exists(dir.path() / "g"));

    NATPY_CHECK_EQ(directory_entries(dir.path(), ec).size(), std::size_t{2});
    NATPY_CHECK(!ec);
    NATPY_CHECK(directory_entries(dir.path() / "g", ec).empty() && ec);
}

}  // namespace

int main() {
    test_install_prefix();
    test_user_cache_dir();
    test_home_prefix();
    test_resources();
    test_settings();
    test_shell_arguments();
    test_empty_path();
    return natpy::test::finish("driver_layout_test");
}
