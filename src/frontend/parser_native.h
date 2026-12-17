// parser_native.h -- in-process, native (linked-CPython) AST dump.
//
// This is STEP 3 of replacing the out-of-process python3 `ast` bridge
// (tools/natpy_ast_dump.py) with a native CPython-linked bridge. It exposes a
// drop-in replacement at the JSON-text level: `dump_ast_json_native` produces
// EXACTLY the same JSON text that `natpy_ast_dump.py` produces for the same
// module -- both the success shape (the module AST) and the SyntaxError shape
// ({"error","message","lineno","col_offset"}).
//
// It parses with the hand-curated native CPython core (natpy_cpython_ast)
// via _PyParser_ASTFromString and hand-walks CPython's C AST (mod_ty),
// serializing to JSON with no python involved.
#pragma once

#include <string>

namespace natpy::frontend {

// Parses the UTF-8 source file at `source_path` with the native CPython core
// and returns the AST-as-JSON text exactly matching tools/natpy_ast_dump.py:
//   - success:   {"kind":"Module",...,"fields":{...}}\n
//   - SyntaxError: {"error":"SyntaxError","message":...,"lineno":...,"col_offset":...}\n
// The returned string always ends with a trailing newline (as ast_dump.py
// prints JSON then "\n"). `verbose` logs a stderr line when true.
std::string dump_ast_json_native(const std::string& source_path, bool verbose = false);

}  // namespace natpy::frontend
