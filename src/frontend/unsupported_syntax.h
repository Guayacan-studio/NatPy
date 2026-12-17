// unsupported_syntax.h -- rejects Python syntax NatPy has no lowering for, and
// declarations it cannot place (an import or a class inside a function).
// Runs right after S1 and before any desugaring, so a construct a later pass
// would rewrite or ignore (`async with` becoming a plain `with`, a `match`
// statement producing no code) is a diagnostic instead of a silent miscompile.
#pragma once

#include <vector>

#include "../diagnostics/diagnostic.h"
#include "ast.h"

namespace natpy::frontend {

// Appends one Stage::Parse error per unsupported node found anywhere in
// `module_ast`; returns true iff any was found.
bool reject_unsupported_syntax(const AstNode& module_ast, std::vector<natpy::diagnostics::Diagnostic>& diagnostics);

}  // namespace natpy::frontend
