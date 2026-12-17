// main.cpp -- process entry point: parse argv, build a Config, hand off to
// the driver (see docs/04-compiler-internals/project-layout.md's
// "main.cpp # process entry: parse argv -> Driver"), or to project mode when
// the invocation selects a pyproject.toml project.
#include <chrono>
#include <exception>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <sstream>
#include <optional>
#include <string>
#include <string_view>
#include <system_error>

#include "backend/process.h"
#include "cli/args.h"
#include "cli/config.h"
#include "cli/terminal.h"
#include "diagnostics/render.h"
#include "driver/driver.h"
#include "package/pep.h"
#include "project/git_version.h"
#include "project/installed_docs.h"
#include "project/lock_check.h"
#include "project/project_mode.h"
#include "project/pyproject.h"

namespace {

// A usage error's `natpy: <message>` line; `message` may already carry the prefix (parse_args's messages do).
std::string usage_error_line(std::string_view message) {
    constexpr std::string_view kPrefix = "natpy: ";
    if (message.substr(0, kPrefix.size()) == kPrefix) message.remove_prefix(kPrefix.size());
    return natpy::cli::status_line(message, natpy::cli::Tone::Error, natpy::cli::terminal_style());
}

// Render a single-quoted JSON string (the same minimal escaper the
// diagnostics renderer uses). Kept local so render_json_line below has
// no dependency on the diagnostics module's private helpers.
void write_json_escaped(std::ostream& out, const std::string& value) {
    out << '"';
    for (unsigned char c : value) {
        switch (c) {
            case '"': out << "\\\""; break;
            case '\\': out << "\\\\"; break;
            case '\b': out << "\\b"; break;
            case '\f': out << "\\f"; break;
            case '\n': out << "\\n"; break;
            case '\r': out << "\\r"; break;
            case '\t': out << "\\t"; break;
            default:
                if (c < 0x20) {
                    static const char* hex = "0123456789abcdef";
                    out << "\\u00" << hex[(c >> 4) & 0xF] << hex[c & 0xF];
                } else {
                    out << static_cast<char>(c);
                }
        }
    }
    out << '"';
}

void report_timing(const natpy::driver::TimingInfo& timing,
                   const std::string& error_format,
                   std::ostream& out) {
    if (error_format == "json") {
        // Append a single JSON Line with the timing record.
        out << "{\"type\":\"timing\"";
        out << ",\"parse_ms\":" << timing.parse_ms;
        out << ",\"compile_ms\":" << timing.compile_ms;
        out << ",\"link_ms\":" << timing.link_ms;
        out << "}\n";
    } else {
        // Human-readable: one line to stderr.
        std::ostringstream line;
        line << "[timer] parse: " << timing.parse_ms << " ms"
             << "  compile: " << timing.compile_ms << " ms"
             << "  link: " << timing.link_ms << " ms";
        out << natpy::cli::timer_line(line.str(), natpy::cli::terminal_style()) << "\n";
    }
}

// Classic mode, `--emit library`: `--lib-version git` becomes the git version of the working directory, and
// `--require-tag` is checked against the version that results (whatever its source). A problem is returned as the
// message of a usage error (exit 2). Project mode does the same inside its resolver (project/pyproject.cpp).
std::string resolve_library_version(natpy::cli::Config& config) {
    const bool wants_git = config.lib_version == "git";
    const bool gated = !config.require_tag.empty();
    if (!gated && !wants_git) return {};
    if (config.emit != "library") {
        return gated ? "--require-tag gates the version of a library: it needs --emit library" : std::string();
    }
    if (config.check_only) return {};  // no bundle, no version to publish

    if (wants_git) {
        std::error_code ec;
        const std::string cwd = std::filesystem::current_path(ec).string();
        std::string error;
        std::string warning;
        const std::optional<std::string> version =
            natpy::project::git_describe_version(ec ? std::string(".") : cwd, config.verbose, error, warning);
        if (!warning.empty()) {
            std::cerr << natpy::cli::status_line("warning: " + warning, natpy::cli::Tone::Warning,
                                                 natpy::cli::terminal_style())
                      << "\n";
        }
        if (!version.has_value()) return error;
        config.lib_version = *version;
    }
    if (gated) {
        if (const std::optional<std::string> mismatch =
                natpy::package::release_tag_mismatch(config.lib_version, config.require_tag)) {
            return "--require-tag: " + *mismatch;
        }
    }
    return {};
}

// `natpy --check-lock [--lock <uv.lock>]` (wheel-distribution.md section 7): is the lock's set of NatPy distributions
// at one version, the compiler's? Exit 0 when it is, 1 when it is not, 2 when there is no usable lock or the
// invocation mixes it with something else.
int run_check_lock(const natpy::cli::ParsedArgs& args, const natpy::cli::Config& config) {
    namespace fs = std::filesystem;
    const auto usage = [](const std::string& message) {
        std::cerr << usage_error_line(message) << "\n";
        return 2;
    };

    std::string clash;
    if (!args.inputs.empty()) {
        clash = "an input (" + args.inputs.front() + ")";
    } else if (args.given.count("project") != 0) {
        clash = "--project";
    } else if (args.given.count("variant") != 0) {
        clash = "--variant";
    } else if (args.list_variants) {
        clash = "--list-variants";
    } else if (args.bundle_merge) {
        clash = "--bundle-merge";
    } else if (args.check) {
        clash = "--check";
    } else if (args.clean) {
        clash = "--clean";
    } else if (args.given.count("emit") != 0) {
        clash = "--emit or -c";
    }
    if (!clash.empty()) return usage("--check-lock takes no build options and cannot be combined with " + clash);

    // The lock: --lock, else ./uv.lock, else the one beside the pyproject.toml found above the working directory.
    std::error_code ec;
    std::string lock = args.lock;
    if (args.given.count("lock") == 0) {
        const fs::path cwd = fs::current_path(ec);
        if (!ec && fs::is_regular_file(cwd / "uv.lock", ec)) {
            lock = "uv.lock";
        } else {
            const std::string pyproject = natpy::project::find_project_file(ec ? std::string(".") : cwd.string());
            if (!pyproject.empty()) {
                const fs::path beside = fs::path(pyproject).parent_path() / "uv.lock";
                if (fs::is_regular_file(beside, ec)) lock = beside.string();
            }
        }
        if (lock.empty()) {
            return usage("no uv.lock in the working directory or beside the pyproject.toml above it; pass --lock <path>");
        }
    }
    std::ifstream in(fs::path(lock), std::ios::binary);
    if (!in) return usage("cannot read the lock '" + lock + "'");
    std::ostringstream text;
    text << in.rdbuf();

    const std::string compiler =
        natpy::package::version_from_git_describe(config.version).value_or(config.version);
    const natpy::project::LockReport report = natpy::project::check_lock(text.str(), lock, compiler);
    if (!report.parse_error.empty()) {
        return usage("'" + lock + "' is not valid TOML: " + report.parse_error);
    }

    std::vector<natpy::diagnostics::Diagnostic> found;
    for (const std::string& note : report.notes) {
        found.emplace_back(natpy::diagnostics::Severity::Note, natpy::diagnostics::Stage::Resolve, note,
                           natpy::diagnostics::SourceSpan(lock));
    }
    for (const natpy::project::LockIssue& issue : report.issues) {
        natpy::diagnostics::SourceSpan span(lock);
        if (issue.line > 0) span.line = issue.line;
        found.emplace_back(natpy::diagnostics::Severity::Error, natpy::diagnostics::Stage::Resolve, issue.message,
                           std::move(span));
    }
    if (config.error_format == "json") {
        natpy::diagnostics::render_json(found, std::cout);
    } else {
        natpy::diagnostics::render_human(found, std::cerr, natpy::cli::terminal_style(), false);
        if (report.consistent()) {
            std::cerr << natpy::cli::status_line(lock + ": " + std::to_string(report.natpy_entries) +
                                                     " locked NatPy distribution(s) agree with the compiler (" +
                                                     compiler + ")",
                                                 natpy::cli::Tone::Ok, natpy::cli::terminal_style())
                      << "\n";
        }
    }
    return report.consistent() ? 0 : 1;
}

}  // namespace

