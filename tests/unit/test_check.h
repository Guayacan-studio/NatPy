// test_check.h -- always-on assertions for the hand-written C++ unit tests.
//
// `assert` compiles to nothing under NDEBUG, and the `testing` and `retail` build modes define NDEBUG, so a test
// written with it checks nothing in CI. These macros evaluate their condition in every build: a failure prints
// `file:line: check failed: ...` to stderr and is counted, and the test's `main` ends with
// `return natpy::test::finish("name");`, which exits non-zero when any check failed.
//
//   NATPY_CHECK(cond)       a failed check is recorded and the test carries on (commas in `cond` are fine)
//   NATPY_CHECK_EQ(a, b)    like NATPY_CHECK(a == b), and the failure message shows both values
//   NATPY_REQUIRE(cond)     a failed requirement ends the test immediately (for preconditions the code after
//                           it dereferences, e.g. an optional that must hold a value)
#pragma once

#include <cstdio>
#include <cstdlib>
#include <ostream>
#include <sstream>
#include <string>
#include <string_view>
#include <type_traits>

#if defined(_MSC_VER)
#include <crtdbg.h>
#endif

namespace natpy::test {

#if defined(_MSC_VER)
namespace detail {
// A failed debug-CRT check (the MSVC debug STL's iterator checks, `abort`) prints to stderr and ends the test instead
// of opening a modal dialog, which nobody answers in CI. Release CRTs compile the report calls away.
inline const bool crt_reports_to_stderr = [] {
    for (int kind : {_CRT_WARN, _CRT_ERROR, _CRT_ASSERT}) {
        _CrtSetReportMode(kind, _CRTDBG_MODE_FILE);
        _CrtSetReportFile(kind, _CRTDBG_FILE_STDERR);
    }
    _set_abort_behavior(0, _WRITE_ABORT_MSG | _CALL_REPORTFAULT);
    return true;
}();
}  // namespace detail
#endif

inline int& failure_count() {
    static int count = 0;
    return count;
}

inline void report_failure(const char* file, int line, const std::string& message) {
    std::fprintf(stderr, "%s:%d: check failed: %s\n", file, line, message.c_str());
    std::fflush(stderr);
    ++failure_count();
}

// Renders a value for a failure message: through operator<< when it has one, as the underlying integer for an
// enumeration, and as "<unprintable>" otherwise.
template <typename T>
std::string describe(const T& value) {
    if constexpr (requires(std::ostream& out, const T& v) { out << v; }) {
        std::ostringstream out;
        out << value;
        return out.str();
    } else if constexpr (std::is_enum_v<T>) {
        return std::to_string(static_cast<long long>(value));
    } else {
        return "<unprintable>";
    }
}

inline std::string describe(const char* value) {
    return value == nullptr ? std::string("(null)") : std::string("\"") + value + "\"";
}
inline std::string describe(const std::string& value) { return "\"" + value + "\""; }
inline std::string describe(std::string_view value) { return "\"" + std::string(value) + "\""; }
inline std::string describe(bool value) { return value ? "true" : "false"; }

// The value `main` returns: prints the verdict and is 0 iff every check passed.
inline int finish(const char* test_name) {
    if (failure_count() == 0) {
        std::printf("%s: OK\n", test_name);
        std::fflush(stdout);
        return 0;
    }
    std::fprintf(stderr, "%s: %d check(s) FAILED\n", test_name, failure_count());
    std::fflush(stderr);
    return 1;
}

// A function (not a block of locals in the macro) so a temporary in either operand -- `parse(text).as_string()` --
// lives until the comparison and the message are done.
template <typename A, typename B>
void check_eq(const char* file, int line, const char* a_text, const char* b_text, const A& a, const B& b) {
    if (!(a == b)) {
        report_failure(file, line,
                       std::string(a_text) + " == " + b_text + " (" + describe(a) + " vs " + describe(b) + ")");
    }
}

}  // namespace natpy::test

#define NATPY_CHECK(...)                                                                     \
    do {                                                                                     \
        if (!(__VA_ARGS__)) ::natpy::test::report_failure(__FILE__, __LINE__, #__VA_ARGS__); \
    } while (0)

#define NATPY_CHECK_EQ(a, b) ::natpy::test::check_eq(__FILE__, __LINE__, #a, #b, (a), (b))

#define NATPY_REQUIRE(...)                                                                   \
    do {                                                                                     \
        if (!(__VA_ARGS__)) {                                                                \
            ::natpy::test::report_failure(__FILE__, __LINE__, #__VA_ARGS__);                 \
            std::fprintf(stderr, "required check failed; stopping the test\n");              \
            std::fflush(stderr);                                                             \
            std::exit(1);                                                                    \
        }                                                                                    \
    } while (0)
