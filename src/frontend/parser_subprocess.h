// parser_subprocess.h -- minimal helper that shells out to a host `python3`
// interpreter to obtain a JSON-serialized AST, per the out-of-process
// fallback documented against docs/00-overview/architecture.md's "CPython
// 3.14 AST dependency" section (see tools/natpy_ast_dump.py for rationale
// and the empirical finding that motivated this approach).
#pragma once

#include <stdexcept>
#include <string>

namespace natpy::frontend {

// Thrown when the interpreter cannot be started or exits without a JSON document.
class ParserSubprocessError : public std::runtime_error {
public:
    explicit ParserSubprocessError(const std::string& message)
        : std::runtime_error(message) {}
};

// Invokes `python3 tools/natpy_ast_dump.py <source_path>` and returns the
// captured stdout (expected to be a single-line JSON document describing
// the parsed module's AST -- see tools/natpy_ast_dump.py for the shape).
//
// `dump_ast_json_path` is the filesystem path to natpy_ast_dump.py itself.
//
// `verbose` logs the full `python3 ...` command line to stderr before the
// subprocess is launched, mirroring the backend's `-v` external-invocation
// logging (cli.md §2 `-v/--verbose`).
//
// Throws ParserSubprocessError if the interpreter cannot be launched or exits with a status other than 0 and 3 (a
// source it cannot parse, reported as JSON).
std::string dump_ast_json(const std::string& source_path, const std::string& dump_ast_json_path, bool verbose);

}  // namespace natpy::frontend
