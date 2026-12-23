// parser.h -- wraps parser_subprocess's raw JSON in the diagnostic-producing,
// AstNode-returning entry point pipeline stage S1 exposes to the rest of the
// compiler (see docs/04-compiler-internals/project-layout.md's
// `frontend/parser.{h,cpp} # wrap parser_subprocess's JSON → AST (S1)`).
#pragma once

#include <optional>
#include <string>
#include <vector>

#include "../diagnostics/diagnostic.h"
#include "ast.h"
#include "parser_subprocess.h"

namespace natpy::frontend {

// Selects which S1 parser backend produces the AST:
//   - Native -- parse in-process by linking a curated subset of CPython's
//     parser/AST C files (see docs/00-overview/architecture.md "CPython 3.14
//     AST dependency" and parser_native.{h,cpp}). Requires the compiler to have
//     been built with NATPY_NATIVE_AST.
//   - Python -- the original out-of-process bridge: shell out to a host
//     python3's ast module via tools/natpy_ast_dump.py (parser_subprocess).
enum class AstBridge { Native, Python };

// Parses `source_path` (pipeline stage S1). On success, returns the
// Module-root AstNode. On failure, appends exactly one Diagnostic to
// `diagnostics` and returns std::nullopt:
//
//   - Stage::Parse   -- the source failed to parse (either bridge reported a
//                        SyntaxError); the diagnostic's message/span come from
//                        that report.
//   - Stage::Internal -- the parser backend could not run or produced output
//                        that isn't the JSON shape this module expects
//                        (AstBuildError from ast.h). Both indicate a bug in
//                        the compiler/bridge, not a problem with the user's
//                        NatPy source.
//
// `bridge` selects the backend (default Native). For the Python bridge,
// `dump_ast_json_path` / `python_executable` are forwarded unchanged to
// dump_ast_json() (parser_subprocess.h); they are ignored by the native
// bridge. `verbose` is forwarded to both, logging the backend invocation
// (cli.md §2 `-v/--verbose`).
//
// `source_path` opens/reads the actual file. `display_path`, if non-empty,
// is stamped into every AstNode's span (and thus #line) instead -- pass a
// path relative to the project root so output doesn't embed this checkout's
// absolute location. Defaults to `source_path` when empty.
std::optional<AstNode> parse_module(const std::string& source_path,
                                     std::vector<natpy::diagnostics::Diagnostic>& diagnostics,
                                     AstBridge bridge = AstBridge::Native,
                                     bool verbose = false,
                                     const std::string& dump_ast_json_path = "tools/natpy_ast_dump.py",
                                     const std::string& python_executable = kHostPython,
                                     const std::string& display_path = "");

}  // namespace natpy::frontend
