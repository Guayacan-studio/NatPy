// terminal.cpp -- see terminal.h.
#include "terminal.h"

#include <algorithm>
#include <cstdlib>
#include <regex>
#include <string>
#include <string_view>

#ifdef _WIN32
#ifndef NOMINMAX
#define NOMINMAX
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
#else
#include <unistd.h>
#endif

namespace natpy::cli {

namespace {

Style g_style;

bool set_and_not(const std::optional<std::string>& value, std::string_view off) {
    return value.has_value() && !value->empty() && *value != off;
}

const char* sgr(Tone tone) {
    static const char* const codes[] = {
        "\x1b[1;31m",  // Error
        "\x1b[1;33m",  // Warning
        "\x1b[1;36m",  // Note
        "\x1b[1m",     // Location
        "\x1b[36m",    // Stage
        "\x1b[32m",    // Ok
        "\x1b[2m",     // Dim
    };
    return codes[static_cast<int>(tone)];
}

bool starts_with(std::string_view text, std::string_view prefix) {
    return text.substr(0, prefix.size()) == prefix;
}

bool contains(std::string_view text, std::string_view part) { return text.find(part) != std::string_view::npos; }

// The stage tag a log message starts with (`S7:`, `S4-S5.5:`, `S5.4b:`), or 0 when it has none.
std::size_t stage_tag_length(std::string_view message) {
    static const std::regex tag("S[0-9][^: ]*:");
    std::cmatch found;
    std::regex_search(message.data(), message.data() + message.size(), found, tag, std::regex_constants::match_continuous);
    return static_cast<std::size_t>(found.length());
}

std::string from_u8(std::u8string_view text) { return std::string(text.begin(), text.end()); }

#ifdef _WIN32
// What init_terminal changed in the console it shares with its parent, put back at exit.
UINT g_saved_output_cp = 0;
HANDLE g_vt_handle = INVALID_HANDLE_VALUE;
DWORD g_saved_mode = 0;

void restore_console() {
    if (g_vt_handle != INVALID_HANDLE_VALUE) SetConsoleMode(g_vt_handle, g_saved_mode);
    if (g_saved_output_cp != 0) SetConsoleOutputCP(g_saved_output_cp);
}

bool is_console(HANDLE handle, DWORD& mode) {
    return handle != nullptr && handle != INVALID_HANDLE_VALUE && GetConsoleMode(handle, &mode) != 0;
}
#endif

}  // namespace

std::optional<ColorMode> parse_color_mode(std::string_view value) {
    if (value == "auto") return ColorMode::Auto;
    if (value == "off") return ColorMode::Off;
    if (value == "on") return ColorMode::On;
    return std::nullopt;
}

bool resolve_styled(ColorMode mode, bool stderr_is_terminal, const EnvLookup& env) {
    if (mode != ColorMode::Auto) return mode == ColorMode::On;
    const std::optional<std::string> no_color = env("NO_COLOR");
    if (no_color.has_value() && !no_color->empty()) return false;
    if (set_and_not(env("CLICOLOR_FORCE"), "0") || set_and_not(env("FORCE_COLOR"), "0")) return true;
    if (env("TERM") == std::optional<std::string>("dumb")) return false;
    return stderr_is_terminal;
}

std::string Style::paint(std::string_view text, Tone tone) const {
    if (!enabled_ || text.empty()) return std::string(text);
    return sgr(tone) + std::string(text) + "\x1b[0m";
}

std::string Style::icon(Icon icon) const {
    static const std::u8string_view icons[] = {
        u8"\U0000274C ",             // Error
        u8"\U000026A0\U0000FE0F ",  // Warning
        u8"\U0001F4A1 ",             // Note
        u8"\U0001F4C4 ",             // Parse
        u8"\U0001F517 ",             // Graph
        u8"\U0001F50D ",             // Check
        u8"\U0001F9F9 ",             // Elide
        u8"\U0000270D\U0000FE0F ",  // Emit
        u8"\U0001F528 ",             // Compile
        u8"\U0001F4E6 ",             // Link
        u8"\U00002705 ",             // Ok
        u8"\U000023ED\U0000FE0F ",  // UpToDate
        u8"\U000023F1\U0000FE0F ",  // Timer
    };
    return enabled_ ? from_u8(icons[static_cast<int>(icon)]) : std::string();
}

void init_terminal(ColorMode mode) {
    const EnvLookup env = [](const std::string& name) -> std::optional<std::string> {
        const char* value = std::getenv(name.c_str());
        return value != nullptr ? std::optional<std::string>(value) : std::nullopt;
    };
#ifdef _WIN32
    DWORD err_mode = 0;
    DWORD out_mode = 0;
    HANDLE err = GetStdHandle(STD_ERROR_HANDLE);
    const bool err_console = is_console(err, err_mode);
    if (err_console || is_console(GetStdHandle(STD_OUTPUT_HANDLE), out_mode)) {
        // natpy's text is UTF-8 (project-layout.md §4); the manifest sets the process code page, not the console's.
        g_saved_output_cp = GetConsoleOutputCP();
        SetConsoleOutputCP(CP_UTF8);
        std::atexit(restore_console);
    }
    bool styled = resolve_styled(mode, err_console, env);
    if (styled && err_console) {
        // A console renders the escapes only with VT processing on; one that refuses it (legacy conhost) stays plain.
        if (SetConsoleMode(err, err_mode | ENABLE_VIRTUAL_TERMINAL_PROCESSING) != 0) {
            g_vt_handle = err;
            g_saved_mode = err_mode;
        } else {
            styled = mode == ColorMode::On;
        }
    }
    g_style = Style(styled);
#else
    g_style = Style(resolve_styled(mode, isatty(STDERR_FILENO) != 0, env));
#endif
}

const Style& terminal_style() { return g_style; }

std::string decorate_log_line(std::string_view message, const Style& style) {
    if (!style.enabled()) return "[natpy] " + std::string(message);
    const std::size_t indent = std::min(message.find_first_not_of(' '), message.size());
    const std::string_view body = message.substr(indent);
    const std::string spaces(indent, ' ');
    const std::string prefix = style.paint("[natpy]", Tone::Dim) + " " + spaces;

    // Commands, their directory and environment, and recipes name user paths and values: never classified.
    if (starts_with(body, "running:") || starts_with(body, "in ") || starts_with(body, "env ") ||
        starts_with(body, "recipe ")) {
        return prefix + style.paint(body, Tone::Dim);
    }
    if (body == "compilation complete" || body == "--check: all modules passed") {
        return prefix + style.icon(Icon::Ok) + style.paint(body, Tone::Ok);
    }

    const std::size_t tag = stage_tag_length(body);
    if (tag == 0) return prefix + std::string(body);
    const std::string_view stage = body.substr(0, tag);
    const std::string_view rest = body.substr(tag);
    // natpy's own failure wording, before any user-named module or path the line goes on to carry.
    if (contains(rest, " FAILED") || starts_with(rest, " failed to ") || contains(rest, " generation failed")) {
        return prefix + style.icon(Icon::Error) + style.paint(body, Tone::Error);
    }
    Icon icon = Icon::Check;
    if (contains(body, "up to date") || contains(body, "up-to-date") || contains(body, ": reused")) {
        icon = Icon::UpToDate;
    } else if (starts_with(stage, "S0") || starts_with(stage, "S1") || starts_with(stage, "S2")) {
        icon = Icon::Parse;
    } else if (starts_with(stage, "S3")) {
        icon = Icon::Graph;
    } else if (starts_with(stage, "S5.5")) {
        icon = Icon::Elide;
    } else if (starts_with(stage, "S6")) {
        icon = Icon::Emit;
    } else if (starts_with(stage, "S7")) {
        icon = contains(rest, "link") || contains(rest, "archiv") || contains(rest, "bundle") ? Icon::Link
                                                                                                : Icon::Compile;
    }
    const bool ok = icon == Icon::UpToDate || contains(std::string(rest) + " ", " ok ");
    return prefix + style.icon(icon) + style.paint(stage, Tone::Stage) +
           (ok ? style.paint(rest, Tone::Ok) : std::string(rest));
}

std::string status_line(std::string_view text, Tone tone, const Style& style) {
    if (!style.enabled()) return "natpy: " + std::string(text);
    Icon icon = Icon::Note;
    if (tone == Tone::Error) icon = Icon::Error;
    if (tone == Tone::Warning) icon = Icon::Warning;
    if (tone == Tone::Ok) icon = Icon::Ok;
    return style.paint("natpy:", Tone::Location) + " " + style.icon(icon) + style.paint(text, tone);
}

std::string timer_line(std::string_view text, const Style& style) {
    if (!style.enabled()) return std::string(text);
    return style.icon(Icon::Timer) + style.paint(text, Tone::Dim);
}

}  // namespace natpy::cli
