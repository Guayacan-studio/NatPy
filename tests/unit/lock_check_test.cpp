// lock_check_test.cpp -- unit tests of src/project/lock_check.{h,cpp}: the consistency check behind `natpy --check-lock`.
//
// Registered directly as its own SCons-built/run executable (builder/scons_main.py, test_cpp), like the other unit
// tests; it links lock_check.cpp and pep.cpp only. The lock texts follow the shape uv writes (`version`/`revision`
// header, one `[[package]]` per locked distribution and resolution fork, `[package.optional-dependencies]` with
// `{ name = ... }` members).

#include <string>
#include <vector>

#include "../../src/project/lock_check.h"
#include "test_check.h"

namespace {

using natpy::project::check_lock;
using natpy::project::LockIssue;
using natpy::project::LockReport;

const std::string kHeader = "version = 1\nrevision = 5\nrequires-python = \">=3.14\"\n";

// One registry package; `extras` is the verbatim text of its optional-dependencies (empty for none).
std::string package(const std::string& name, const std::string& version, const std::string& extras = "") {
    std::string text = "\n[[package]]\nname = \"" + name + "\"\nversion = \"" + version + "\"\n" +
                       "source = { registry = \"https://example.org/simple\" }\n";
    if (!extras.empty()) text += "\n[package.optional-dependencies]\n" + extras;
    return text;
}

// The line (1-based) where `needle` first appears in `text`.
int line_of(const std::string& text, const std::string& needle, std::size_t from = 0) {
    const std::size_t at = text.find(needle, from);
    NATPY_REQUIRE(at != std::string::npos);
    int line = 1;
    for (std::size_t i = 0; i < at; ++i) {
        if (text[i] == '\n') ++line;
    }
    return line;
}

std::string describe(const LockReport& report) {
    std::string out;
    if (!report.parse_error.empty()) out += "parse error: " + report.parse_error + "\n";
    for (const LockIssue& issue : report.issues) out += std::to_string(issue.line) + ": " + issue.message + "\n";
    for (const std::string& note : report.notes) out += "note: " + note + "\n";
    return out;
}

void test_consistent() {
    const std::string lock = kHeader + package("natpy-compiler", "1.10.0") + package("natpy-stdlib", "1.10") +
                             package("natpy-stdlib-ios-arm64-os", "1.10.0") +
                             package("natpy-stdlib-windows-x86-64-msvc-o0", "1.10.0") +
                             package("requests", "2.0.0") + package("mygame", "0.0.0");
    const LockReport report = check_lock(lock, "uv.lock", "1.10");
    NATPY_CHECK_EQ(describe(report), "");
    NATPY_CHECK(report.consistent());
    NATPY_CHECK_EQ(report.natpy_entries, 4);  // 1.10 and 1.10.0 are the same version

    // A lock with no NatPy distribution at all, and an empty one, are consistent.
    NATPY_CHECK(check_lock(kHeader + package("requests", "2.0.0"), "uv.lock", "1.10").consistent());
    NATPY_CHECK(check_lock("", "uv.lock", "1.10").consistent());
    // `natpy` is an unrelated project on PyPI: its version says nothing about the compiler.
    NATPY_CHECK_EQ(check_lock(kHeader + package("natpy", "0.1.4"), "uv.lock", "1.10").natpy_entries, 0);
    NATPY_CHECK(check_lock(kHeader + package("natpy", "0.1.4"), "uv.lock", "1.10").consistent());
    // The virtual root project has no version; a root named like a NatPy distribution is not compared.
    NATPY_CHECK(check_lock(kHeader + "\n[[package]]\nname = \"natpy-stdlib-app\"\nsource = { virtual = \".\" }\n",
                           "uv.lock", "1.10")
                    .consistent());
}

void test_stale_entries() {
    // A stale payload: reported once, at its version line.
    const std::string payload = kHeader + package("natpy-compiler", "1.10.0") + package("natpy-stdlib", "1.10.0") +
                                package("natpy-stdlib-ios-arm64-os", "1.8.0");
    LockReport report = check_lock(payload, "uv.lock", "1.10.0");
    NATPY_CHECK(!report.consistent());
    NATPY_REQUIRE(report.issues.size() == 1u);
    NATPY_CHECK_EQ(report.issues[0].message, "natpy-stdlib-ios-arm64-os is 1.8.0 but the compiler is 1.10.0");
    NATPY_CHECK_EQ(report.issues[0].line, line_of(payload, "1.8.0"));

    // The compiler itself, and the umbrella, are checked too.
    const std::string old_compiler = kHeader + package("natpy-compiler", "1.8.0") + package("natpy-stdlib", "1.10.0");
    report = check_lock(old_compiler, "uv.lock", "1.10.0");
    NATPY_REQUIRE(report.issues.size() == 1u);
    NATPY_CHECK_EQ(report.issues[0].message, "natpy-compiler is 1.8.0 but the compiler is 1.10.0");
    NATPY_CHECK_EQ(report.issues[0].line, line_of(old_compiler, "1.8.0"));
    report = check_lock(kHeader + package("natpy-stdlib", "1.9.0"), "uv.lock", "1.10.0");
    NATPY_REQUIRE(report.issues.size() == 1u);
    NATPY_CHECK_EQ(report.issues[0].message, "natpy-stdlib is 1.9.0 but the compiler is 1.10.0");

    // Everything stale is reported, in file order.
    report = check_lock(kHeader + package("natpy-stdlib-a-o0", "1.8.0") + package("natpy-stdlib-b-o0", "1.9.0"),
                        "uv.lock", "1.10.0");
    NATPY_REQUIRE(report.issues.size() == 2u);
    NATPY_CHECK(report.issues[0].line < report.issues[1].line);
    NATPY_CHECK_EQ(report.issues[0].message, "natpy-stdlib-a-o0 is 1.8.0 but the compiler is 1.10.0");
    NATPY_CHECK_EQ(report.issues[1].message, "natpy-stdlib-b-o0 is 1.9.0 but the compiler is 1.10.0");

    // A version that is no PEP 440 version differs from every other text.
    NATPY_CHECK(!check_lock(kHeader + package("natpy-compiler", "main"), "uv.lock", "1.10").consistent());
    // A name is normalized before it is recognized.
    NATPY_CHECK(!check_lock(kHeader + package("NatPy_Stdlib", "1.8"), "uv.lock", "1.10").consistent());
}

void test_forks() {
    // The same distribution locked once per resolution fork: every entry is checked.
    const std::string lock = kHeader + package("natpy-stdlib", "1.10.0") + package("natpy-stdlib", "1.9.0") +
                             package("natpy-stdlib", "1.10");
    const LockReport report = check_lock(lock, "uv.lock", "1.10.0");
    NATPY_REQUIRE(report.issues.size() == 1u);
    NATPY_CHECK_EQ(report.issues[0].message, "natpy-stdlib is 1.9.0 but the compiler is 1.10.0");
    NATPY_CHECK_EQ(report.issues[0].line, line_of(lock, "1.9.0"));
    NATPY_CHECK_EQ(report.natpy_entries, 3);
}

void test_development_compiler() {
    // A development build is no reference: the entries are compared with the locked natpy-compiler.
    for (const char* dev : {"0+unknown", "0+gabc1234", "1.10.post3+gabc1234", "1.10+dirty", "not a version", ""}) {
        const std::string consistent = kHeader + package("natpy-compiler", "1.10.0") + package("natpy-stdlib", "1.10") +
                                       package("natpy-stdlib-ios-arm64-os", "1.10.0");
        const LockReport ok = check_lock(consistent, "uv.lock", dev);
        NATPY_CHECK(ok.consistent());
        NATPY_REQUIRE(ok.notes.size() == 1u);
        NATPY_CHECK(ok.notes[0].find("compared with each other (against natpy-compiler 1.10.0)") != std::string::npos);

        const std::string stale = consistent + package("natpy-stdlib-macos-universal-os", "1.8.0");
        const LockReport bad = check_lock(stale, "uv.lock", dev);
        NATPY_REQUIRE(bad.issues.size() == 1u);
        NATPY_CHECK_EQ(bad.issues[0].message, "natpy-stdlib-macos-universal-os is 1.8.0 but the locked natpy-compiler is 1.10.0");
    }
    // Without a locked natpy-compiler the first stdlib entry is the anchor; without any NatPy entry there is nothing to say.
    const LockReport anchored = check_lock(kHeader + package("natpy-stdlib", "1.10.0") + package("natpy-stdlib-x-o0", "1.9"),
                                           "uv.lock", "0+unknown");
    NATPY_REQUIRE(anchored.issues.size() == 1u);
    NATPY_CHECK_EQ(anchored.issues[0].message, "natpy-stdlib-x-o0 is 1.9 but the locked natpy-stdlib is 1.10.0");
    const LockReport empty = check_lock(kHeader + package("requests", "2.0"), "uv.lock", "0+unknown");
    NATPY_CHECK(empty.consistent());
    NATPY_CHECK_EQ(empty.notes.size(), 1u);
}

// The anchor of a development compiler: the first compiler entry with a version, wherever it stands.
void test_development_anchor() {
    const std::string lock = kHeader + "\n[[package]]\nname = \"natpy-compiler\"\nsource = { virtual = \".\" }\n" +
                             package("natpy-stdlib", "1.9") + package("natpy-compiler", "1.10") + package("natpy-compiler", "1.8");
    for (const char* development : {"0", "0+unknown", "1.10.post3+gabc1234"}) {
        const LockReport report = check_lock(lock, "uv.lock", development);
        NATPY_CHECK_EQ(describe(report), describe(check_lock(lock, "uv.lock", "0")));
        NATPY_REQUIRE(report.issues.size() == 2);
        NATPY_CHECK_EQ(report.issues[0].message, "natpy-stdlib is 1.9 but the locked natpy-compiler is 1.10");
        NATPY_CHECK_EQ(report.issues[1].message, "natpy-compiler is 1.8 but the locked natpy-compiler is 1.10");
    }
    // A version that is none agrees with its own text only.
    const std::string odd = kHeader + package("natpy-compiler", "main") + package("natpy-stdlib", "main") + package("natpy-stdlib-x", "1.0");
    NATPY_CHECK_EQ(check_lock(odd, "uv.lock", "0").issues.size(), 1u);
}

void test_umbrella_payloads() {
    // An umbrella's payloads are at its version: the payload of extra `windows-x86-64-msvc` is named
    // `<umbrella>-windows-x86-64-msvc-<flavor>`.
    const std::string extras = "windows-x86-64-msvc = [\n    { name = \"mylib-windows-x86-64-msvc-o0\" },\n"
                               "    { name = \"mylib-utils\" },\n    { name = \"natpy-stdlib\" },\n]\n";
    const std::string good = kHeader + package("mylib", "1.2.0", extras) + package("mylib-windows-x86-64-msvc-o0", "1.2") +
                             package("mylib-utils", "0.1.0") + package("natpy-stdlib", "1.10.0");
    NATPY_CHECK_EQ(describe(check_lock(good, "uv.lock", "1.10.0")), "");

    // A stale payload is reported at its own entry; a library that merely shares the name prefix is not a payload.
    const std::string stale = kHeader + package("mylib", "1.2.0", extras) + package("mylib-windows-x86-64-msvc-o0", "1.1.0") +
                              package("mylib-utils", "0.1.0") + package("natpy-stdlib", "1.10.0");
    const LockReport report = check_lock(stale, "uv.lock", "1.10.0");
    NATPY_REQUIRE(report.issues.size() == 1u);
    NATPY_CHECK_EQ(report.issues[0].message,
                   "mylib-windows-x86-64-msvc-o0 is 1.1.0 but its umbrella mylib is 1.2.0");
    NATPY_CHECK_EQ(report.issues[0].line, line_of(stale, "1.1.0"));

    // A payload locked in several forks agrees when one of them is the umbrella's version; none does: all reported.
    const std::string forked_ok = kHeader + package("mylib", "1.2.0", extras) +
                                  package("mylib-windows-x86-64-msvc-o0", "1.1.0") +
                                  package("mylib-windows-x86-64-msvc-o0", "1.2.0");
    NATPY_CHECK(check_lock(forked_ok, "uv.lock", "1.10.0").consistent());
    const std::string forked_bad = kHeader + package("mylib", "1.2.0", extras) +
                                   package("mylib-windows-x86-64-msvc-o0", "1.1.0") +
                                   package("mylib-windows-x86-64-msvc-o0", "1.0.0");
    NATPY_CHECK_EQ(check_lock(forked_bad, "uv.lock", "1.10.0").issues.size(), 2u);

    // A payload the lock does not hold is not this check's concern, and a member can name its version.
    const std::string missing = kHeader + package("mylib", "1.2.0", extras);
    NATPY_CHECK(check_lock(missing, "uv.lock", "1.10.0").consistent());
    const std::string pinned = kHeader + package("mylib", "1.2.0",
                                                  "windows-x86-64-msvc = [\n    { name = \"mylib-windows-x86-64-msvc-o3\", "
                                                  "version = \"1.1.0\" },\n]\n");
    const LockReport pinned_report = check_lock(pinned, "uv.lock", "1.10.0");
    NATPY_REQUIRE(pinned_report.issues.size() == 1u);
    NATPY_CHECK_EQ(pinned_report.issues[0].line, line_of(pinned, "mylib-windows-x86-64-msvc-o3"));

    // The payloads of a `wheel-group` are named after the target alone, or the target and the group.
    const std::string grouped = kHeader + package("mylib", "1.2.0",
                                                  "ps5 = [\n    { name = \"mylib-ps5\" },\n    { name = \"mylib-ps5-lto\" },\n"
                                                  "    { name = \"mylib-ps5tools\" },\n    { name = \"natpy-stdlib\" },\n]\n") +
                                package("mylib-ps5", "1.1.0") + package("mylib-ps5-lto", "1.1.0") +
                                package("mylib-ps5tools", "0.1.0");
    NATPY_CHECK_EQ(check_lock(grouped, "uv.lock", "1.10.0").issues.size(), 2u);
    // Any package may have an extra `k` that requires `<name>-k` at a version of its own.
    const std::string foreign = kHeader + package("weblib", "2.12.0", "htmx = [\n    { name = \"weblib-htmx\" },\n]\n") +
                                package("weblib-htmx", "0.4.1") + package("natpy-stdlib", "1.10.0");
    NATPY_CHECK(check_lock(foreign, "uv.lock", "1.10.0").consistent());

    // The NatPy distributions are tier 1's alone: a stale stdlib payload is reported once, against the compiler.
    const std::string stdlib_extras = "ios-arm64 = [\n    { name = \"natpy-stdlib-ios-arm64-os\" },\n]\n";
    const std::string stdlib = kHeader + package("natpy-stdlib", "1.10.0", stdlib_extras) +
                               package("natpy-stdlib-ios-arm64-os", "1.8.0");
    NATPY_CHECK_EQ(check_lock(stdlib, "uv.lock", "1.10.0").issues.size(), 1u);
}

void test_invalid_documents() {
    const LockReport report = check_lock("[[package]\nname = 1\n", "uv.lock", "1.10");
    NATPY_CHECK(!report.consistent());
    NATPY_CHECK(!report.parse_error.empty());
    NATPY_CHECK(report.issues.empty());
    NATPY_CHECK(report.parse_error.find("line 1") != std::string::npos);
    NATPY_CHECK(!check_lock("version = ", "uv.lock", "1.10").parse_error.empty());

    // Unexpected shapes are skipped, not errors: uv owns the format.
    NATPY_CHECK(check_lock("package = 3\n", "uv.lock", "1.10").consistent());
    NATPY_CHECK(check_lock("[[package]]\nname = 3\nversion = 4\n[[package]]\nversion = \"1\"\n", "uv.lock", "1.10")
                    .consistent());
    NATPY_CHECK(check_lock("[[package]]\nname = \"natpy-compiler\"\nversion = 4\n", "uv.lock", "1.10").consistent());
    NATPY_CHECK(check_lock("package = [1]\n", "uv.lock", "1.10").consistent());
    NATPY_CHECK(check_lock(kHeader + package("mylib", "1.0", "k = 3\nj = [1, { name = \"mylib-j-o0\", version = \"1.0\" }]\n"),
                           "uv.lock", "1.10")
                    .consistent());
    // Keys and markers uv writes elsewhere are ignored.
    NATPY_CHECK(check_lock(kHeader + "resolution-markers = [\"sys_platform == 'win32'\"]\n[manifest]\nmembers = [\"a\"]\n" +
                               package("natpy-compiler", "1.10"),
                           "uv.lock", "1.10")
                    .consistent());
}

}  // namespace

int main() {
    test_consistent();
    test_stale_entries();
    test_forks();
    test_development_compiler();
    test_development_anchor();
    test_umbrella_payloads();
    test_invalid_documents();
    return natpy::test::finish("lock_check_test");
}
