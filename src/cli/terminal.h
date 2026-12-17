// terminal.h -- color and emoji for natpy's human-facing output (cli.md, `--color`).
//
// Styling is decided once per process (`init_terminal`) and only ever decorates text natpy already prints: a pipe, a
// redirect, `NO_COLOR`, `--color off` or `--error-format json|msvc` gets the exact plain bytes, and stdout listings
// (JSON, `--list-docs`, `--help`) are never styled. The test harness relies on that: it reads natpy through pipes and
// clears the variables that force color (run_tests.py).
#pragma once

#include <functional>
#include <optional>
#include <string>
#include <string_view>

namespace natpy::cli {

enum class ColorMode { Auto, Off, On };

// `auto`, `off` or `on`; nullopt for anything else.
std::optional<ColorMode> parse_color_mode(std::string_view value);

// The value of an environment variable, or nullopt when it is not set.
using EnvLookup = std::function<std::optional<std::string>(const std::string&)>;

// Whether output is styled: `on`/`off` decide outright; `auto` is off for a non-empty NO_COLOR, on for a non-empty
// CLICOLOR_FORCE or FORCE_COLOR other than "0", off for TERM=dumb, and otherwise follows `stderr_is_terminal`.
bool resolve_styled(ColorMode mode, bool stderr_is_terminal, const EnvLookup& env);

enum class Tone { Error, Warning, Note, Location, Stage, Ok, Dim };
enum class Icon { Error, Warning, Note, Parse, Graph, Check, Elide, Emit, Compile, Link, Ok, UpToDate, Timer };

class Style {
public:
    explicit Style(bool enabled = false) : enabled_(enabled) {}
    bool enabled() const { return enabled_; }
    // `text` wrapped in the tone's SGR sequence, or `text` itself when disabled.
    std::string paint(std::string_view text, Tone tone) const;
    // The icon followed by a space, or "" when disabled.
    std::string icon(Icon icon) const;

private:
    bool enabled_;
};

// Resolves the process's style from `mode`, the environment and stderr. On Windows it also sets a console's output
// code page to UTF-8 whatever the style, and turns on VT processing when styled (both restored at exit). Plain until
// called; call it once, before any output and before any thread starts.
void init_terminal(ColorMode mode);

// The style `init_terminal` resolved.
const Style& terminal_style();

// One `-v` log line, `[natpy] <message>` without the newline: styled, it gets the icon of the stage the message
// names (`S1`..`S7`, up to date, FAILED, complete) and color; the message text itself is unchanged.
std::string decorate_log_line(std::string_view message, const Style& style);

// A `natpy: <text>` status line without the newline, colored and iconed by `tone` when styled.
std::string status_line(std::string_view text, Tone tone, const Style& style);

// The `[timer]` line's text, dimmed and iconed when styled.
std::string timer_line(std::string_view text, const Style& style);

}  // namespace natpy::cli
