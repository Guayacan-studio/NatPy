#include "parser_subprocess.h"
#include "../cli/terminal.h"

#include <array>
#include <cstdio>
#include <iostream>
#include <sstream>

// MSVC's CRT spells the identical POSIX-shaped popen/pclose with a leading
// underscore (LLVM-mingw's CRT provides the unprefixed POSIX names
// directly, needing no substitution).
#if defined(_MSC_VER)
#define popen _popen
#define pclose _pclose
#endif

namespace natpy::frontend {

namespace {

// Wraps `value` in single quotes for safe use as one POSIX shell argument,
// escaping any embedded single quotes. Sufficient for this Phase 1 smoke
// test; a real subprocess-spawn (fork/exec or posix_spawn without a shell)
// is Phase 2's concern if this fallback mechanism survives review.
std::string shell_quote(const std::string& value) {
    std::string quoted = "'";
    for (char c : value) {
        if (c == '\'') {
            quoted += "'\\''";
        } else {
            quoted += c;
        }
    }
    quoted += "'";
    return quoted;
}

}  // namespace

std::string dump_ast_json(const std::string& source_path,
                           const std::string& dump_ast_json_path,
                           const std::string& python_executable,
                           bool verbose) {
    std::ostringstream command;
    command << shell_quote(python_executable) << " " << shell_quote(dump_ast_json_path) << " "
            << shell_quote(source_path) << " 2>&1";

    if (verbose) {
        std::cerr << cli::decorate_log_line("running: " + command.str(), cli::terminal_style()) << "\n";
    }

    FILE* pipe = popen(command.str().c_str(), "r");
    if (pipe == nullptr) {
        throw ParserSubprocessError("failed to launch subprocess: " + command.str());
    }

    std::string output;
    std::array<char, 4096> buffer{};
    size_t bytes_read = 0;
    while ((bytes_read = std::fread(buffer.data(), 1, buffer.size(), pipe)) > 0) {
        output.append(buffer.data(), bytes_read);
    }

    // Deliberately not checking the exit status here: natpy_ast_dump.py
    // exits 3 (non-zero) on a SyntaxError, but it has already printed a
    // valid `{"error": "SyntaxError", ...}` JSON report to stdout in that
    // case (see its docstring) -- that is a normal, expected outcome the
    // caller (parser.cpp) recognizes by sniffing the JSON shape, not a
    // bridge failure. A genuinely broken invocation (interpreter crash,
    // missing script) produces output that fails to parse as JSON at all,
    // which the caller already treats as an Internal-stage diagnostic. So
    // the only thing worth throwing for here is popen() itself failing to
    // launch a subprocess (handled above).
    pclose(pipe);

    return output;
}

}  // namespace natpy::frontend
