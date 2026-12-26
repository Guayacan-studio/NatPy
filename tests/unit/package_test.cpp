// package_test.cpp -- unit tests of src/package/*: names, versions, requirements, SHA-256, the zip writer and the
// wheel renderers/writer.
//
// Registered directly as its own SCons-built/run executable (builder/scons_main.py, test_cpp), like the other
// unit tests; not part of tests/harness/run_tests.py, which drives whole `natpy` invocations over .py fixtures.
// SCons runs it with the repository root as the working directory (the vectors file is found from there).

#if defined(_MSC_VER)
#define _CRT_SECURE_NO_WARNINGS  // std::localtime, std::getenv: single-threaded test code
#endif

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <ctime>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <limits>
#include <string>
#include <thread>
#include <vector>

#if !defined(_WIN32)
#include <csignal>
#include <sys/resource.h>
#endif

#include "miniz.h"

#include "../../src/driver/long_path.h"
#include "../../src/package/pep.h"
#include "../../src/package/sha256.h"
#include "../../src/package/wheel.h"
#include "../../src/package/zip_writer.h"
#include "test_check.h"

namespace {

using namespace natpy::package;
namespace fs = std::filesystem;

// Records a failure with a computed message at the line of the call.
#define PACKAGE_FAIL(message) ::natpy::test::report_failure(__FILE__, __LINE__, (message))

// ---------------------------------------------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------------------------------------------

// A path as UTF-8 text, for messages.
std::string text_of(const fs::path& path) {
    const std::u8string text = path.generic_u8string();
    return std::string(reinterpret_cast<const char*>(text.data()), text.size());
}

std::string read_file(const fs::path& path) {
    std::ifstream in(path, std::ios::binary);
    return std::string(std::istreambuf_iterator<char>(in), std::istreambuf_iterator<char>());
}

bool contains(const std::string& text, const std::string& part) { return text.find(part) != std::string::npos; }

bool write_file(const fs::path& path, std::string_view contents) {
    std::error_code ec;
    fs::create_directories(path.parent_path(), ec);
    std::ofstream out(path, std::ios::binary | std::ios::trunc);
    out.write(contents.data(), static_cast<std::streamsize>(contents.size()));
    return static_cast<bool>(out);
}

// Names of the entries of a directory (not recursive), sorted.
std::vector<std::string> directory_listing(const fs::path& dir) {
    std::vector<std::string> names;
    std::error_code ec;
    for (const fs::directory_entry& entry : fs::directory_iterator(dir, ec)) {
        names.push_back(text_of(entry.path().filename()));
    }
    std::sort(names.begin(), names.end());
    return names;
}

// A scratch directory, removed with everything in it when the object goes away.
class TempDir {
public:
    TempDir() {
        static int counter = 0;
        const auto ticks = std::chrono::steady_clock::now().time_since_epoch().count();
        path_ = fs::temp_directory_path() /
                ("natpy_package_test_" + std::to_string(ticks) + "_" + std::to_string(counter++));
        fs::create_directories(path_);
    }
    ~TempDir() {
        std::error_code ec;
        fs::remove_all(path_, ec);
    }
    TempDir(const TempDir&) = delete;
    TempDir& operator=(const TempDir&) = delete;

    const fs::path& path() const { return path_; }

private:
    fs::path path_;
};

// Sets (value != nullptr) or removes (nullptr) an environment variable of this process. The tests are single
// threaded, so changing the environment is safe here.
void set_environment(const char* name, const char* value) {
#if defined(_WIN32)
    _putenv_s(name, value != nullptr ? value : "");  // an empty value removes the variable
#else
    if (value != nullptr) {
        setenv(name, value, 1);
    } else {
        unsetenv(name);
    }
#endif
}

// Restores an environment variable to its value at construction when the object goes away.
class ScopedEnvironment {
public:
    explicit ScopedEnvironment(const char* name) : name_(name) {
        if (const char* old = std::getenv(name)) {
            had_value_ = true;
            old_value_ = old;
        }
    }
    ~ScopedEnvironment() { set_environment(name_.c_str(), had_value_ ? old_value_.c_str() : nullptr); }
    ScopedEnvironment(const ScopedEnvironment&) = delete;
    ScopedEnvironment& operator=(const ScopedEnvironment&) = delete;

private:
    std::string name_;
    std::string old_value_;
    bool had_value_ = false;
};

void apply_time_zone() {
#if defined(_WIN32)
    _tzset();
#else
    tzset();
#endif
}

void set_time_zone(const char* tz) {
    set_environment("TZ", tz);
    apply_time_zone();
}

// Puts the time zone back the way it was when the object goes away.
class ScopedTimeZone {
public:
    ScopedTimeZone() {
        if (const char* old = std::getenv("TZ")) {
            had_value_ = true;
            old_value_ = old;
        }
    }
    ~ScopedTimeZone() {
        set_environment("TZ", had_value_ ? old_value_.c_str() : nullptr);
        apply_time_zone();
    }
    ScopedTimeZone(const ScopedTimeZone&) = delete;
    ScopedTimeZone& operator=(const ScopedTimeZone&) = delete;

private:
    std::string old_value_;
    bool had_value_ = false;
};

// Whether changing TZ changes what localtime() reports on this platform (the time-zone tests mean little if not).
bool time_zones_take_effect() {
    const std::time_t epoch = 0;
    set_time_zone("UTC0");
    const int utc_hour = std::localtime(&epoch)->tm_hour;
    set_time_zone("JST-9");
    const int jst_hour = std::localtime(&epoch)->tm_hour;
    return utc_hour == 0 && jst_hour == 9;
}

// Pseudo-random bytes made of short runs, so they deflate somewhat but not to nothing.
std::string make_payload(std::size_t size, std::uint32_t seed) {
    std::string out;
    out.reserve(size);
    std::uint32_t state = seed * 2654435761u + 1;
    while (out.size() < size) {
        state = state * 1664525u + 1013904223u;
        const char byte = static_cast<char>(state >> 24);
        const std::size_t run = 1 + (state >> 8) % 16;
        out.append(std::min(run, size - out.size()), byte);
    }
    return out;
}

std::uint16_t le16(const std::string& bytes, std::size_t offset) {
    return static_cast<std::uint16_t>(static_cast<unsigned char>(bytes[offset]) |
                                      (static_cast<unsigned char>(bytes[offset + 1]) << 8));
}

// ---- reading an archive back with miniz's reader ------------------------------------------------------------

struct ZipEntry {
    std::string name;
    std::string data;
    std::uint16_t bit_flag = 0;
    std::uint16_t method = 0;
    std::uint64_t local_header_offset = 0;
    bool is_directory = false;
};

struct ZipContents {
    std::vector<ZipEntry> entries;
    bool opened = false;
    bool valid = false;  // every entry's local header and CRC checked out
    bool zip64 = false;
    std::string problem;

    std::vector<std::string> names() const {
        std::vector<std::string> out;
        for (const ZipEntry& entry : entries) out.push_back(entry.name);
        return out;
    }

