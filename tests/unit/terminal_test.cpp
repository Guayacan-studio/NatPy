// terminal_test.cpp -- unit tests of src/cli/terminal.{h,cpp} and the styled diagnostic rendering
// (src/diagnostics/render.cpp): when `--color` styles output, what the helpers print disabled (the plain text a pipe
// gets) and enabled, and which icon a `-v` log line gets.
//
// Registered directly as its own SCons-built/run executable (builder/scons_main.py, test_cpp), like the other unit
// tests; tests/harness/test_non_ascii_e2e.py covers whole runs.

#include <chrono>
#include <filesystem>
#include <fstream>
#include <map>
#include <sstream>
#include <string>
#include <vector>

#include "../../src/cli/terminal.h"
#include "../../src/diagnostics/render.h"
#include "test_check.h"

namespace cli = natpy::cli;
namespace diag = natpy::diagnostics;

namespace {

cli::EnvLookup env_of(std::map<std::string, std::string> vars) {
    return [vars](const std::string& name) -> std::optional<std::string> {
        auto it = vars.find(name);
        return it == vars.end() ? std::nullopt : std::optional<std::string>(it->second);
    };
}

bool contains(const std::string& text, const std::string& part) { return text.find(part) != std::string::npos; }

void test_parse_color_mode() {
    NATPY_CHECK(cli::parse_color_mode("auto") == cli::ColorMode::Auto);
    NATPY_CHECK(cli::parse_color_mode("off") == cli::ColorMode::Off);
    NATPY_CHECK(cli::parse_color_mode("on") == cli::ColorMode::On);
    NATPY_CHECK(!cli::parse_color_mode("always").has_value());
    NATPY_CHECK(!cli::parse_color_mode("").has_value());
}

void test_resolve_styled() {
    const cli::EnvLookup none = env_of({});
    // An explicit mode wins over the terminal and every variable.
    NATPY_CHECK(cli::resolve_styled(cli::ColorMode::On, false, env_of({{"NO_COLOR", "1"}})));
    NATPY_CHECK(!cli::resolve_styled(cli::ColorMode::Off, true, env_of({{"FORCE_COLOR", "1"}})));
    // auto follows the terminal.
    NATPY_CHECK(cli::resolve_styled(cli::ColorMode::Auto, true, none));
    NATPY_CHECK(!cli::resolve_styled(cli::ColorMode::Auto, false, none));
    // NO_COLOR (non-empty) turns it off, even over a forcing variable; an empty one is ignored.
    NATPY_CHECK(!cli::resolve_styled(cli::ColorMode::Auto, true, env_of({{"NO_COLOR", "1"}})));
    NATPY_CHECK(!cli::resolve_styled(cli::ColorMode::Auto, false, env_of({{"NO_COLOR", "1"}, {"FORCE_COLOR", "1"}})));
    NATPY_CHECK(cli::resolve_styled(cli::ColorMode::Auto, true, env_of({{"NO_COLOR", ""}})));
    // CLICOLOR_FORCE / FORCE_COLOR style a pipe, unless empty or "0".
    NATPY_CHECK(cli::resolve_styled(cli::ColorMode::Auto, false, env_of({{"CLICOLOR_FORCE", "1"}})));
    NATPY_CHECK(cli::resolve_styled(cli::ColorMode::Auto, false, env_of({{"FORCE_COLOR", "3"}})));
    NATPY_CHECK(!cli::resolve_styled(cli::ColorMode::Auto, false, env_of({{"FORCE_COLOR", "0"}})));
    NATPY_CHECK(!cli::resolve_styled(cli::ColorMode::Auto, false, env_of({{"CLICOLOR_FORCE", ""}})));
    // TERM=dumb turns a terminal off.
    NATPY_CHECK(!cli::resolve_styled(cli::ColorMode::Auto, true, env_of({{"TERM", "dumb"}})));
    NATPY_CHECK(cli::resolve_styled(cli::ColorMode::Auto, true, env_of({{"TERM", "xterm-256color"}})));
}

void test_plain_helpers() {
    const cli::Style plain(false);
    NATPY_CHECK_EQ(plain.paint("x", cli::Tone::Error), std::string("x"));
    NATPY_CHECK_EQ(plain.icon(cli::Icon::Ok), std::string());
    NATPY_CHECK_EQ(cli::decorate_log_line("S7: compiling 4 source file(s) (0 extra)", plain),
                   std::string("[natpy] S7: compiling 4 source file(s) (0 extra)"));
    NATPY_CHECK_EQ(cli::decorate_log_line("  S4: resolving a", plain), std::string("[natpy]   S4: resolving a"));
    NATPY_CHECK_EQ(cli::status_line("wrote app", cli::Tone::Ok, plain), std::string("natpy: wrote app"));
    NATPY_CHECK_EQ(cli::timer_line("[timer] parse: 1 ms", plain), std::string("[timer] parse: 1 ms"));
}

void test_styled_helpers() {
    const cli::Style styled(true);
    NATPY_CHECK_EQ(styled.paint("x", cli::Tone::Error), std::string("\x1b[1;31mx\x1b[0m"));
    NATPY_CHECK_EQ(styled.paint("", cli::Tone::Error), std::string());
    NATPY_CHECK_EQ(styled.icon(cli::Icon::Ok), std::string("\xE2\x9C\x85 "));

    // The icon follows the stage the message names; the message text is unchanged.
    const std::vector<std::pair<std::string, cli::Icon>> cases = {
        {"S0: discovered 3 module(s)", cli::Icon::Parse},
        {"S1/S2: parsing and outlining 3 module(s)", cli::Icon::Parse},
        {"S2.5: synthesizing implicit builtins imports", cli::Icon::Parse},
        {"S2.4: resolving submodule references", cli::Icon::Parse},
        {"S5.4b: definite assignment ok", cli::Icon::Check},
        {"S5.4b: definite assignment FAILED", cli::Icon::Error},
        {"S7: failed to write pch wrapper: disk full", cli::Icon::Error},
        {"S7: precompiled header generation failed, falling back to no PCH: x", cli::Icon::Error},
        {"S3: import graph", cli::Icon::Graph},
        {"S4: resolving interfaces", cli::Icon::Check},
        {"S5: type-checking 2 module(s)", cli::Icon::Check},
        {"S5.5: refcount elision", cli::Icon::Elide},
        {"S6: emitting C++", cli::Icon::Emit},
        {"S7: compiling 4 source file(s) (0 extra)", cli::Icon::Compile},
        {"S7: linking 4 object(s)", cli::Icon::Link},
        {"S7: 3/4 objects up to date", cli::Icon::UpToDate},
        {"S7: link: up to date", cli::Icon::UpToDate},
        {"S7: pch up-to-date, skipping", cli::Icon::UpToDate},
        {"S7: archiving 3 object(s)", cli::Icon::Link},
        {"--check: all modules passed", cli::Icon::Ok},
        {"S4-S5.5: reused 2/3 modules", cli::Icon::UpToDate},
        {"S5: type-checking FAILED", cli::Icon::Error},
        {"compilation complete", cli::Icon::Ok},
    };
    for (const auto& [message, icon] : cases) {
        const std::string line = cli::decorate_log_line(message, styled);
        if (!contains(line, styled.icon(icon))) {
            natpy::test::report_failure(__FILE__, __LINE__, "wrong icon for '" + message + "': " + line);
        }
        // The stage tag and the rest are painted apart; the words themselves survive.
        const std::size_t colon = message.find(':');
        const std::string tail = colon == std::string::npos ? message : message.substr(colon + 1);
        if (!contains(line, tail)) {
            natpy::test::report_failure(__FILE__, __LINE__, "message text changed for '" + message + "': " + line);
        }
    }
    // An indented per-module line keeps its indent before the icon; a command line gets no icon.
    NATPY_CHECK(contains(cli::decorate_log_line("  S5: checking a", styled), "   " + styled.icon(cli::Icon::Check)));
    NATPY_CHECK(!contains(cli::decorate_log_line("running: clang++ -c a.cpp", styled), "\xF0"));
    NATPY_CHECK(contains(cli::status_line("bad option", cli::Tone::Error, styled), styled.icon(cli::Icon::Error)));
    NATPY_CHECK(contains(cli::status_line("warning: x", cli::Tone::Warning, styled), styled.icon(cli::Icon::Warning)));
    NATPY_CHECK(contains(cli::status_line("note: x", cli::Tone::Note, styled), styled.icon(cli::Icon::Note)));
    NATPY_CHECK(contains(cli::status_line("wrote app", cli::Tone::Ok, styled), styled.icon(cli::Icon::Ok)));
    NATPY_CHECK_EQ(cli::timer_line("[timer] parse: 1 ms", styled),
                   styled.icon(cli::Icon::Timer) + styled.paint("[timer] parse: 1 ms", cli::Tone::Dim));

    // A user path or module named "failed" is not a failure: commands, directories, environment values and recipes
    // are never classified, and a stage line fails only on natpy's own wording.
    for (const char* message :
         {"running: clang++ -c /home/u/failed-experiments/a.cpp", "  in /home/u/failed", "  env FAILED=1",
          "recipe lib:failed from /x/FAILED.toml", "S1: parsing failed_cases", "  S5: checking failed.module",
          "S7: compiling 1 source file(s) in /tmp/FAILED_runs"}) {
        const std::string line = cli::decorate_log_line(message, styled);
        if (contains(line, styled.icon(cli::Icon::Error))) {
            natpy::test::report_failure(__FILE__, __LINE__, std::string("classified as a failure: ") + message);
        }
    }
}

void test_render_human() {
    const auto stamp = std::chrono::steady_clock::now().time_since_epoch().count();
    const std::filesystem::path source =
        std::filesystem::temp_directory_path() / ("natpy_terminal_test_" + std::to_string(stamp) + ".py");
    {
        std::ofstream out(source);
        out << "def f() -> int:\n    x: int = \"oops\"\n    return x\n";
    }
    diag::SourceSpan span(source.string());
    span.line = 2;
    span.column = 14;
    const std::vector<diag::Diagnostic> diagnostics = {
        diag::Diagnostic(diag::Severity::Error, diag::Stage::Check, "incompatible type", span),
        diag::Diagnostic(diag::Severity::Warning, diag::Stage::Resolve, "built by another natpy"),
    };

    // Disabled: exactly the plain format.
    std::ostringstream plain;
    diag::render_human(diagnostics, plain, cli::Style(false));
    NATPY_CHECK_EQ(plain.str(), source.string() + ":2:14: error: incompatible type [check]\n"
                                                  "warning: built by another natpy [resolve]\n");

    // -v adds the line before, the line (marked) and the line after, one per line.
    std::ostringstream excerpt;
    diag::render_human({diagnostics[0]}, excerpt, cli::Style(false), true);
    NATPY_CHECK_EQ(excerpt.str(), source.string() + ":2:14: error: incompatible type [check]\n"
                                                    "  def f() -> int:\n"
                                                    "      x: int = \"oops\" <--\n"
                                                    "      return x\n");

    // At the first and the last line the excerpt has no line before or after.
    diag::SourceSpan first(source.string(), 1, 1);
    std::ostringstream at_first;
    diag::render_human({diag::Diagnostic(diag::Severity::Error, diag::Stage::Check, "m", first)}, at_first,
                       cli::Style(false), true);
    NATPY_CHECK_EQ(at_first.str(), source.string() + ":1:1: error: m [check]\n"
                                                     "  def f() -> int: <--\n"
                                                     "      x: int = \"oops\"\n");
    diag::SourceSpan last(source.string(), 3, 5);
    std::ostringstream at_last;
    diag::render_human({diag::Diagnostic(diag::Severity::Error, diag::Stage::Check, "m", last)}, at_last,
                       cli::Style(false), true);
    NATPY_CHECK_EQ(at_last.str(), source.string() + ":3:5: error: m [check]\n"
                                                    "      x: int = \"oops\"\n"
                                                    "      return x <--\n");

    // Enabled: the location stays first, then the icon and the colored severity.
    std::ostringstream styled;
    diag::render_human(diagnostics, styled, cli::Style(true));
    const cli::Style on(true);
    NATPY_CHECK(styled.str().rfind(on.paint(source.string() + ":2:14:", cli::Tone::Location) + " " +
                                       on.icon(cli::Icon::Error) + on.paint("error:", cli::Tone::Error),
                                   0) == 0);
    NATPY_CHECK(contains(styled.str(), on.icon(cli::Icon::Warning) + on.paint("warning:", cli::Tone::Warning)));
    NATPY_CHECK(contains(styled.str(), on.paint("[check]", cli::Tone::Dim)));

    std::error_code ec;
    std::filesystem::remove(source, ec);
}

}  // namespace

int main() {
    test_parse_color_mode();
    test_resolve_styled();
    test_plain_helpers();
    test_styled_helpers();
    test_render_human();
    return natpy::test::finish("terminal_test");
}