static int run_main(int argc, char** argv) {
    natpy::cli::ArgsResult parsed = natpy::cli::parse_args(argc, argv);
    // A usage error still honors a --color given before it; the machine formats are never styled (cli.md --color).
    natpy::cli::init_terminal(parsed.args.error_format != "human"
                                  ? natpy::cli::ColorMode::Off
                                  : natpy::cli::parse_color_mode(parsed.args.color).value_or(natpy::cli::ColorMode::Auto));

    if (!parsed.ok) {
        std::cerr << usage_error_line(parsed.error_message) << "\n";
        return parsed.exit_code;  // usage error: exit 2 (cli.md §4)
    }

    if (parsed.args.show_help) {
        std::cout << natpy::cli::usage_text();
        return 0;
    }

    if (parsed.args.show_version) {
        // Report the AST-bridge configuration. The native bridge links a
        // curated subset of CPython's parser/AST C files (architecture.md
        // "CPython 3.14 AST dependency"); the python bridge shells out to a
        // host python3's ast module and is the --ast-bridge python fallback.
#ifdef NATPY_NATIVE_AST
        std::cout << "natpy " << natpy::cli::compiler_version()
                   << " (AST bridge: native CPython 3.14.6, in-process)\n";
#else
        std::cout << "natpy " << natpy::cli::compiler_version()
                   << " (AST bridge: host python3's ast module, not vendored)\n";
#endif
        return 0;
    }

    natpy::cli::Config config = natpy::cli::build_config(parsed.args);

    if (parsed.args.check_lock) return run_check_lock(parsed.args, config);
    if (parsed.args.given.count("lock") != 0) {
        std::cerr << usage_error_line("--lock needs --check-lock") << "\n";
        return 2;
    }

    // The program's real location (not argv[0] resolved against the working directory): install-prefix and venv
    // detection, and the child natpy processes project mode starts, depend on it.
    const std::string exe = natpy::backend::current_executable_path(argc > 0 ? argv[0] : "");

    if (parsed.args.list_docs || parsed.args.list_docs_json) {
        return natpy::project::run_list_docs(
            parsed.args, exe, natpy::package::version_from_git_describe(config.version).value_or(config.version));
    }

    // A distinct mode: no build and no project, just what a host of the selected bundles needs.
    if (config.host_flags) {
        const natpy::driver::RunResult result = natpy::driver::run_host_flags(config, exe);
        if (config.error_format == "json") {
            natpy::diagnostics::render_json(result.diagnostics, std::cerr);
        } else if (config.error_format == "msvc") {
            natpy::diagnostics::render_msvc(result.diagnostics, std::cerr);
        } else {
            natpy::diagnostics::render_human(result.diagnostics, std::cerr, natpy::cli::terminal_style(),
                                             config.verbose);
        }
        return result.exit_code;
    }

    std::string usage_error;
    const std::optional<std::string> pyproject = natpy::project_mode::select_project(parsed.args, usage_error);
    if (!usage_error.empty()) {
        std::cerr << usage_error_line(usage_error) << "\n";
        return 2;  // usage error (cli.md §4)
    }

    if (!pyproject.has_value()) {
        const std::string version_error = resolve_library_version(config);
        if (!version_error.empty()) {
            std::cerr << usage_error_line(version_error) << "\n";
            return 2;  // usage error (cli.md §4)
        }
    }

    natpy::driver::RunResult result = pyproject.has_value()
        ? natpy::project_mode::run(*pyproject, parsed.args, config, exe)
        : natpy::driver::run(config, exe);

    if (config.error_format == "json") {
        natpy::diagnostics::render_json(result.diagnostics, std::cout);
    } else if (config.error_format == "msvc") {
        natpy::diagnostics::render_msvc(result.diagnostics, std::cerr);
    } else {
        natpy::diagnostics::render_human(result.diagnostics, std::cerr, natpy::cli::terminal_style(), config.verbose);
    }

    // Timing describes the in-process pipeline, which project mode does not run itself (its children do).
    // Reported in human mode only with --verbose; always in JSON.
    if (!pyproject.has_value()) {
        if (config.error_format == "json") {
            report_timing(result.timing, "json", std::cout);
        } else if (config.verbose) {
            report_timing(result.timing, "human", std::cerr);
        }
    }

    return result.exit_code;
}

int main(int argc, char** argv) {
    // An exception that escapes the pipeline is a NatPy bug: report it as one (cli.md §4) instead of aborting silently.
    try {
        return run_main(argc, argv);
    } catch (const std::exception& e) {
        std::cerr << natpy::cli::status_line(std::string("internal error: ") + e.what(), natpy::cli::Tone::Error,
                                             natpy::cli::terminal_style())
                  << "\n";
        return 4;
    }
}