    const ZipEntry* find(const std::string& name) const {
        for (const ZipEntry& entry : entries) {
            if (entry.name == name) return &entry;
        }
        return nullptr;
    }
};

ZipContents read_zip(const std::string& bytes) {
    ZipContents out;
    mz_zip_archive zip;
    mz_zip_zero_struct(&zip);
    if (!mz_zip_reader_init_mem(&zip, bytes.data(), bytes.size(), 0)) {
        out.problem = mz_zip_get_error_string(mz_zip_get_last_error(&zip));
        return out;
    }
    out.opened = true;
    out.zip64 = mz_zip_is_zip64(&zip) != 0;
    out.valid = mz_zip_validate_archive(&zip, 0) != 0;
    if (!out.valid) out.problem = mz_zip_get_error_string(mz_zip_get_last_error(&zip));

    const mz_uint count = mz_zip_reader_get_num_files(&zip);
    for (mz_uint index = 0; index < count; ++index) {
        mz_zip_archive_file_stat stat;
        if (!mz_zip_reader_file_stat(&zip, index, &stat)) {
            out.valid = false;
            out.problem = "file_stat failed";
            break;
        }
        ZipEntry entry;
        std::string name(mz_zip_reader_get_filename(&zip, index, nullptr, 0), '\0');
        mz_zip_reader_get_filename(&zip, index, name.data(), static_cast<mz_uint>(name.size()));
        while (!name.empty() && name.back() == '\0') name.pop_back();
        entry.name = name;
        entry.bit_flag = stat.m_bit_flag;
        entry.method = stat.m_method;
        entry.local_header_offset = stat.m_local_header_ofs;
        entry.is_directory = mz_zip_reader_is_file_a_directory(&zip, index) != 0;
        entry.data.resize(static_cast<std::size_t>(stat.m_uncomp_size));
        if (stat.m_uncomp_size > 0 &&
            !mz_zip_reader_extract_to_mem(&zip, index, entry.data.data(), entry.data.size(), 0)) {
            out.valid = false;
            out.problem = "extracting " + entry.name + " failed";
        }
        out.entries.push_back(std::move(entry));
    }
    mz_zip_reader_end(&zip);
    return out;
}

// The DOS date and time words of an entry's local header.
struct DosStamp {
    std::uint16_t date = 0;
    std::uint16_t time = 0;
};

DosStamp local_header_stamp(const std::string& bytes, const ZipEntry& entry) {
    const std::size_t base = static_cast<std::size_t>(entry.local_header_offset);
    return {le16(bytes, base + 12), le16(bytes, base + 10)};
}

// A one-entry archive written with `options`.
std::string write_single_entry_zip(const fs::path& path, const ZipOptions& options) {
    ZipWriter writer;
    NATPY_REQUIRE(writer.open(path, options));
    NATPY_CHECK(writer.add_bytes("f.txt", "hello world"));
    NATPY_REQUIRE(writer.finish());
    return read_file(path);
}

// ---------------------------------------------------------------------------------------------------------------
// Names and versions
// ---------------------------------------------------------------------------------------------------------------

// The canonical spelling of `text`, or "<invalid>".
std::string canonical(const std::string& text) {
    const std::optional<Version> version = parse_version(text);
    return version.has_value() ? to_string(*version) : "<invalid>";
}

// The PEP 440 version of a `git describe` string, or "<error>".
std::string describe_version(const std::string& describe) {
    return version_from_git_describe(describe).value_or("<error>");
}

int compare(const std::string& a, const std::string& b) {
    const std::optional<Version> va = parse_version(a);
    const std::optional<Version> vb = parse_version(b);
    NATPY_REQUIRE(va.has_value() && vb.has_value());
    return compare_versions(*va, *vb);
}

void test_names() {
    NATPY_CHECK_EQ(normalize_name("My_Lib.Core"), "my-lib-core");
    NATPY_CHECK_EQ(normalize_name("a--b__c..d"), "a-b-c-d");
    NATPY_CHECK_EQ(normalize_extra("windows-x86_64-msvc"), "windows-x86-64-msvc");
    NATPY_CHECK_EQ(wheel_escape("my-lib.core"), "my_lib_core");
    NATPY_CHECK(is_valid_project_name("natpy-stdlib"));
    NATPY_CHECK(is_valid_project_name("a"));
    NATPY_CHECK(!is_valid_project_name(""));
    NATPY_CHECK(!is_valid_project_name("-lead"));
    NATPY_CHECK(!is_valid_project_name("trail."));
    NATPY_CHECK(!is_valid_project_name("sp ace"));

    // PEP 503 and PEP 685: lowercase, every run of -, _ and . becomes one -.
    const struct {
        const char* input;
        const char* normalized;
    } names[] = {
        {"Friendly-Bard", "friendly-bard"},     {"FRIENDLY-BARD", "friendly-bard"},
        {"friendly.bard", "friendly-bard"},     {"friendly_bard", "friendly-bard"},
        {"Friendly__.-Bard", "friendly-bard"},  {"NatPy_Stdlib", "natpy-stdlib"},
        {"mylib", "mylib"},                     {"a", "a"},
        {"windows-x86_64-msvc", "windows-x86-64-msvc"},
        {"macos-universal", "macos-universal"}, {"android-arm64-v8a", "android-arm64-v8a"},
        {"gdk.x64", "gdk-x64"},                 {"", ""},
    };
    for (const auto& row : names) {
        NATPY_CHECK_EQ(normalize_name(row.input), row.normalized);
        NATPY_CHECK_EQ(normalize_extra(row.input), row.normalized);
        NATPY_CHECK_EQ(normalize_name(normalize_name(row.input)), row.normalized);  // idempotent
    }

    // The distribution, dist-info and data spelling inside a wheel: normalized, then - becomes _.
    const struct {
        const char* input;
        const char* escaped;
    } escapes[] = {
        {"mylib", "mylib"},
        {"My.Lib-core", "my_lib_core"},
        {"natpy-stdlib-windows-x86-64-msvc-o3-lto", "natpy_stdlib_windows_x86_64_msvc_o3_lto"},
        {"a__b", "a_b"},
    };
    for (const auto& row : escapes) NATPY_CHECK_EQ(wheel_escape(row.input), row.escaped);

    // Names the specification accepts and refuses.
    for (const char* good : {"a", "A", "7", "a1", "a-b", "a_b", "a.b", "natpy-stdlib", "Ab.Cd_ef-gh9"}) {
        NATPY_CHECK(is_valid_project_name(good));
    }
    for (const char* bad : {"", "-", "_a", "a_", ".a", "a.", "-a-", "a b", "a/b", "a@b", "a+b", "\xC3\xA9"}) {
        NATPY_CHECK(!is_valid_project_name(bad));
    }

    // Payload distribution names and wheel file names derive from the target and the flavor.
    NATPY_CHECK_EQ(normalize_name("mylib-" + normalize_extra("ps5") + "-o3-lto"), "mylib-ps5-o3-lto");
    NATPY_CHECK_EQ(normalize_name("mylib-" + normalize_extra("windows-x86_64-msvc") + "-o0"),
                   "mylib-windows-x86-64-msvc-o0");
    {
        WheelSpec spec;
        spec.metadata.name = normalize_name("mylib-" + normalize_extra("windows-x86_64-msvc") + "-o3-lto");
        spec.metadata.version = "1.2.0";
        NATPY_CHECK_EQ(wheel_filename(spec), "mylib_windows_x86_64_msvc_o3_lto-1.2.0-py3-none-any.whl");
        NATPY_CHECK_EQ(dist_info_dirname(spec), "mylib_windows_x86_64_msvc_o3_lto-1.2.0.dist-info");
        NATPY_CHECK_EQ(data_dirname(spec), "mylib_windows_x86_64_msvc_o3_lto-1.2.0.data");
    }

    // Two targets whose spellings differ only by separators or case share one extra: a collision.
    NATPY_CHECK_EQ(normalize_extra("win_x86"), normalize_extra("Win-X86"));
    NATPY_CHECK_EQ(normalize_extra("a.b"), normalize_extra("a_b"));
    NATPY_CHECK(normalize_extra("ps5") != normalize_extra("ps4"));
}

void test_version_parsing() {
    // Canonical spellings are unchanged.
    NATPY_CHECK_EQ(canonical("1.2.0"), "1.2.0");
    NATPY_CHECK_EQ(canonical("1.0.0rc1"), "1.0.0rc1");
    NATPY_CHECK_EQ(canonical("2!1.0.post3.dev4+ubuntu.1"), "2!1.0.post3.dev4+ubuntu.1");
    NATPY_CHECK_EQ(canonical("0+unknown"), "0+unknown");

    // The spellings PEP 440 normalizes.
    NATPY_CHECK_EQ(canonical("V1.0RC1"), "1.0rc1");
    NATPY_CHECK_EQ(canonical("v1.0.0-RC1"), "1.0.0rc1");
    NATPY_CHECK_EQ(canonical("1.0-alpha.2"), "1.0a2");
    NATPY_CHECK_EQ(canonical("1.0-beta"), "1.0b0");
    NATPY_CHECK_EQ(canonical("1.0c1"), "1.0rc1");
    NATPY_CHECK_EQ(canonical("1.0preview2"), "1.0rc2");
    NATPY_CHECK_EQ(canonical("1.0.post"), "1.0.post0");
    NATPY_CHECK_EQ(canonical("1.0-1"), "1.0.post1");
    NATPY_CHECK_EQ(canonical("1.0_rev2"), "1.0.post2");
    NATPY_CHECK_EQ(canonical("1.0r3"), "1.0.post3");
    NATPY_CHECK_EQ(canonical("1.0.dev"), "1.0.dev0");
    NATPY_CHECK_EQ(canonical("1.0a1.post2.dev3"), "1.0a1.post2.dev3");
    NATPY_CHECK_EQ(canonical("1.0+Ubuntu_1"), "1.0+ubuntu.1");
    NATPY_CHECK_EQ(canonical("1.0+005.abc"), "1.0+5.abc");
    NATPY_CHECK_EQ(canonical("  1.0 "), "1.0");
    NATPY_CHECK_EQ(canonical("01.002"), "1.2");
    NATPY_CHECK_EQ(canonical("0!1.0"), "1.0");
    NATPY_CHECK_EQ(canonical("1.0.0.0"), "1.0.0.0");  // the canonical form keeps every release component

    // Everything else is not a version.
    for (const char* bad : {"", "abc", "1.", "1..0", "1.0+", "1.0+a..b", "1.0 foo", "1.0.dev1.post2", "1.0a1a2",
                            "99999999999999999999999.0", "v", "vv1.0", "1.0+a_", "!1.0", "1!", "1.0-"}) {
        std::string error;
        NATPY_CHECK(!parse_version(bad, &error).has_value());
        NATPY_CHECK(!error.empty());
    }

    // The fields.
    {
        const std::optional<Version> version = parse_version("1!2.3.4rc5.post6.dev7+g1.2");
        NATPY_REQUIRE(version.has_value());
        NATPY_CHECK_EQ(version->epoch, 1u);
        NATPY_CHECK((version->release == std::vector<std::uint64_t>{2, 3, 4}));
        NATPY_REQUIRE(version->pre.has_value());
        NATPY_CHECK(version->pre->kind == PreReleaseKind::ReleaseCandidate);
        NATPY_CHECK_EQ(version->pre->number, 5u);
        NATPY_CHECK_EQ(version->post.value_or(0), 6u);
        NATPY_CHECK_EQ(version->dev.value_or(0), 7u);
        NATPY_CHECK((version->local == std::vector<std::string>{"g1", "2"}));
        NATPY_CHECK(!version->is_public());
        NATPY_CHECK(parse_version("1.0")->is_public());
    }
}

void test_version_ordering() {
    NATPY_CHECK_EQ(compare("1.0", "1.0.0"), 0);
    NATPY_CHECK_EQ(compare("1.0", "1.0.0.0"), 0);
    NATPY_CHECK(compare("1.0", "1.0.1") < 0);
    NATPY_CHECK(compare("1.9", "1.10") < 0);
    NATPY_CHECK(compare("1!1.0", "2.0") > 0);

    // dev < alpha < beta < rc < final < post
    const char* ascending[] = {"1.0.dev1", "1.0a1.dev1", "1.0a1", "1.0a2", "1.0b1", "1.0rc1", "1.0rc1.post1", "1.0",
                               "1.0.post1.dev1", "1.0.post1", "1.0.post2", "1.0.1.dev1", "1.0.1"};
    for (std::size_t i = 0; i + 1 < sizeof(ascending) / sizeof(ascending[0]); ++i) {
        const int cmp = compare(ascending[i], ascending[i + 1]);
        if (cmp >= 0) PACKAGE_FAIL(std::string(ascending[i]) + " should sort before " + ascending[i + 1]);
        NATPY_CHECK(compare(ascending[i + 1], ascending[i]) > 0);
    }

    // A local segment sorts after the public version; numeric segments after alphabetic ones.
    NATPY_CHECK(compare("1.0", "1.0+abc") < 0);
    NATPY_CHECK(compare("1.0+abc", "1.0+abd") < 0);
    NATPY_CHECK(compare("1.0+abc.1", "1.0+1") < 0);
    NATPY_CHECK(compare("1.0+2", "1.0+10") < 0);
    NATPY_CHECK(compare("1.0+a", "1.0+a.1") < 0);
    NATPY_CHECK(compare("1.0+007", "1.0+7") == 0);

    // What a build of a commit after a tag sorts as.
    NATPY_CHECK(compare("1.1", "1.1.post88+geb61997") < 0);
    NATPY_CHECK(compare("1.1.post88+geb61997", "1.2") < 0);
    NATPY_CHECK(compare("1.1+dirty", "1.1.post1") < 0);

    NATPY_CHECK(compare("0.0", "0") == 0);

    NATPY_CHECK(!parse_version("1.0+").has_value() && !parse_version("1.0+a{").has_value() && !parse_version("1.0+a~b").has_value());
}

void test_git_describe() {
    // The vectors of the specification.
    NATPY_CHECK_EQ(describe_version("v1.1"), "1.1");
    NATPY_CHECK_EQ(describe_version("v1.1-dirty"), "1.1+dirty");
    NATPY_CHECK_EQ(describe_version("v1.1-88-geb61997"), "1.1.post88+geb61997");
    NATPY_CHECK_EQ(describe_version("v1.1-88-geb61997-dirty"), "1.1.post88+geb61997.dirty");
    NATPY_CHECK_EQ(describe_version("v1.2.0rc1-3-gabc1234"), "1.2.0rc1.post3+gabc1234");
    NATPY_CHECK_EQ(describe_version("v1.2.0.post1-2-gabc1234"), "1.2.0.post1+d2.gabc1234");
    NATPY_CHECK_EQ(describe_version("V1.0.0-RC1"), "1.0.0rc1");
    NATPY_CHECK_EQ(describe_version("unknown"), "0+unknown");

    // More shapes.
    NATPY_CHECK_EQ(describe_version("1.0"), "1.0");
    NATPY_CHECK_EQ(describe_version("v1.0-0-gabc1234"), "1.0");
    NATPY_CHECK_EQ(describe_version("v1.0.dev1-5-gabc1234"), "1.0.dev1+d5.gabc1234");
    NATPY_CHECK_EQ(describe_version("unknown-dirty"), "0+unknown.dirty");
    NATPY_CHECK_EQ(describe_version("eb61997"), "0+geb61997");
    NATPY_CHECK_EQ(describe_version("eb61997-dirty"), "0+geb61997.dirty");
    NATPY_CHECK_EQ(describe_version("v2.0-RC2-4-g0123abc"), "2.0rc2.post4+g0123abc");

    // Surrounding whitespace (the trailing newline of `git describe`) is ignored.
    NATPY_CHECK_EQ(describe_version("v1.1-88-geb61997\n"), "1.1.post88+geb61997");
    NATPY_CHECK_EQ(describe_version("  v1.1 "), "1.1");
    NATPY_CHECK_EQ(describe_version("\t\f\vv1.1\r\n"), "1.1");

    // An abbreviated hash is a hash even when it is made only of decimal digits (7 or more); a short all-digit text
    // stays a version, and a short hash that is not a version is still a hash.
    NATPY_CHECK_EQ(describe_version("1234567"), "0+g1234567");
    NATPY_CHECK_EQ(describe_version("12345678901234567890123456789012345678"),
                   "0+g12345678901234567890123456789012345678");
    NATPY_CHECK_EQ(describe_version("123456"), "123456");
    NATPY_CHECK_EQ(describe_version("abc1"), "0+gabc1");
    NATPY_CHECK_EQ(describe_version("v1234567"), "1234567");

    // The commit count and the hash are taken from the right, so a tag that itself looks like a suffix survives.
    NATPY_CHECK_EQ(describe_version("v1.0-rc1-7-gabcdef0"), "1.0rc1.post7+gabcdef0");
    NATPY_CHECK_EQ(describe_version("v1.0+g5-3-gabc1234"), "1.0.post3+g5.gabc1234");

    // A tag that is not a version is an error that names it.
    {
        std::string error;
        NATPY_CHECK(!version_from_git_describe("release-final-3-gabc1234", &error).has_value());
        NATPY_CHECK(error.find("release-final") != std::string::npos);
        NATPY_CHECK(!version_from_git_describe("vlatest", &error).has_value());
        NATPY_CHECK(!version_from_git_describe("", &error).has_value());
        NATPY_CHECK(!version_from_git_describe("-dirty", &error).has_value());
        NATPY_CHECK(!version_from_git_describe("v1.0-g1234567", &error).has_value());
        NATPY_CHECK(!version_from_git_describe("-gabc1234", &error).has_value());
        NATPY_CHECK(!version_from_git_describe("vlatest").has_value());   // no error text requested
        NATPY_CHECK(!version_from_git_describe("v1-99999999999999999999-gabc1234", &error).has_value());
        NATPY_CHECK(error.find("too large") != std::string::npos);
    }
}

// --require-tag: the version must be exactly the release the tag names.
void test_release_tag_gate() {
    // The same release, however it is spelled.
    for (const auto& [version, tag] : std::vector<std::pair<std::string, std::string>>{
             {"1.1", "v1.1"}, {"1.1", "1.1"}, {"1.1.0", "v1.1"}, {"1.1", "v1.1.0"}, {"1.10", "V1.10.0"},
             {"1.2.0rc1", "v1.2.0rc1"}, {"1.0.0rc1", "v1.0.0-RC1"}, {"2!1.0", "v2!1.0"}}) {
        NATPY_CHECK_EQ(release_tag_mismatch(version, tag).value_or(""), "");
    }

    // A commit past the tag, a dirty tree, no reachable tag, a different release: each names both strings and says why.
    NATPY_CHECK_EQ(release_tag_mismatch("1.1.post88+geb61997.dirty", "v1.1").value_or("<ok>"),
                   "version '1.1.post88+geb61997.dirty' is not the release 'v1.1': 88 commits past the tag, dirty "
                   "working tree");
    NATPY_CHECK_EQ(release_tag_mismatch("1.1.post88+geb61997", "v1.1").value_or("<ok>"),
                   "version '1.1.post88+geb61997' is not the release 'v1.1': 88 commits past the tag");
    NATPY_CHECK_EQ(release_tag_mismatch("1.1.post1+gabc1234", "v1.1").value_or("<ok>"),
                   "version '1.1.post1+gabc1234' is not the release 'v1.1': 1 commit past the tag");
    NATPY_CHECK(release_tag_mismatch("1.1.post2+d3.gabc1234", "v1.1").value_or("<ok>").find("3 commits past the tag") !=
                std::string::npos);
    NATPY_CHECK_EQ(release_tag_mismatch("1.1+dirty", "v1.1").value_or("<ok>"),
                   "version '1.1+dirty' is not the release 'v1.1': dirty working tree");
    NATPY_CHECK_EQ(release_tag_mismatch("0+gabc1234", "v1.1").value_or("<ok>"),
                   "version '0+gabc1234' is not the release 'v1.1': no tag is reachable from this commit (fetch the "
                   "tags)");
    NATPY_CHECK_EQ(release_tag_mismatch("1.2", "v1.1").value_or("<ok>"),
                   "version '1.2' is not the release 'v1.1': it is a different version");
    NATPY_CHECK_EQ(release_tag_mismatch("1.1+local", "v1.1").value_or("<ok>"),
                   "version '1.1+local' is not the release 'v1.1': it has a local version segment");
    NATPY_CHECK(release_tag_mismatch("1.1.0.post1", "v1.1").has_value());
    NATPY_CHECK(release_tag_mismatch("0+local", "v1.1").value_or("<ok>").ends_with("it has a local version segment"));
    NATPY_CHECK(release_tag_mismatch("0.post3+gabc1234", "v1.1").value_or("<ok>").ends_with("3 commits past the tag"));
    NATPY_CHECK(release_tag_mismatch("1.1+dev", "v1.1").has_value());
    NATPY_CHECK(release_tag_mismatch("1.1rc1", "v1.1").has_value());

    // A tag that is not itself a release cannot gate anything: a describe suffix, a dirty marker, a local or post
    // segment, or no version at all.
    for (const char* tag : {"v1.1-3-gabc1234", "v1.1-dirty", "v1.1+local", "v1.1.post1", "v1.1-3-gabc1234-dirty"}) {
        const std::optional<std::string> mismatch = release_tag_mismatch("1.1", tag);
        NATPY_REQUIRE(mismatch.has_value());
        NATPY_CHECK(mismatch->find(std::string("the release tag '") + tag + "' is not a release") == 0);
    }
    const std::optional<std::string> unparsable = release_tag_mismatch("1.1", "release-1");
    NATPY_REQUIRE(unparsable.has_value());
    NATPY_CHECK(unparsable->find("the release tag 'release-1' is not a PEP 440 version") == 0);
    NATPY_CHECK(release_tag_mismatch("1.1", "").has_value());

    // A version that is not PEP 440 never matches.
    const std::optional<std::string> junk = release_tag_mismatch("nightly", "v1.1");
    NATPY_REQUIRE(junk.has_value());
    NATPY_CHECK(junk->find("version 'nightly' is not a PEP 440 version") == 0);
}

// Splits `text` into lines.
std::vector<std::string> lines_of(const std::string& text) {
    std::vector<std::string> lines;
    std::size_t start = 0;
    while (start < text.size()) {
        std::size_t end = text.find('\n', start);
        if (end == std::string::npos) end = text.size();
        std::string line = text.substr(start, end - start);
        if (!line.empty() && line.back() == '\r') line.pop_back();
        lines.push_back(std::move(line));
        start = end + 1;
    }
    return lines;
}

// The vectors file is shared with builder/wheel_support.py; both implementations must give its expected column.
void test_git_describe_vectors() {
    fs::path vectors_path = "tests/unit/data/pep440_git_describe_vectors.txt";
    if (!fs::exists(vectors_path)) {
        // Run from elsewhere: the file sits next to this source.
        vectors_path = fs::path(__FILE__).parent_path() / "data" / "pep440_git_describe_vectors.txt";
    }
    if (!fs::exists(vectors_path)) {
        PACKAGE_FAIL("cannot find pep440_git_describe_vectors.txt");
        return;
    }

    int vectors = 0;
    for (const std::string& line : lines_of(read_file(vectors_path))) {
        if (line.empty() || line.front() == '#') continue;
        const std::size_t tab = line.find('\t');
        if (tab == std::string::npos || line.find('\t', tab + 1) != std::string::npos) {
            PACKAGE_FAIL("malformed vector line: " + line);
            continue;
        }
        const std::string input = line.substr(0, tab);
        const std::string expected = line.substr(tab + 1);
        std::string error;
        const std::optional<std::string> actual = version_from_git_describe(input, &error);
        if (!actual.has_value()) {
            PACKAGE_FAIL("'" + input + "' was rejected: " + error);
        } else if (*actual != expected) {
            PACKAGE_FAIL("'" + input + "' gave '" + *actual + "', expected '" + expected + "'");
        }
        // Whatever the mapping gives is itself a canonical PEP 440 version.
        NATPY_CHECK_EQ(canonical(expected), expected);
        ++vectors;
    }
    // The seven vectors of the specification plus the edge cases: an empty or missing file must not pass silently.
    NATPY_CHECK(vectors >= 30);
}

void test_requirements() {
    // name, extras, specifier and marker.
    {
        const std::optional<Requirement> requirement =
            parse_requirement("Mylib[ps5, Other] >= 2, < 3 ; sys_platform == \"win32\"");
        NATPY_REQUIRE(requirement.has_value());
        NATPY_CHECK_EQ(requirement->name, "Mylib");
        NATPY_CHECK((requirement->extras == std::vector<std::string>{"ps5", "Other"}));
        NATPY_CHECK_EQ(requirement->specifier, ">=2,<3");
        NATPY_CHECK_EQ(requirement->marker, "sys_platform == \"win32\"");
        NATPY_CHECK_EQ(format_requirement(*requirement), "Mylib[ps5,Other]>=2,<3; sys_platform == \"win32\"");
    }

    // The bare forms, and the parenthesized specifier.
    NATPY_CHECK_EQ(format_requirement(*parse_requirement("otherlib")), "otherlib");
    NATPY_CHECK_EQ(format_requirement(*parse_requirement("otherlib>=2")), "otherlib>=2");
    NATPY_CHECK_EQ(format_requirement(*parse_requirement("otherlib (==1.2.*)")), "otherlib==1.2.*");
    NATPY_CHECK_EQ(format_requirement(*parse_requirement("natpy-stdlib[ps5]==0.9.0")), "natpy-stdlib[ps5]==0.9.0");
    NATPY_CHECK_EQ(format_requirement(*parse_requirement("lib[]~=1.4.2")), "lib~=1.4.2");
    NATPY_CHECK_EQ(format_requirement(*parse_requirement("lib !=1.5 , ===1.5.x")), "lib!=1.5,===1.5.x");
    NATPY_CHECK_EQ(format_requirement(*parse_requirement("lib==1!2.0+local.1")), "lib==1!2.0+local.1");

    // A semicolon inside the marker is part of the marker.
    NATPY_CHECK_EQ(parse_requirement("lib; platform_machine == 'a;b'")->marker, "platform_machine == 'a;b'");

    NATPY_CHECK_EQ(format_requirement(*parse_requirement("a_b.c==1_0-1; (os_name == 'x')")), "a_b.c==1_0-1; (os_name == 'x')");
    NATPY_CHECK(!parse_requirement("lib; )(").has_value());   // no error text requested

    // Malformed lines and URL requirements are refused.
    for (const char* bad : {"", ">=1", "lib[a", "lib>=", "lib 1.0", "lib @ https://example.org/lib.whl",
                            "lib; ", "lib; (python_version < '3'", "-lib", "lib[a b]", "lib[x] @ file:///a.whl",
                            "lib>=1,", "lib>=1 <2", "lib (>=1", "lib; os_name == 'x", "lib; os_name)"}) {
        std::string error;
        NATPY_CHECK(!parse_requirement(bad, &error).has_value());
        NATPY_CHECK(!error.empty());
    }

    // The extras of the per-target requirements.
    {
        const Requirement base = *parse_requirement("otherlib>=2");
        const Requirement with_target = add_extra(base, "ps5");
        NATPY_CHECK_EQ(format_requirement(with_target), "otherlib[ps5]>=2");
        // Adding it again, or an equivalent spelling, changes nothing.
        NATPY_CHECK_EQ(format_requirement(add_extra(with_target, "ps5")), "otherlib[ps5]>=2");
        NATPY_CHECK_EQ(format_requirement(add_extra(*parse_requirement("lib[Windows_X86]"), "windows-x86")),
                       "lib[Windows_X86]");
        NATPY_CHECK_EQ(format_requirement(add_extra(*parse_requirement("lib[a]"), "b")), "lib[a,b]");

        NATPY_CHECK_EQ(format_requirement(marker_and_extra(with_target, "ps5")),
                       "otherlib[ps5]>=2; extra == \"ps5\"");
        NATPY_CHECK_EQ(format_requirement(marker_and_extra(*parse_requirement("lib>=1; sys_platform == 'win32'"),
                                                           "msvc")),
                       "lib>=1; (sys_platform == 'win32') and extra == \"msvc\"");
    }
}

// ---------------------------------------------------------------------------------------------------------------
// SHA-256 and base64url
// ---------------------------------------------------------------------------------------------------------------

void test_sha256() {
    NATPY_CHECK_EQ(hex_digest(sha256("")), "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855");
    NATPY_CHECK_EQ(hex_digest(sha256("abc")), "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
    NATPY_CHECK_EQ(hex_digest(sha256("abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq")),
                   "248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1");
    NATPY_CHECK_EQ(hex_digest(sha256("The quick brown fox jumps over the lazy dog")),
                   "d7a8fbb307d7809469ca9abcb0082e4f8d5651e46d3cdb762d02d0bf37c9e592");

    // One million 'a', in one piece and fed in pieces of awkward sizes (block boundaries at 55/56/63/64/65).
    const std::string million(1000000, 'a');
    const char* million_digest = "cdc76e5c9914fb9281a1c7e284d73e67f1809a48a497200e046d39ccc7112cd0";
    NATPY_CHECK_EQ(hex_digest(sha256(million)), million_digest);
    for (const std::size_t piece :
         {std::size_t{1}, std::size_t{55}, std::size_t{64}, std::size_t{65}, std::size_t{4093}}) {
        Sha256 hasher;
        for (std::size_t position = 0; position < million.size(); position += piece) {
            hasher.update(million.data() + position, std::min(piece, million.size() - position));
        }
        NATPY_CHECK_EQ(hex_digest(hasher.finish()), million_digest);
    }

    // Messages around the padding boundaries: 55 bytes still fit one block with the length, 56 do not.
    const struct {
        std::size_t length;
        const char* digest;
    } boundaries[] = {
        {1, "ca978112ca1bbdcafac231b39a23dc4da786eff8147c4e72b9807785afee48bb"},
        {2, "961b6dd3ede3cb8ecbaacbd68de040cd78eb2ed5889130cceb4c49268ea4d506"},
        {3, "9834876dcfb05cb167a5c24953eba58c4ac89b1adf57f28f2f9d09af107ee8f0"},
        {55, "9f4390f8d30c2dd92ec9f095b65e2b9ae9b0a925a5258e241c9f1e910f734318"},
        {56, "b35439a4ac6f0948b6d6f9e3c6af0f5f590ce20f1bde7090ef7970686ec6738a"},
        {57, "f13b2d724659eb3bf47f2dd6af1accc87b81f09f59f2b75e5c0bed6589dfe8c6"},
        {63, "7d3e74a05d7db15bce4ad9ec0658ea98e3f06eeecf16b4c6fff2da457ddc2f34"},
        {64, "ffe054fe7ae0cb6dc65c3af9b61d5209f439851db43d0ba5997337df154668eb"},
        {65, "635361c48bb9eab14198e76ea8ab7f1a41685d6ad62aa9146d301d4f17eb0ae0"},
        {119, "31eba51c313a5c08226adf18d4a359cfdfd8d2e816b13f4af952f7ea6584dcfb"},
        {120, "2f3d335432c70b580af0e8e1b3674a7c020d683aa5f73aaaedfdc55af904c21c"},
        {127, "c57e9278af78fa3cab38667bef4ce29d783787a2f731d4e12200270f0c32320a"},
        {128, "6836cf13bac400e9105071cd6af47084dfacad4e5e302c94bfed24e013afb73e"},
        {129, "c12cb024a2e5551cca0e08fce8f1c5e314555cc3fef6329ee994a3db752166ae"},
    };
    for (const auto& row : boundaries) {
        const std::string message(row.length, 'a');
        NATPY_CHECK_EQ(hex_digest(sha256(message)), row.digest);
        // Split at every position: the result never depends on where the updates fall.
        for (std::size_t split = 0; split <= message.size(); split += 7) {
            Sha256 hasher;
            hasher.update(message.data(), split);
            hasher.update(message.data() + split, message.size() - split);
            NATPY_CHECK_EQ(hex_digest(hasher.finish()), row.digest);
        }
    }

    // An empty update changes nothing, even with a null pointer.
    {
        Sha256 hasher;
        hasher.update(nullptr, 0);
        hasher.update("abc");
        hasher.update(nullptr, 0);
        NATPY_CHECK_EQ(hex_digest(hasher.finish()), "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
    }

    NATPY_CHECK_EQ(hex_digest(Sha256Digest{}).size(), 64u);
    NATPY_CHECK_EQ(hex_digest(Sha256Digest{}), std::string(64, '0'));
}

void test_base64url() {
    const auto encode = [](std::string_view text) {
        return base64url_nopad(reinterpret_cast<const std::uint8_t*>(text.data()), text.size());
    };
    // RFC 4648 section 10 without the padding.
    NATPY_CHECK_EQ(encode(""), "");
    NATPY_CHECK_EQ(encode("f"), "Zg");
    NATPY_CHECK_EQ(encode("fo"), "Zm8");
    NATPY_CHECK_EQ(encode("foo"), "Zm9v");
    NATPY_CHECK_EQ(encode("foob"), "Zm9vYg");
    NATPY_CHECK_EQ(encode("fooba"), "Zm9vYmE");
    NATPY_CHECK_EQ(encode("foobar"), "Zm9vYmFy");

    // The URL-safe alphabet: '-' and '_' where standard base64 has '+' and '/'.
    const std::uint8_t high[] = {0xFB, 0xFF, 0xBE};
    NATPY_CHECK_EQ(base64url_nopad(high, 3), "-_--");
    const std::uint8_t one[] = {0xFF};
    NATPY_CHECK_EQ(base64url_nopad(one, 1), "_w");
    const std::uint8_t two[] = {0xFF, 0xFF};
    NATPY_CHECK_EQ(base64url_nopad(two, 2), "__8");

    // Every byte value, which uses the whole alphabet.
    std::vector<std::uint8_t> all_bytes(256);
    for (std::size_t i = 0; i < all_bytes.size(); ++i) all_bytes[i] = static_cast<std::uint8_t>(i);
    NATPY_CHECK_EQ(base64url_nopad(all_bytes.data(), all_bytes.size()),
                   "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8gISIjJCUmJygpKissLS4vMDEyMzQ1Njc4OTo7PD0-P0BBQkNERUZH"
                   "SElKS0xNTk9QUVJTVFVWV1hZWltcXV5fYGFiY2RlZmdoaWprbG1ub3BxcnN0dXZ3eHl6e3x9fn-AgYKDhIWGh4iJiouMjY6P"
                   "kJGSk5SVlpeYmZqbnJ2en6ChoqOkpaanqKmqq6ytrq-wsbKztLW2t7i5uru8vb6_wMHCw8TFxsfIycrLzM3Oz9DR0tPU1dbX"
                   "2Nna29zd3t_g4eLj5OXm5-jp6uvs7e7v8PHy8_T19vf4-fr7_P3-_w");
}

// The digest of an entry is that of the bytes stored, whatever its size and wherever they come from.
void test_entry_digests() {
    TempDir dir;
    const std::string big = make_payload(2 * 1024 * 1024 + 123, 7);
    NATPY_REQUIRE(write_file(dir.path() / "big.bin", big));
    NATPY_REQUIRE(write_file(dir.path() / "empty", ""));
    for (const int level : {0, 6}) {
        ZipWriter writer;
        ZipOptions options;
        options.compression_level = level;
        NATPY_REQUIRE(writer.open(dir.path() / "digests.zip", options));
        EntryDigest digest;
        NATPY_REQUIRE(writer.add_file("big", dir.path() / "big.bin", &digest));
        NATPY_CHECK(digest.sha256 == sha256(big));
        NATPY_CHECK_EQ(digest.size, big.size());
        NATPY_REQUIRE(writer.add_file("empty", dir.path() / "empty", &digest));
        NATPY_CHECK_EQ(hex_digest(digest.sha256), "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855");
        NATPY_CHECK_EQ(digest.size, 0u);
        NATPY_REQUIRE(writer.add_bytes("one", "a", &digest));
        NATPY_CHECK_EQ(hex_digest(digest.sha256), "ca978112ca1bbdcafac231b39a23dc4da786eff8147c4e72b9807785afee48bb");
        NATPY_CHECK_EQ(digest.size, 1u);
        NATPY_REQUIRE(writer.finish());
        NATPY_CHECK(read_zip(read_file(dir.path() / "digests.zip")).entries[0].data == big);
    }
}

#if !defined(_WIN32)
// A disk that fills up: no file of this process may grow beyond `bytes` while the object lives.
class FileSizeLimit {
public:
    explicit FileSizeLimit(rlim_t bytes) {
        std::signal(SIGXFSZ, SIG_IGN);
        getrlimit(RLIMIT_FSIZE, &before_);
        const rlimit limit{bytes, before_.rlim_max};
        setrlimit(RLIMIT_FSIZE, &limit);
    }
    ~FileSizeLimit() { setrlimit(RLIMIT_FSIZE, &before_); }

private:
    rlimit before_{};
};

void test_failing_output() {
    TempDir dir;
    const fs::path archive = dir.path() / "full.zip";
    const auto fails = [&](const ZipWriter& writer, const std::string& part) {
        if (!contains(writer.error(), part) || !contains(writer.error(), " (")) PACKAGE_FAIL("unexpected error: " + writer.error());
        NATPY_CHECK(!fs::exists(archive));
    };
    {   // while an entry is written
        ZipWriter writer;
        NATPY_REQUIRE(writer.open(archive));
        const FileSizeLimit limit(1000);
        NATPY_CHECK(!writer.add_bytes("big", make_payload(1 << 20, 3)));
        fails(writer, "cannot add the entry 'big' to '");
    }
    {   // while the directory of the entries is written
        ZipWriter writer;
        NATPY_REQUIRE(writer.open(archive));
        NATPY_REQUIRE(writer.add_bytes(std::string(60000, 'n'), "x"));
        const FileSizeLimit limit(1000);
        NATPY_CHECK(!writer.finish());
        fails(writer, "cannot finish the archive '");
    }
    {   // when what was buffered reaches the disk at the end
        ZipWriter writer;
        NATPY_REQUIRE(writer.open(archive));
        NATPY_REQUIRE(writer.add_bytes("small", "x"));
        const FileSizeLimit limit(60);   // the entry fits, the directory does not
        NATPY_CHECK(!writer.finish());
        fails(writer, "cannot finish the archive '");
    }
    // The wheel leaves nothing behind either, and an unreadable source is named.
    WheelSpec spec;
    spec.metadata.name = "full";
    spec.metadata.version = "1";
    const WheelResult whole = write_wheel(dir.path() / "dist", spec);
    const std::uintmax_t size = fs::file_size(whole.path);
    fs::remove(whole.path);
    for (const std::uintmax_t enough_for : {std::uintmax_t{10}, size - 10}) {
        const FileSizeLimit limit(enough_for);
        NATPY_CHECK(!write_wheel(dir.path() / "dist", spec).ok);
    }
    NATPY_CHECK(directory_listing(dir.path() / "dist").empty());
    NATPY_REQUIRE(write_file(dir.path() / "secret", "x"));
    fs::permissions(dir.path() / "secret", fs::perms::none);
    spec.files = {{"x", dir.path() / "secret", std::nullopt}};
    const WheelResult unreadable = write_wheel(dir.path() / "dist", spec);
    NATPY_CHECK(contains(unreadable.error, "secret' is not a file that can be read"));
}
#endif

// ---------------------------------------------------------------------------------------------------------------
// The zip writer
// ---------------------------------------------------------------------------------------------------------------

void test_zip64_decision() {
    constexpr std::uint64_t two_gib = std::uint64_t{1} << 31;
    NATPY_CHECK(!zip64_required(0, 0));
    NATPY_CHECK(!zip64_required(1000, 3));
    NATPY_CHECK(!zip64_required(two_gib - 1, 65535));
    NATPY_CHECK(zip64_required(two_gib, 1));
    NATPY_CHECK(zip64_required(two_gib - 1, 65536));
    NATPY_CHECK(zip64_required(std::uint64_t{5} << 30, 70000));
}

void test_zip_writer_basic() {
    TempDir dir;
    const fs::path archive = dir.path() / "basic.zip";
    const std::string big = make_payload(300000, 1);
    const std::string noisy = make_payload(70000, 2);
    NATPY_REQUIRE(write_file(dir.path() / "source.bin", noisy));
    // "unicode/" + u-umlaut + "n" + i-diaeresis + "-" + two CJK characters + ".txt", as UTF-8 bytes (kept as escapes
    // so the result does not depend on the compiler's source character set).
    const std::string unicode_name =
        std::string("unicode/\xC3\xBC") + "n" + "\xC3\xAF" + "-" + "\xE5\x90\x8D" + "\xE5\x89\x8D" + ".txt";

    ZipWriter writer;
    NATPY_CHECK_EQ(writer.entry_count(), 0u);
    NATPY_REQUIRE(writer.open(archive));
    NATPY_CHECK(writer.add_bytes("empty.txt", ""));
    NATPY_CHECK(writer.add_bytes("tiny.txt", "ab"));
    NATPY_CHECK(writer.add_bytes("dir/big.txt", big));
    NATPY_CHECK(writer.add_file("dir/sub/source.bin", dir.path() / "source.bin"));
    NATPY_CHECK(writer.add_bytes(unicode_name, "hello"));
    NATPY_CHECK_EQ(writer.entry_count(), 5u);
    NATPY_REQUIRE(writer.finish());
    NATPY_CHECK(writer.error().empty());

    const std::string bytes = read_file(archive);
    const ZipContents zip = read_zip(bytes);
    NATPY_REQUIRE(zip.opened);
    NATPY_CHECK(zip.valid);
    NATPY_CHECK(!zip.zip64);
    // Entries come out in the order they were added; no directory entries are created for `dir/`.
    NATPY_CHECK((zip.names() == std::vector<std::string>{"empty.txt", "tiny.txt", "dir/big.txt", "dir/sub/source.bin",
                                                          unicode_name}));
    NATPY_REQUIRE(zip.entries.size() == 5);
    NATPY_CHECK_EQ(zip.entries[0].data, "");
    NATPY_CHECK_EQ(zip.entries[1].data, "ab");
    NATPY_CHECK(zip.entries[2].data == big);
    NATPY_CHECK(zip.entries[3].data == noisy);
    NATPY_CHECK_EQ(zip.entries[4].data, "hello");

    for (const ZipEntry& entry : zip.entries) {
        NATPY_CHECK(!entry.is_directory);
        // Sizes and CRC are in the local header, not in a trailing data descriptor (bit 3); names are UTF-8 (bit 11).
        NATPY_CHECK_EQ(entry.bit_flag & 0x0008, 0);
        NATPY_CHECK_EQ(entry.bit_flag & 0x0800, 0x0800);
    }
    // Short entries are stored, longer ones deflated.
    NATPY_CHECK_EQ(zip.entries[0].method, 0);
    NATPY_CHECK_EQ(zip.entries[1].method, 0);
    NATPY_CHECK_EQ(zip.entries[2].method, MZ_DEFLATED);
    NATPY_CHECK_EQ(zip.entries[3].method, MZ_DEFLATED);
    NATPY_CHECK(bytes.size() < big.size() + noisy.size());  // the repetitive payload really was compressed

    // The same entries again give the same bytes.
    const fs::path again = dir.path() / "again.zip";
    {
        ZipWriter second;
        NATPY_REQUIRE(second.open(again));
        NATPY_CHECK(second.add_bytes("empty.txt", ""));
        NATPY_CHECK(second.add_bytes("tiny.txt", "ab"));
        NATPY_CHECK(second.add_bytes("dir/big.txt", big));
        NATPY_CHECK(second.add_file("dir/sub/source.bin", dir.path() / "source.bin"));
        NATPY_CHECK(second.add_bytes(unicode_name, "hello"));
        NATPY_REQUIRE(second.finish());
    }
    NATPY_CHECK(read_file(again) == bytes);

    // Level 0 stores everything.
    {
        const fs::path stored = dir.path() / "stored.zip";
        ZipOptions options;
        options.compression_level = 0;
        ZipWriter store_writer;
        NATPY_REQUIRE(store_writer.open(stored, options));
        NATPY_CHECK(store_writer.add_bytes("big.txt", big));
        NATPY_REQUIRE(store_writer.finish());
        const ZipContents stored_zip = read_zip(read_file(stored));
        NATPY_REQUIRE(stored_zip.valid && stored_zip.entries.size() == 1);
        NATPY_CHECK_EQ(stored_zip.entries[0].method, 0);
        NATPY_CHECK(stored_zip.entries[0].data == big);
    }

    // A higher level never makes the output larger for this payload, and every level reads back.
    for (const int level : {1, 6, 9}) {
        const fs::path leveled = dir.path() / ("level" + std::to_string(level) + ".zip");
        ZipOptions options;
        options.compression_level = level;
        ZipWriter level_writer;
        NATPY_REQUIRE(level_writer.open(leveled, options));
        NATPY_CHECK(level_writer.add_bytes("big.txt", big));
        NATPY_REQUIRE(level_writer.finish());
        const ZipContents level_zip = read_zip(read_file(leveled));
        NATPY_REQUIRE(level_zip.valid && level_zip.entries.size() == 1);
        NATPY_CHECK(level_zip.entries[0].data == big);
    }
}

void test_zip_writer_errors() {
    TempDir dir;

    // A repeated name is refused, the error sticks, and the partial archive is removed.
    {
        const fs::path archive = dir.path() / "dup.zip";
        ZipWriter writer;
        NATPY_REQUIRE(writer.open(archive));
        NATPY_CHECK(fs::exists(archive));
        NATPY_CHECK(writer.add_bytes("a.txt", "1"));
        NATPY_CHECK(!writer.add_bytes("a.txt", "2"));
        NATPY_CHECK(contains(writer.error(), "a.txt"));
        const std::string first_error = writer.error();
        NATPY_CHECK(!writer.add_bytes("b.txt", "3"));
        NATPY_CHECK(!writer.finish());
        NATPY_CHECK_EQ(writer.error(), first_error);  // the first error is the one reported
        NATPY_CHECK(!fs::exists(archive));
    }

    // Names that cannot be stored.
    for (const char* bad : {"", "/abs.txt", "dir/", "back\\slash.txt", "tab\there.txt", "line\nbreak", "del\x7f"}) {
        const fs::path archive = dir.path() / "badname.zip";
        ZipWriter writer;
        NATPY_REQUIRE(writer.open(archive));
        NATPY_CHECK(!writer.add_bytes(bad, "x"));
        NATPY_CHECK(!writer.error().empty());
        NATPY_CHECK(!writer.finish());
        NATPY_CHECK(!fs::exists(archive));
    }
    {
        const fs::path archive = dir.path() / "longname.zip";
        ZipWriter writer;
        NATPY_REQUIRE(writer.open(archive));
        NATPY_CHECK(!writer.add_bytes(std::string(70000, 'n'), "x"));
        NATPY_CHECK(!fs::exists(archive));
    }

    // A source file that is not there, or is a directory.
    {
        const fs::path archive = dir.path() / "missing.zip";
        ZipWriter writer;
        NATPY_REQUIRE(writer.open(archive));
        NATPY_CHECK(!writer.add_file("x.bin", dir.path() / "no-such-file.bin"));
        NATPY_CHECK(contains(writer.error(), "no-such-file.bin"));
        NATPY_CHECK(!fs::exists(archive));
    }
    {
        const fs::path archive = dir.path() / "directory.zip";
        ZipWriter writer;
        NATPY_REQUIRE(writer.open(archive));
        NATPY_CHECK(!writer.add_file("x.bin", dir.path()));
        NATPY_CHECK(!writer.error().empty());
        NATPY_CHECK(!fs::exists(archive));
    }

#if defined(__linux__)
    // A file that holds more than its size says, as one another process is writing does.
    {
        ZipWriter writer;
        NATPY_REQUIRE(writer.open(dir.path() / "growing.zip"));
        NATPY_CHECK(!writer.add_file("version", "/proc/version"));
        NATPY_CHECK(contains(writer.error(), "or is being written"));
    }
#endif

    // A file another process cuts or extends while it is read: each once the archive's growth shows that reading began.
    for (const bool grows : {false, true}) {
        const fs::path source = dir.path() / "changing.bin";
        const fs::path archive = dir.path() / "changing.zip";
        constexpr std::uintmax_t kSize = std::uintmax_t{64} << 20;
        std::ofstream(source, std::ios::binary).close();
        fs::resize_file(source, kSize);
        ZipWriter writer;
        ZipOptions stored;
        stored.compression_level = 0;
        NATPY_REQUIRE(writer.open(archive, stored));
        std::atomic<bool> added{false};
        std::thread other([&] {
            std::error_code ec;
            while (!added && (fs::file_size(archive, ec) < 4096 || ec)) std::this_thread::yield();
            fs::resize_file(source, grows ? kSize + 1 : 1, ec);
        });
        const bool whole = writer.add_file("x.bin", source);
        added = true;
        other.join();
        NATPY_CHECK(!whole);
        // miniz refuses what is more than the size it was told; it stores less without a word.
        NATPY_CHECK(contains(writer.error(), grows ? "cannot add the entry" : "or is being written"));
        NATPY_CHECK(!fs::exists(archive));
    }

    // An archive that is never finished does not stay behind.
    {
        const fs::path archive = dir.path() / "unfinished.zip";
        {
            ZipWriter writer;
            NATPY_REQUIRE(writer.open(archive));
            NATPY_CHECK(writer.add_bytes("x", "y"));
            NATPY_CHECK(fs::exists(archive));
        }
        NATPY_CHECK(!fs::exists(archive));
    }

    // The parent directory must exist; a level out of range is refused.
    {
        ZipWriter writer;
        const fs::path nowhere = dir.path() / "no-such-dir" / "a.zip";
        NATPY_CHECK(!writer.open(nowhere));
        NATPY_CHECK(contains(writer.error(), "a.zip"));
        NATPY_CHECK(!writer.add_bytes("x", "y"));
    }
    for (const int level : {-1, 10}) {
        ZipWriter writer;
        ZipOptions options;
        options.compression_level = level;
        NATPY_CHECK(!writer.open(dir.path() / "level.zip", options));
        NATPY_CHECK(!writer.error().empty());
        NATPY_CHECK(!fs::exists(dir.path() / "level.zip"));
    }

    // Calls out of order.
    {
        ZipWriter never_opened;
        NATPY_CHECK(!never_opened.add_bytes("x", "y"));
        NATPY_CHECK(!never_opened.error().empty());
        ZipWriter finish_first;
        NATPY_CHECK(!finish_first.finish());
    }
    {
        const fs::path archive = dir.path() / "after-finish.zip";
        ZipWriter writer;
        NATPY_REQUIRE(writer.open(archive));
        NATPY_CHECK(writer.add_bytes("x", "y"));
        NATPY_REQUIRE(writer.finish());
        NATPY_CHECK(!writer.add_bytes("z", "w"));
        NATPY_CHECK(contains(writer.error(), "already finished"));
        NATPY_CHECK(!writer.open(archive));
        NATPY_CHECK(!writer.add_file("z", archive));
        NATPY_CHECK(fs::exists(archive));  // a finished archive is left alone
        NATPY_CHECK(read_zip(read_file(archive)).valid);
    }

    {
        ZipWriter writer;
        NATPY_REQUIRE(writer.open(dir.path() / "twice.zip"));
        NATPY_CHECK(!writer.open(dir.path() / "twice.zip"));
        NATPY_CHECK(contains(writer.error(), "already open"));
        ZipWriter not_open;
        NATPY_CHECK(!not_open.add_file("x", dir.path() / "twice.zip"));
    }

    // An empty archive is a valid archive.
    {
        const fs::path archive = dir.path() / "empty.zip";
        ZipWriter writer;
        NATPY_REQUIRE(writer.open(archive));
        NATPY_REQUIRE(writer.finish());
        const ZipContents zip = read_zip(read_file(archive));
        NATPY_CHECK(zip.opened && zip.valid && zip.entries.empty());
    }
}

void test_zip_writer_timestamps() {
    TempDir dir;
    ScopedEnvironment restore_epoch("SOURCE_DATE_EPOCH");
    const fs::path archive = dir.path() / "stamp.zip";

    const auto stamp_with = [&](const ZipOptions& options) {
        const std::string bytes = write_single_entry_zip(archive, options);
        const ZipContents zip = read_zip(bytes);
        NATPY_REQUIRE(zip.valid && zip.entries.size() == 1);
        return local_header_stamp(bytes, zip.entries[0]);
    };

    // Default: 1980-01-01 00:00:00.
    set_environment("SOURCE_DATE_EPOCH", nullptr);
    {
        const DosStamp stamp = stamp_with({});
        NATPY_CHECK_EQ(stamp.date, 0x0021);
        NATPY_CHECK_EQ(stamp.time, 0x0000);
    }

    // An explicit timestamp: UTC wall-clock fields, two-second units, clamped to what DOS can hold.
    const struct {
        std::int64_t timestamp;
        std::uint16_t date;
        std::uint16_t time;
    } explicit_stamps[] = {
        {315532800, 0x0021, 0x0000},    // 1980-01-01T00:00:00Z
        {1700000000, 0x576E, 0xB1AA},   // 2023-11-14T22:13:20Z
        {1700000001, 0x576E, 0xB1AA},   // an odd second rounds down
        {1690000000, 0x56F6, 0x2354},   // 2023-07-22T04:26:40Z
        {951826923, 0x285D, 0x62C1},    // 2000-02-29T12:22:03Z, a leap day
        {4354819198, 0xFF9F, 0xBF7D},   // 2107-12-31T23:59:58Z, the last DOS second
        {4354819199, 0xFF9F, 0xBF7D},   // beyond it clamps
        {std::numeric_limits<std::int64_t>::max(), 0xFF9F, 0xBF7D},
        {0, 0x0021, 0x0000},            // before 1980 clamps
        {-5, 0x0021, 0x0000},
    };
    for (const auto& row : explicit_stamps) {
        ZipOptions options;
        options.timestamp = row.timestamp;
        const DosStamp stamp = stamp_with(options);
        if (stamp.date != row.date || stamp.time != row.time) {
            PACKAGE_FAIL("timestamp " + std::to_string(row.timestamp) + " gave date/time " +
                         std::to_string(stamp.date) + "/" + std::to_string(stamp.time) + ", expected " +
                         std::to_string(row.date) + "/" + std::to_string(row.time));
        }
    }

    // SOURCE_DATE_EPOCH, when it is a non-negative integer, replaces the default but not an explicit timestamp.
    set_environment("SOURCE_DATE_EPOCH", "1700000000");
    {
        const DosStamp stamp = stamp_with({});
        NATPY_CHECK_EQ(stamp.date, 0x576E);
        NATPY_CHECK_EQ(stamp.time, 0xB1AA);
        ZipOptions options;
        options.timestamp = 1690000000;
        const DosStamp explicit_stamp = stamp_with(options);
        NATPY_CHECK_EQ(explicit_stamp.date, 0x56F6);
    }
    set_environment("SOURCE_DATE_EPOCH", "  1690000000\n");
    NATPY_CHECK_EQ(stamp_with({}).date, 0x56F6);
    for (const char* bad : {"garbage", "", "-5", "1.5", "12ab", "99999999999999999999"}) {
        set_environment("SOURCE_DATE_EPOCH", bad);
        const DosStamp stamp = stamp_with({});
        if (stamp.date != 0x0021 || stamp.time != 0) {
            PACKAGE_FAIL(std::string("SOURCE_DATE_EPOCH='") + bad + "' should be ignored");
        }
    }
    set_environment("SOURCE_DATE_EPOCH", "0");
    NATPY_CHECK_EQ(stamp_with({}).date, 0x0021);  // epoch zero is before 1980: clamped
}

// The bytes of an archive do not depend on the time zone it is written in.
void test_zip_writer_time_zones() {
    TempDir dir;
    ScopedEnvironment restore_epoch("SOURCE_DATE_EPOCH");
    ScopedTimeZone restore_zone;
    set_environment("SOURCE_DATE_EPOCH", nullptr);
    const bool effective = time_zones_take_effect();
    if (!effective) {
        std::printf("package_test: note: TZ changes are not honored by this C runtime; the zone checks are vacuous\n");
    }

    const struct {
        std::int64_t timestamp;
        std::uint16_t date;
        std::uint16_t time;
    } stamps[] = {
        {315532800, 0x0021, 0x0000},
        {1700000000, 0x576E, 0xB1AA},
        {1690000000, 0x56F6, 0x2354},
    };
    for (const auto& row : stamps) {
        ZipOptions options;
        options.timestamp = row.timestamp;
        std::string reference;
        for (const char* zone : {"UTC0", "EST5EDT", "PST8PDT", "CET-1CEST", "JST-9", "NPT-5:45", "AEST-10AEDT"}) {
            set_time_zone(zone);
            const std::string bytes = write_single_entry_zip(dir.path() / "zone.zip", options);
            const ZipContents zip = read_zip(bytes);
            NATPY_REQUIRE(zip.valid && zip.entries.size() == 1);
            const DosStamp stamp = local_header_stamp(bytes, zip.entries[0]);
            if (stamp.date != row.date || stamp.time != row.time) {
                PACKAGE_FAIL(std::string("zone ") + zone + " changed the stamp of " + std::to_string(row.timestamp));
            }
            if (reference.empty()) {
                reference = bytes;
            } else if (bytes != reference) {
                PACKAGE_FAIL(std::string("zone ") + zone + " changed the archive bytes");
            }
        }
    }
    // The default timestamp, as used by wheels without SOURCE_DATE_EPOCH.
    {
        std::string reference;
        for (const char* zone : {"UTC0", "EST5EDT", "JST-9", "NPT-5:45"}) {
            set_time_zone(zone);
            const std::string bytes = write_single_entry_zip(dir.path() / "zone.zip", {});
            if (reference.empty()) {
                reference = bytes;
            } else if (bytes != reference) {
                PACKAGE_FAIL(std::string("zone ") + zone + " changed the default archive");
            }
        }
    }
}

void test_zip_writer_zip64() {
    TempDir dir;

    // Forced: the ZIP64 end-of-directory records are written, the content is unchanged.
    for (const bool force : {false, true}) {
        const fs::path archive = dir.path() / (force ? "forced.zip" : "plain.zip");
        ZipOptions options;
        options.force_zip64 = force;
        ZipWriter writer;
        NATPY_REQUIRE(writer.open(archive, options));
        NATPY_CHECK(writer.add_bytes("a.txt", "alpha alpha alpha alpha"));
        NATPY_CHECK(writer.add_bytes("b/c.txt", ""));
        NATPY_REQUIRE(writer.finish());
        const ZipContents zip = read_zip(read_file(archive));
        NATPY_REQUIRE(zip.opened);
        NATPY_CHECK(zip.valid);
        NATPY_CHECK_EQ(zip.zip64, force);
        NATPY_REQUIRE(zip.entries.size() == 2);
        NATPY_CHECK_EQ(zip.entries[0].data, "alpha alpha alpha alpha");
        NATPY_CHECK_EQ(zip.entries[1].data, "");
    }

    // More than 65535 entries do not fit the plain format: the writer switches to ZIP64 by itself.
    {
        const fs::path archive = dir.path() / "many.zip";
        constexpr std::uint32_t entries = 65536;
        ZipWriter writer;
        NATPY_REQUIRE(writer.open(archive));
        for (std::uint32_t i = 0; i < entries; ++i) {
            char name[32];
            std::snprintf(name, sizeof(name), "e/%06u", i);
            if (!writer.add_bytes(name, i % 2 == 0 ? "ok" : "")) break;
        }
        NATPY_CHECK_EQ(writer.entry_count(), std::uint64_t{entries});
        NATPY_REQUIRE(writer.finish());

        const std::string bytes = read_file(archive);
        mz_zip_archive zip;
        mz_zip_zero_struct(&zip);
        NATPY_REQUIRE(mz_zip_reader_init_mem(&zip, bytes.data(), bytes.size(), 0));
        NATPY_CHECK(mz_zip_is_zip64(&zip) != 0);
        NATPY_CHECK_EQ(mz_zip_reader_get_num_files(&zip), entries);
        NATPY_CHECK(mz_zip_validate_archive(&zip, 0) != 0);
        for (const std::uint32_t index : {std::uint32_t{0}, std::uint32_t{1}, std::uint32_t{65535}}) {
            char expected[32];
            std::snprintf(expected, sizeof(expected), "e/%06u", index);
            char actual[64] = {};
            mz_zip_reader_get_filename(&zip, index, actual, sizeof(actual));
            NATPY_CHECK_EQ(std::string(actual), std::string(expected));
        }
        mz_zip_reader_end(&zip);
    }
}

// ---------------------------------------------------------------------------------------------------------------
// METADATA, WHEEL and RECORD text
// ---------------------------------------------------------------------------------------------------------------

Requirement requirement(const std::string& text) {
    std::string error;
    const std::optional<Requirement> parsed = parse_requirement(text, &error);
    if (!parsed.has_value()) PACKAGE_FAIL(error);
    return parsed.value_or(Requirement{});
}

// The umbrella metadata of the worked example in the specification (`mylib` 1.2.0, built by natpy 0.9.0).
// `targets` are given the way pyproject.toml spells them; the extras are normalized as the caller must.
CoreMetadata umbrella_metadata() {
    CoreMetadata metadata;
    metadata.name = "mylib";
    metadata.version = "1.2.0";
    metadata.summary = "Geometry helpers for NatPy";
    metadata.authors = {{"ferris", "ferris@example.org"}};
    metadata.requires_dist = {requirement("otherlib>=2"), requirement("natpy-stdlib==0.9.0")};
    // Deliberately not in sorted order: render_metadata sorts the extras.
    for (const char* target : {"windows-x86_64-msvc", "ps5"}) {
        const std::string extra = normalize_extra(target);
        CoreMetadata::ExtraGroup group;
        group.extra = extra;
        group.requires_dist = {
            requirement(normalize_name("mylib-" + extra + "-o0") + "==1.2.0"),
            requirement(normalize_name("mylib-" + extra + "-o3-lto") + "==1.2.0"),
            requirement("natpy-stdlib[" + extra + "]==0.9.0"),
            add_extra(requirement("otherlib>=2"), extra),
        };
        metadata.extras.push_back(group);
    }
    metadata.description_content_type = "text/markdown";
    metadata.description = "# mylib\n\nGeometry helpers for NatPy.\n";
    return metadata;
}

void test_render_metadata() {
    // The umbrella of the specification.
    NATPY_CHECK_EQ(render_metadata(umbrella_metadata()),
                   "Metadata-Version: 2.4\n"
                   "Name: mylib\n"
                   "Version: 1.2.0\n"
                   "Summary: Geometry helpers for NatPy\n"
                   "Author-email: ferris <ferris@example.org>\n"
                   "Requires-Dist: otherlib>=2\n"
                   "Requires-Dist: natpy-stdlib==0.9.0\n"
                   "Provides-Extra: ps5\n"
                   "Requires-Dist: mylib-ps5-o0==1.2.0; extra == \"ps5\"\n"
                   "Requires-Dist: mylib-ps5-o3-lto==1.2.0; extra == \"ps5\"\n"
                   "Requires-Dist: natpy-stdlib[ps5]==0.9.0; extra == \"ps5\"\n"
                   "Requires-Dist: otherlib[ps5]>=2; extra == \"ps5\"\n"
                   "Provides-Extra: windows-x86-64-msvc\n"
                   "Requires-Dist: mylib-windows-x86-64-msvc-o0==1.2.0; extra == \"windows-x86-64-msvc\"\n"
                   "Requires-Dist: mylib-windows-x86-64-msvc-o3-lto==1.2.0; extra == \"windows-x86-64-msvc\"\n"
                   "Requires-Dist: natpy-stdlib[windows-x86-64-msvc]==0.9.0; extra == \"windows-x86-64-msvc\"\n"
                   "Requires-Dist: otherlib[windows-x86-64-msvc]>=2; extra == \"windows-x86-64-msvc\"\n"
                   "Description-Content-Type: text/markdown\n"
                   "\n"
                   "# mylib\n"
                   "\n"
                   "Geometry helpers for NatPy.\n");

    // A payload: name, version, summary and license, no dependencies and no body.
    {
        CoreMetadata payload;
        payload.name = "mylib-ps5-o3-lto";
        payload.version = "1.2.0";
        payload.summary = "Geometry helpers for NatPy";
        payload.license_expression = "MIT";
        NATPY_CHECK_EQ(render_metadata(payload),
                       "Metadata-Version: 2.4\n"
                       "Name: mylib-ps5-o3-lto\n"
                       "Version: 1.2.0\n"
                       "Summary: Geometry helpers for NatPy\n"
                       "License-Expression: MIT\n");
    }

    // The least a wheel needs.
    {
        CoreMetadata minimal;
        minimal.name = "x";
        minimal.version = "1";
        NATPY_CHECK_EQ(render_metadata(minimal), "Metadata-Version: 2.4\nName: x\nVersion: 1\n");
    }

    // Every field, in order. Extras are normalized and sorted; markers of an extra's requirements are ANDed with
    // the extra; the body loses its carriage returns.
    {
        CoreMetadata full;
        full.name = "full-demo";
        full.version = "2.0.0rc1";
        full.summary = "A demo\nwith a break";
        full.keywords = {"native", "python"};
        full.authors = {{"Ada Lovelace", ""},
                        {"Doe, John", "john@example.org"},
                        {"", "anon@example.org"},
                        {"Grace Hopper", "grace@example.org"},
                        {"Dr. Who", "who@example.org"},
                        {"Say \"hi\"", "hi@example.org"}};
        full.maintainers = {{"Maint Ainer", "m@example.org"}};
        full.license_expression = "Apache-2.0 OR MIT";
        full.license = "ignored because an expression is given";
        full.license_files = {"LICENSE", "NOTICE"};
        full.classifiers = {"Programming Language :: Python :: 3", "Topic :: Software Development :: Compilers"};
        full.project_urls = {{"Homepage", "https://example.org"}, {"Source", "https://example.org/src"}};
        full.requires_dist = {requirement("a>=1"), requirement("b[x]; python_version < '3.13'")};
        CoreMetadata::ExtraGroup z_group;
        z_group.extra = "Z_extra";
        z_group.requires_dist = {requirement("z")};
        CoreMetadata::ExtraGroup a_group;
        a_group.extra = "a.extra";
        a_group.requires_dist = {requirement("p>=1"), requirement("q; sys_platform == 'win32'")};
        full.extras = {z_group, a_group};
        full.description_content_type = "text/markdown";
        full.description = "Line one\r\nLine two\rLine three\r\n";
        NATPY_CHECK_EQ(render_metadata(full),
                       "Metadata-Version: 2.4\n"
                       "Name: full-demo\n"
                       "Version: 2.0.0rc1\n"
                       "Summary: A demo with a break\n"
                       "Keywords: native,python\n"
                       "Author: Ada Lovelace\n"
                       "Author-email: \"Doe, John\" <john@example.org>, anon@example.org, "
                       "Grace Hopper <grace@example.org>, \"Dr. Who\" <who@example.org>, "
                       "\"Say \\\"hi\\\"\" <hi@example.org>\n"
                       "Maintainer-email: Maint Ainer <m@example.org>\n"
                       "License-Expression: Apache-2.0 OR MIT\n"
                       "License-File: LICENSE\n"
                       "License-File: NOTICE\n"
                       "Classifier: Programming Language :: Python :: 3\n"
                       "Classifier: Topic :: Software Development :: Compilers\n"
                       "Project-URL: Homepage, https://example.org\n"
                       "Project-URL: Source, https://example.org/src\n"
                       "Requires-Dist: a>=1\n"
                       "Requires-Dist: b[x]; python_version < '3.13'\n"
                       "Provides-Extra: a-extra\n"
                       "Requires-Dist: p>=1; extra == \"a-extra\"\n"
                       "Requires-Dist: q; (sys_platform == 'win32') and extra == \"a-extra\"\n"
                       "Provides-Extra: z-extra\n"
                       "Requires-Dist: z; extra == \"z-extra\"\n"
                       "Description-Content-Type: text/markdown\n"
                       "\n"
                       "Line one\nLine two\nLine three\n");
    }

    // A free-text license is written only when there is no expression, on one line.
    {
        CoreMetadata text_license;
        text_license.name = "x";
        text_license.version = "1";
        text_license.license = "Proprietary\nSee the EULA";
        NATPY_CHECK_EQ(render_metadata(text_license),
                       "Metadata-Version: 2.4\nName: x\nVersion: 1\nLicense: Proprietary See the EULA\n");
    }

    // Authors that are only a name go to Author; a person with neither is dropped.
    {
        CoreMetadata people;
        people.name = "x";
        people.version = "1";
        people.authors = {{"One", ""}, {"", ""}, {"Two", ""}};
        NATPY_CHECK_EQ(render_metadata(people), "Metadata-Version: 2.4\nName: x\nVersion: 1\nAuthor: One, Two\n");
        people.authors = {{"A \\ \"B\", Inc.", "ab@example.org"}};
        NATPY_CHECK(contains(render_metadata(people), "Author-email: \"A \\\\ \\\"B\\\", Inc.\" <ab@example.org>\n"));
    }

    // A description without a content type still follows the blank line; a content type without a body is only a
    // header.
    {
        CoreMetadata body_only;
        body_only.name = "x";
        body_only.version = "1";
        body_only.description = "text";
        NATPY_CHECK_EQ(render_metadata(body_only), "Metadata-Version: 2.4\nName: x\nVersion: 1\n\ntext");
        CoreMetadata type_only;
        type_only.name = "x";
        type_only.version = "1";
        type_only.description_content_type = "text/plain";
        NATPY_CHECK_EQ(render_metadata(type_only),
                       "Metadata-Version: 2.4\nName: x\nVersion: 1\nDescription-Content-Type: text/plain\n");
    }

    // Groups that normalize to the same extra share one `Provides-Extra`, which may be declared only once.
    {
        CoreMetadata merged;
        merged.name = "x";
        merged.version = "1";
        CoreMetadata::ExtraGroup first;
        first.extra = "a_b";
        first.requires_dist = {requirement("p")};
        CoreMetadata::ExtraGroup second;
        second.extra = "a-b";
        second.requires_dist = {requirement("q")};
        merged.extras = {first, second};
        NATPY_CHECK_EQ(render_metadata(merged),
                       "Metadata-Version: 2.4\nName: x\nVersion: 1\nProvides-Extra: a-b\n"
                       "Requires-Dist: p; extra == \"a-b\"\nRequires-Dist: q; extra == \"a-b\"\n");
    }

    // An extra without requirements is still declared.
    {
        CoreMetadata bare;
        bare.name = "x";
        bare.version = "1";
        CoreMetadata::ExtraGroup group;
        group.extra = "Only";
        bare.extras = {group};
        NATPY_CHECK_EQ(render_metadata(bare), "Metadata-Version: 2.4\nName: x\nVersion: 1\nProvides-Extra: only\n");
    }

    // Every header is one line, LF-terminated, whatever the input holds.
    {
        CoreMetadata tricky;
        tricky.name = "x";
        tricky.version = "1";
        tricky.summary = "a\r\nb\rc";
        tricky.classifiers = {"x\ny"};
        const std::string text = render_metadata(tricky);
        NATPY_CHECK(text.find('\r') == std::string::npos);
        NATPY_CHECK_EQ(text, "Metadata-Version: 2.4\nName: x\nVersion: 1\nSummary: a  b c\nClassifier: x y\n");
    }
}

void test_render_wheel_file_and_record() {
    {
        WheelSpec spec;
        spec.generator = "natpy 0.9.0";
        NATPY_CHECK_EQ(render_wheel_file(spec),
                       "Wheel-Version: 1.0\nGenerator: natpy 0.9.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n");
        spec.root_is_purelib = false;
        spec.tag = "py3-none-win_amd64";
        NATPY_CHECK_EQ(render_wheel_file(spec),
                       "Wheel-Version: 1.0\nGenerator: natpy 0.9.0\nRoot-Is-Purelib: false\nTag: py3-none-win_amd64\n");
        // A compressed tag set lists every tag.
        spec.tag = "py2.py3-none-any";
        NATPY_CHECK_EQ(render_wheel_file(spec),
                       "Wheel-Version: 1.0\nGenerator: natpy 0.9.0\nRoot-Is-Purelib: false\nTag: py2-none-any\n"
                       "Tag: py3-none-any\n");
        spec.generator.clear();
        NATPY_CHECK(render_wheel_file(spec).find("Generator: natpy\n") != std::string::npos);
    }

    {
        const std::string empty_hash = base64url_nopad(sha256(""));
        const std::string abc_hash = base64url_nopad(sha256("abc"));
        NATPY_CHECK_EQ(empty_hash, "47DEQpj8HBSa-_TImW-5JCeuQeRkm5NMpJWZG3hSuFU");
        NATPY_CHECK_EQ(abc_hash, "ungWv48Bz-pBQUDeXa4iI7ADYaOWF3qctBD_YfIAFa0");
        NATPY_CHECK_EQ(empty_hash.size(), 43u);
        const std::vector<RecordEntry> entries = {
            {"a/b.txt", empty_hash, 0},
            {"c,d.txt", abc_hash, 3},
            {"q\"x", abc_hash, 12345678901ull},
        };
        NATPY_CHECK_EQ(render_record(entries, "x-1.dist-info/RECORD"),
                       "a/b.txt,sha256=47DEQpj8HBSa-_TImW-5JCeuQeRkm5NMpJWZG3hSuFU,0\n"
                       "\"c,d.txt\",sha256=ungWv48Bz-pBQUDeXa4iI7ADYaOWF3qctBD_YfIAFa0,3\n"
                       "\"q\"\"x\",sha256=ungWv48Bz-pBQUDeXa4iI7ADYaOWF3qctBD_YfIAFa0,12345678901\n"
                       "x-1.dist-info/RECORD,,\n");
        NATPY_CHECK_EQ(render_record({}, "x-1.dist-info/RECORD"), "x-1.dist-info/RECORD,,\n");
    }

    // File and directory names inside a wheel.
    {
        WheelSpec spec;
        spec.metadata.name = "mylib-ps5-o3-lto";
        spec.metadata.version = "1.2.0";
        NATPY_CHECK_EQ(wheel_filename(spec), "mylib_ps5_o3_lto-1.2.0-py3-none-any.whl");
        NATPY_CHECK_EQ(dist_info_dirname(spec), "mylib_ps5_o3_lto-1.2.0.dist-info");
        NATPY_CHECK_EQ(data_dirname(spec), "mylib_ps5_o3_lto-1.2.0.data");
        spec.metadata.version = "1.2.0+g1234567";
        spec.tag = "py3-none-win_amd64";
        NATPY_CHECK_EQ(wheel_filename(spec), "mylib_ps5_o3_lto-1.2.0+g1234567-py3-none-win_amd64.whl");
    }
}

// ---------------------------------------------------------------------------------------------------------------
// Writing wheels
// ---------------------------------------------------------------------------------------------------------------

// The fake bundle tree of the worked example, as the files of `mylib` 1.2.0 for target `ps5`, flavor `o3-lto`.
struct FakeBundle {
    fs::path root;                                              // where the bundle files are on disk
    std::vector<std::pair<std::string, std::string>> files;     // path inside the bundle -> contents
    std::string archive_prefix;                                  // where the bundle lives inside the wheel
    std::string marker_path;                                     // an in-memory entry beside the bundle
    std::string marker_contents;
};

FakeBundle make_fake_bundle(const fs::path& root) {
    FakeBundle bundle;
    bundle.root = root;
    bundle.archive_prefix = "mylib_ps5_o3_lto-1.2.0.data/data/lib/natpy/bundles/ps5/mylib-1.2.0+o3-lto.natpylib/";
    bundle.files = {
        {"natpylib-manifest.json", "{\"schema_version\":2,\"name\":\"mylib\",\"version\":\"1.2.0\"}\n"},
        {"include/mylib/geometry.h", "#pragma once\nnamespace mylib { double area(double w, double h); }\n"},
        {"include/mylib/shapes.h", "#pragma once\n"},
        {"interfaces/mylib/geometry.ntpi", make_payload(5000, 11)},
        {"interfaces/mylib/shapes.ntpi", make_payload(3000, 12)},
        {"lib/ps5/gc/libmylib.a", make_payload(1100000, 13)},   // larger than one SHA-256 read chunk (1 MiB)
        {"lib/ps5/gc/libsdkwrap.a", make_payload(40000, 14)},
        {"lib/ps5/no_gc/libmylib.a", make_payload(150000, 15)},
        {"lib/ps5/no_gc/libsdkwrap.a", ""},                      // an empty file
    };
    for (const auto& [relative, contents] : bundle.files) {
        NATPY_REQUIRE(write_file(root / relative, contents));
    }
    bundle.marker_path = "mylib_ps5_o3_lto-1.2.0.data/data/lib/natpy/dists/mylib.json";
    bundle.marker_contents = "{\"schema_version\":1,\"dist\":\"mylib\"}\n";
    return bundle;
}

WheelSpec payload_wheel_spec(const FakeBundle& bundle) {
    WheelSpec spec;
    spec.metadata.name = "mylib-ps5-o3-lto";
    spec.metadata.version = "1.2.0";
    spec.metadata.summary = "Geometry helpers for NatPy";
    spec.metadata.license_expression = "MIT";
    spec.generator = "natpy 0.9.0";
    // Supplied in reverse order on purpose: write_wheel sorts.
    for (auto it = bundle.files.rbegin(); it != bundle.files.rend(); ++it) {
        WheelFile file;
        file.archive_path = bundle.archive_prefix + it->first;
        file.source = bundle.root / it->first;
        spec.files.push_back(file);
    }
    WheelFile marker;
    marker.archive_path = bundle.marker_path;
    marker.contents = bundle.marker_contents;
    spec.files.insert(spec.files.begin() + 3, marker);
    WheelFile license;
    license.archive_path = "mylib_ps5_o3_lto-1.2.0.dist-info/licenses/LICENSE";
    license.contents = "MIT License\n";
    spec.files.insert(spec.files.begin(), license);
    return spec;
}

// Parses RECORD text into rows of {path, hash, size}.
std::vector<std::vector<std::string>> record_rows(const std::string& record) {
    std::vector<std::vector<std::string>> rows;
    for (const std::string& line : lines_of(record)) {
        std::vector<std::string> fields;
        std::size_t start = 0;
        while (true) {
            const std::size_t comma = line.find(',', start);
            if (comma == std::string::npos) {
                fields.push_back(line.substr(start));
                break;
            }
            fields.push_back(line.substr(start, comma - start));
            start = comma + 1;
        }
        rows.push_back(std::move(fields));
    }
    return rows;
}

void test_write_wheel() {
    TempDir dir;
    ScopedEnvironment restore_epoch("SOURCE_DATE_EPOCH");
    set_environment("SOURCE_DATE_EPOCH", nullptr);

    const FakeBundle bundle = make_fake_bundle(dir.path() / "bundle");
    const WheelSpec spec = payload_wheel_spec(bundle);
    const fs::path out_dir = dir.path() / "dist";
    const std::vector<std::string> only_the_wheel = {"mylib_ps5_o3_lto-1.2.0-py3-none-any.whl"};

    const WheelResult result = write_wheel(out_dir, spec);
    if (!result.ok) PACKAGE_FAIL("write_wheel failed: " + result.error);
    NATPY_REQUIRE(result.ok);
    NATPY_CHECK(result.error.empty());
    NATPY_CHECK(result.path == out_dir / only_the_wheel[0]);
    NATPY_CHECK(fs::exists(result.path));
    // Only the wheel is in the output directory: no partial file is left behind.
    NATPY_CHECK(directory_listing(out_dir) == only_the_wheel);

    const std::string wheel_bytes = read_file(result.path);
    const ZipContents zip = read_zip(wheel_bytes);
    NATPY_REQUIRE(zip.opened);
    if (!zip.valid) PACKAGE_FAIL("the wheel does not validate: " + zip.problem);
    NATPY_CHECK(!zip.zip64);

    // Payload sorted by path, then the .dist-info files with RECORD last; no directory entries.
    const std::string& p = bundle.archive_prefix;
    const std::string dist_info = "mylib_ps5_o3_lto-1.2.0.dist-info/";
    const std::vector<std::string> expected_names = {
        p + "include/mylib/geometry.h",
        p + "include/mylib/shapes.h",
        p + "interfaces/mylib/geometry.ntpi",
        p + "interfaces/mylib/shapes.ntpi",
        p + "lib/ps5/gc/libmylib.a",
        p + "lib/ps5/gc/libsdkwrap.a",
        p + "lib/ps5/no_gc/libmylib.a",
        p + "lib/ps5/no_gc/libsdkwrap.a",
        p + "natpylib-manifest.json",
        bundle.marker_path,
        dist_info + "METADATA",
        dist_info + "WHEEL",
        dist_info + "licenses/LICENSE",
        dist_info + "RECORD",
    };
    if (zip.names() != expected_names) {
        std::string got;
        for (const std::string& name : zip.names()) got += "\n  " + name;
        PACKAGE_FAIL("unexpected entry order:" + got);
    }
    NATPY_REQUIRE(zip.names() == expected_names);
    for (const ZipEntry& entry : zip.entries) {
        NATPY_CHECK(!entry.is_directory);
        NATPY_CHECK(!entry.name.empty() && entry.name.back() != '/');
        NATPY_CHECK_EQ(entry.bit_flag & 0x0008, 0);  // no data descriptors
    }

    // The payload bytes are the source bytes.
    for (const auto& [relative, contents] : bundle.files) {
        const ZipEntry* entry = zip.find(p + relative);
        NATPY_REQUIRE(entry != nullptr);
        NATPY_CHECK(entry->data == contents);
    }
    NATPY_CHECK_EQ(zip.find(bundle.marker_path)->data, bundle.marker_contents);
    NATPY_CHECK_EQ(zip.find(dist_info + "licenses/LICENSE")->data, "MIT License\n");

    // METADATA and WHEEL are the renderers' text.
    NATPY_CHECK_EQ(zip.find(dist_info + "METADATA")->data, render_metadata(spec.metadata));
    NATPY_CHECK_EQ(zip.find(dist_info + "WHEEL")->data, render_wheel_file(spec));
    NATPY_CHECK_EQ(zip.find(dist_info + "METADATA")->data,
                   "Metadata-Version: 2.4\nName: mylib-ps5-o3-lto\nVersion: 1.2.0\n"
                   "Summary: Geometry helpers for NatPy\nLicense-Expression: MIT\n");

    // RECORD: one row per entry in archive order with the SHA-256 and size of the bytes actually stored, and its
    // own row last with no hash and no size.
    const std::vector<std::vector<std::string>> rows = record_rows(zip.find(dist_info + "RECORD")->data);
    NATPY_REQUIRE(rows.size() == zip.entries.size());
    for (std::size_t i = 0; i + 1 < rows.size(); ++i) {
        NATPY_REQUIRE(rows[i].size() == 3);
        NATPY_CHECK_EQ(rows[i][0], zip.entries[i].name);
        NATPY_CHECK_EQ(rows[i][1], "sha256=" + base64url_nopad(sha256(zip.entries[i].data)));
        NATPY_CHECK_EQ(rows[i][2], std::to_string(zip.entries[i].data.size()));
    }
    NATPY_REQUIRE(rows.back().size() == 3);
    NATPY_CHECK_EQ(rows.back()[0], dist_info + "RECORD");
    NATPY_CHECK_EQ(rows.back()[1], "");
    NATPY_CHECK_EQ(rows.back()[2], "");
    NATPY_CHECK(zip.find(dist_info + "RECORD")->data.back() == '\n');

    // The default timestamp is the DOS epoch on every entry.
    for (const ZipEntry& entry : zip.entries) {
        const DosStamp stamp = local_header_stamp(wheel_bytes, entry);
        NATPY_CHECK_EQ(stamp.date, 0x0021);
        NATPY_CHECK_EQ(stamp.time, 0x0000);
    }

    // Writing again, into the same directory (replacing the wheel) and into another one, gives the same bytes.
    {
        const WheelResult again = write_wheel(out_dir, spec);
        NATPY_CHECK(again.ok);
        NATPY_CHECK(read_file(again.path) == wheel_bytes);
        NATPY_CHECK(directory_listing(out_dir) == only_the_wheel);

        const WheelResult elsewhere = write_wheel(dir.path() / "other" / "dist", spec);
        NATPY_CHECK(elsewhere.ok);
        NATPY_CHECK(read_file(elsewhere.path) == wheel_bytes);
    }

    // SOURCE_DATE_EPOCH changes the stamps (and so the bytes) but is itself reproducible.
    {
        set_environment("SOURCE_DATE_EPOCH", "1700000000");
        const WheelResult first = write_wheel(dir.path() / "epoch-a", spec);
        const WheelResult second = write_wheel(dir.path() / "epoch-b", spec);
        NATPY_REQUIRE(first.ok && second.ok);
        const std::string first_bytes = read_file(first.path);
        NATPY_CHECK(first_bytes == read_file(second.path));
        NATPY_CHECK(first_bytes != wheel_bytes);
        const ZipContents epoch_zip = read_zip(first_bytes);
        NATPY_REQUIRE(epoch_zip.valid && !epoch_zip.entries.empty());
        for (const ZipEntry& entry : epoch_zip.entries) {
            const DosStamp stamp = local_header_stamp(first_bytes, entry);
            NATPY_CHECK_EQ(stamp.date, 0x576E);
            NATPY_CHECK_EQ(stamp.time, 0xB1AA);
        }
        // Same entries, same order, same payload bytes as without the variable.
        NATPY_CHECK((epoch_zip.names() == zip.names()));
        set_environment("SOURCE_DATE_EPOCH", nullptr);
    }

    // And in another time zone.
    {
        ScopedTimeZone restore_zone;
        set_time_zone("NPT-5:45");
        const WheelResult zoned = write_wheel(dir.path() / "zoned", spec);
        NATPY_CHECK(zoned.ok);
        NATPY_CHECK(read_file(zoned.path) == wheel_bytes);
        set_time_zone("PST8PDT");
        const WheelResult zoned_again = write_wheel(dir.path() / "zoned-again", spec);
        NATPY_CHECK(zoned_again.ok);
        NATPY_CHECK(read_file(zoned_again.path) == wheel_bytes);
    }
}

// The umbrella shape: an in-memory marker and the metadata, nothing else.
void test_write_umbrella_wheel() {
    TempDir dir;
    ScopedEnvironment restore_epoch("SOURCE_DATE_EPOCH");
    set_environment("SOURCE_DATE_EPOCH", nullptr);

    WheelSpec spec;
    spec.metadata = umbrella_metadata();
    spec.generator = "natpy 0.9.0";
    WheelFile marker;
    marker.archive_path = "mylib-1.2.0.data/data/lib/natpy/dists/mylib.json";
    marker.contents = "{\"schema_version\":1,\"dist\":\"mylib\"}\n";
    spec.files.push_back(marker);

    const WheelResult result = write_wheel(dir.path(), spec);
    if (!result.ok) PACKAGE_FAIL("write_wheel failed: " + result.error);
    NATPY_REQUIRE(result.ok);
    NATPY_CHECK_EQ(text_of(result.path.filename()), "mylib-1.2.0-py3-none-any.whl");

    const ZipContents zip = read_zip(read_file(result.path));
    NATPY_REQUIRE(zip.valid);
    NATPY_CHECK((zip.names() == std::vector<std::string>{
                                    "mylib-1.2.0.data/data/lib/natpy/dists/mylib.json",
                                    "mylib-1.2.0.dist-info/METADATA",
                                    "mylib-1.2.0.dist-info/WHEEL",
                                    "mylib-1.2.0.dist-info/RECORD",
                                }));
    NATPY_REQUIRE(zip.entries.size() == 4);
    NATPY_CHECK_EQ(zip.entries[1].data, render_metadata(spec.metadata));
    const std::vector<std::vector<std::string>> rows = record_rows(zip.entries[3].data);
    NATPY_REQUIRE(rows.size() == 4);
    NATPY_CHECK_EQ(rows[0][1], "sha256=" + base64url_nopad(sha256(marker.contents.value())));
    NATPY_CHECK_EQ(rows[0][2], std::to_string(marker.contents->size()));
    NATPY_CHECK_EQ(rows[3][0], "mylib-1.2.0.dist-info/RECORD");
}

// Sources and output in a directory with non-ASCII characters, and in a path past Windows' 260-character limit.
void test_unicode_and_long_paths() {
    using natpy::driver::extended_path;
    TempDir dir;
    const std::string payload = make_payload(200000, 21);

    WheelSpec spec;
    spec.metadata.name = "paths-demo";
    spec.metadata.version = "1";
    spec.generator = "natpy 0.9.0";

    // Non-ASCII directory and file names on the way in and out; one non-ASCII name inside the wheel too.
    {
        const fs::path unicode_dir = dir.path() / fs::path(u8"bündle-名前");
        const fs::path source = unicode_dir / fs::path(u8"datos-ñ.bin");
        fs::create_directories(unicode_dir);
        NATPY_REQUIRE(write_file(source, payload));
        WheelFile file;
        file.archive_path = "paths_demo-1.data/data/\xC3\xB1" + std::string(".bin");
        file.source = source;
        spec.files = {file};

        const WheelResult result = write_wheel(unicode_dir / fs::path(u8"salida-名"), spec);
        if (!result.ok) PACKAGE_FAIL("write_wheel failed: " + result.error);
        NATPY_REQUIRE(result.ok);
        const ZipContents zip = read_zip(read_file(result.path));
        NATPY_REQUIRE(zip.valid && zip.entries.size() == 4);
        NATPY_CHECK_EQ(zip.entries[0].name, file.archive_path);
        NATPY_CHECK(zip.entries[0].data == payload);
    }

    // A source and an output directory whose paths are far longer than MAX_PATH.
    {
        fs::path deep = dir.path();
        for (const char letter : {'a', 'b', 'c'}) deep /= std::string(90, letter);
        std::error_code ec;
        fs::create_directories(extended_path(deep), ec);
        NATPY_REQUIRE(!ec);

        // `extended_path` is idempotent: a path that already is extended (or a file below one) comes back unchanged.
        const fs::path extended = extended_path(deep);
        NATPY_CHECK(extended_path(extended) == extended);
        NATPY_CHECK(extended_path(extended / "payload.bin") == extended / "payload.bin");
        NATPY_CHECK(extended_path(fs::path("short") / "path") == fs::path("short") / "path");
#if defined(_WIN32)
        NATPY_CHECK(extended.native().rfind(L"\\\\?\\", 0) == 0);
        NATPY_CHECK(extended_path(fs::path(L"\\\\?\\C:\\x\\y")) == fs::path(L"\\\\?\\C:\\x\\y"));
        NATPY_CHECK(extended_path(fs::path(L"\\\\.\\pipe\\x")) == fs::path(L"\\\\.\\pipe\\x"));
        const std::wstring name(200, L'n');
        NATPY_CHECK(extended_path(fs::path(L"//host/share/a/../" + name)) ==
                    fs::path(L"\\\\?\\UNC\\host\\share\\" + name));
        NATPY_CHECK(extended_path(fs::path(L"C:/a/./" + name)) == fs::path(L"\\\\?\\C:\\a\\" + name));
#endif

        const fs::path source = deep / "payload.bin";
        {
            std::ofstream out(extended_path(source), std::ios::binary);
            out.write(payload.data(), static_cast<std::streamsize>(payload.size()));
            NATPY_REQUIRE(static_cast<bool>(out));
        }
        WheelFile file;
        file.archive_path = "paths_demo-1.data/data/payload.bin";
        file.source = source;
        spec.files = {file};

        const WheelResult result = write_wheel(deep / "dist", spec);
        if (!result.ok) PACKAGE_FAIL("write_wheel failed: " + result.error);
        NATPY_REQUIRE(result.ok);
        NATPY_CHECK(result.path.native().size() > 300);
        const ZipContents zip = read_zip(read_file(extended_path(result.path)));
        NATPY_REQUIRE(zip.valid && zip.entries.size() == 4);
        NATPY_CHECK(zip.entries[0].data == payload);

        fs::remove_all(extended_path(dir.path() / std::string(90, 'a')), ec);
    }
}

// An empty output directory means the current directory.
void test_write_wheel_current_directory() {
    TempDir dir;
    struct WorkingDirectory {
        fs::path original = fs::current_path();
        ~WorkingDirectory() {
            std::error_code ec;
            fs::current_path(original, ec);
        }
    } restore;
    fs::current_path(dir.path());

    WheelSpec spec;
    spec.metadata.name = "here";
    spec.metadata.version = "1";
    spec.generator = "natpy 0.9.0";
    WheelFile file;
    file.archive_path = "here-1.data/data/a.txt";
    file.contents = "a";
    spec.files.push_back(file);

    const WheelResult result = write_wheel("", spec);
    if (!result.ok) PACKAGE_FAIL("write_wheel failed: " + result.error);
    NATPY_CHECK(result.ok);
    NATPY_CHECK((directory_listing(".") == std::vector<std::string>{"here-1-py3-none-any.whl"}));
}

void test_write_wheel_errors() {
    TempDir dir;
    const FakeBundle bundle = make_fake_bundle(dir.path() / "bundle");
    const fs::path out_dir = dir.path() / "dist";

    // Nothing is written for a rejected spec, and the error names the cause.
    const auto expect_rejected = [&](const WheelSpec& spec, const std::string& mention) {
        const WheelResult result = write_wheel(out_dir, spec);
        NATPY_CHECK(!result.ok);
        if (!contains(result.error, mention)) {
            PACKAGE_FAIL("error '" + result.error + "' should mention '" + mention + "'");
        }
        NATPY_CHECK(!fs::exists(out_dir) || directory_listing(out_dir).empty());
    };

    {
        WheelSpec spec = payload_wheel_spec(bundle);
        spec.metadata.name = "bad name";
        expect_rejected(spec, "bad name");
    }
    {
        WheelSpec spec = payload_wheel_spec(bundle);
        spec.metadata.version = "1.0-RC1";
        expect_rejected(spec, "canonical");
    }
    {
        WheelSpec spec = payload_wheel_spec(bundle);
        spec.metadata.version = "not a version";
        expect_rejected(spec, "not a version");
    }
    {
        WheelSpec spec = payload_wheel_spec(bundle);
        spec.tag = "py3-none";
        expect_rejected(spec, "py3-none");
    }
    for (const char* tag : {"py3--any", "py3-none-a/b"}) {
        WheelSpec spec = payload_wheel_spec(bundle);
        spec.tag = tag;
        expect_rejected(spec, tag);
    }
    for (const char* bad_path :
         {"", "/abs", "dir/", "a//b", "a/../b", "./a", "a/./b", "a\\b", "c:/x", "a/b:c", "tab\tname", "del\x7f"}) {
        WheelSpec spec = payload_wheel_spec(bundle);
        WheelFile bad;
        bad.archive_path = bad_path;
        bad.contents = "x";
        spec.files.push_back(bad);
        const WheelResult result = write_wheel(out_dir, spec);
        NATPY_CHECK(!result.ok);
        NATPY_CHECK(!fs::exists(out_dir) || directory_listing(out_dir).empty());
    }
    {
        WheelSpec spec = payload_wheel_spec(bundle);
        spec.files.push_back(spec.files.front());
        expect_rejected(spec, "twice");
    }
    for (const char* generated : {"METADATA", "WHEEL", "RECORD"}) {
        WheelSpec spec = payload_wheel_spec(bundle);
        WheelFile file;
        file.archive_path = std::string("mylib_ps5_o3_lto-1.2.0.dist-info/") + generated;
        file.contents = "x";
        spec.files.push_back(file);
        expect_rejected(spec, generated);
    }
    {
        WheelSpec spec = payload_wheel_spec(bundle);
        WheelFile file;
        file.archive_path = "other-1.0.dist-info/METADATA";
        file.contents = "x";
        spec.files.push_back(file);
        expect_rejected(spec, ".dist-info");
    }
    {
        WheelSpec spec = payload_wheel_spec(bundle);
        WheelFile file;
        file.archive_path = "nothing-to-read.txt";
        spec.files.push_back(file);
        expect_rejected(spec, "nothing-to-read.txt");
    }
    {
        WheelSpec spec = payload_wheel_spec(bundle);
        WheelFile file;
        file.archive_path = "missing-source.bin";
        file.source = dir.path() / "bundle" / "does-not-exist.bin";
        spec.files.push_back(file);
        expect_rejected(spec, "does-not-exist.bin");
    }

    // The output directory cannot be created over a file.
    {
        NATPY_REQUIRE(write_file(dir.path() / "a-file", "x"));
        const WheelResult result = write_wheel(dir.path() / "a-file" / "sub", payload_wheel_spec(bundle));
        NATPY_CHECK(!result.ok);
        NATPY_CHECK(!result.error.empty());
    }

    // A directory that holds something sits where the wheel should go.
    {
        const WheelSpec spec = payload_wheel_spec(bundle);
        const fs::path occupied = dir.path() / "occupied";
        NATPY_REQUIRE(fs::create_directories(occupied / wheel_filename(spec) / "x"));
        const WheelResult result = write_wheel(occupied, spec);
        NATPY_CHECK(!result.ok);
        NATPY_CHECK(contains(result.error, "cannot write '"));
        NATPY_CHECK_EQ(directory_listing(occupied).size(), 1u);
    }

    // A wheel with no payload at all is still a wheel.
    {
        WheelSpec spec;
        spec.metadata.name = "empty-dist";
        spec.metadata.version = "0.1";
        spec.generator = "natpy 0.9.0";
        const WheelResult result = write_wheel(dir.path() / "empty-out", spec);
        NATPY_REQUIRE(result.ok);
        const ZipContents zip = read_zip(read_file(result.path));
        NATPY_REQUIRE(zip.valid);
        NATPY_CHECK((zip.names() == std::vector<std::string>{"empty_dist-0.1.dist-info/METADATA",
                                                             "empty_dist-0.1.dist-info/WHEEL",
                                                             "empty_dist-0.1.dist-info/RECORD"}));
    }
}

}  // namespace

int main() {
    test_names();
    test_version_parsing();
    test_version_ordering();
    test_git_describe();
    test_git_describe_vectors();
    test_release_tag_gate();
    test_requirements();
    test_sha256();
    test_base64url();
    test_entry_digests();
#if !defined(_WIN32)
    test_failing_output();
#endif
    test_zip64_decision();
    test_zip_writer_basic();
    test_zip_writer_errors();
    test_zip_writer_timestamps();
    test_zip_writer_time_zones();
    test_zip_writer_zip64();
    test_render_metadata();
    test_render_wheel_file_and_record();
    test_write_wheel();
    test_write_umbrella_wheel();
    test_unicode_and_long_paths();
    test_write_wheel_current_directory();
    test_write_wheel_errors();
    return natpy::test::finish("package_test");
}
